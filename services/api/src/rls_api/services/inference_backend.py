"""Where inference runs: in the API process (development) or in the GPU inference service.

Both paths enforce the same deployment rule (ADR-0020/0021): **only the current champion,
approved under ADR-0020 or recorded as pre-ADR-0020 legacy, with weights matching the
registry, is ever used for inference.** A candidate, validated or approved-but-not-active
model, or an "active" row without an approval record, is refused.
"""

from __future__ import annotations

import io
import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt
from sqlalchemy.orm import Session as OrmSession

from rls_api.db.models import Model
from rls_api.services import model_lifecycle as lifecycle
from rls_api.services.inference import ModelRegistryCache, Prediction


class NotDeployableError(Exception):
    """The requested model may not serve predictions."""


@dataclass(frozen=True)
class ModelRef:
    id: str
    manifest: Path
    weights_sha256: str


@dataclass(frozen=True)
class InferenceResult:
    prediction: Prediction
    info: dict[str, Any]
    version: str
    device: str
    foreground: list[int]


def check_deployable(s: OrmSession, model_id: str, weights_sha256: str) -> Model:
    """Raise :class:`NotDeployableError` unless the model is the approved champion."""
    m = s.get(Model, model_id)
    if m is None:
        raise NotDeployableError("model not registered")
    if m.status != "active":
        raise NotDeployableError(f"model is {m.status}, not the active champion")
    if m.weights_sha256 != weights_sha256:
        raise NotDeployableError("weights hash does not match the registry")
    if not (lifecycle.was_approved(s, m.id) or lifecycle.is_legacy(s, m.id)):
        raise NotDeployableError(
            "the active model has no approval record (ADR-0020); refusing to serve it"
        )
    return m


def to_npz(**arrays: Any) -> bytes:
    buf = io.BytesIO()
    np.savez_compressed(buf, **arrays)
    return buf.getvalue()


def from_npz(data: bytes) -> dict[str, npt.NDArray[Any]]:
    with np.load(io.BytesIO(data), allow_pickle=False) as z:
        return {k: z[k] for k in z.files}


class LocalInference:
    """Runs the model in this process (development, single host)."""

    def __init__(self, cache: ModelRegistryCache) -> None:
        self.cache = cache

    def predict(
        self, ref: ModelRef, volume: npt.NDArray[Any], n_samples: int, seed: int
    ) -> InferenceResult:
        svc = self.cache.get(ref.manifest, ref.weights_sha256)
        result = svc.predict(volume, n_samples, seed)
        return InferenceResult(
            result,
            svc.info(),
            svc.version,
            str(svc.device),
            list(svc.config.evaluation.foreground_classes or []),
        )

    def unload(self) -> None:
        self.cache.unload()


class RemoteInference:
    """Calls the internal GPU inference service (``rls_api inference``)."""

    def __init__(self, url: str, token: str, timeout: float = 900.0) -> None:
        self.url, self.token, self.timeout = url.rstrip("/"), token, timeout
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def predict(
        self, ref: ModelRef, volume: npt.NDArray[Any], n_samples: int, seed: int
    ) -> InferenceResult:
        req = urllib.request.Request(  # noqa: S310 - internal URL from settings
            f"{self.url}/v1/predict",
            data=to_npz(volume=volume),
            method="POST",
            headers={
                "Authorization": f"Bearer {self.token}",
                "Content-Type": "application/octet-stream",
                "X-Model-Id": ref.id,
                "X-Weights-SHA256": ref.weights_sha256,
                "X-MC-Samples": str(n_samples),
                "X-Seed": str(seed),
            },
        )
        try:
            with self._opener.open(req, timeout=self.timeout) as resp:
                payload = from_npz(resp.read())
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:300]
            if exc.code == 409:
                raise NotDeployableError(detail) from exc
            raise RuntimeError(f"inference service error {exc.code}: {detail}") from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            raise RuntimeError(f"inference service unreachable: {exc}") from exc
        meta = json.loads(str(payload["meta"]))
        pred = Prediction(
            payload["labels"].astype(np.uint8),
            payload["entropy"].astype(np.float32),
            payload["mutual_information"].astype(np.float32),
            meta["per_bscan"],
            float(meta["seconds"]),
        )
        return InferenceResult(
            pred, meta["info"], meta["version"], meta["device"], list(meta["foreground"])
        )

    def unload(self) -> None:
        """The service reloads on its own when the champion changes."""
