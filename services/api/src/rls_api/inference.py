"""Model service: hash-verified checkpoint, per-B-scan normalisation, MC-dropout inference."""

from __future__ import annotations

import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt
import torch

from retinaseg import RUO_NOTICE
from retinaseg.config.schemas import ExperimentConfig
from retinaseg.data.preprocessing import PreprocessingConfig, normalize_intensity
from retinaseg.models import load_checkpoint
from retinaseg.models.checkpoint import CheckpointManifest
from retinaseg.uncertainty.mc_dropout import mc_predict

DISCLAIMERS = (
    RUO_NOTICE,
    "Uncertainty maps show MODEL uncertainty (MC dropout), not clinical certainty.",
    "Model trained on research-only OCT5k data (Heidelberg Spectralis); "
    "other devices are out of distribution.",
    "No uncertainty threshold is validated for clinical flagging.",
)


@dataclass(frozen=True)
class Prediction:
    labels: npt.NDArray[np.uint8]  # (Z, H, W) band values
    entropy: npt.NDArray[np.float32]  # normalised 0..1
    mutual_information: npt.NDArray[np.float32]  # normalised 0..1
    per_bscan: list[dict[str, float]]
    seconds: float


class ModelService:
    def __init__(self, manifest_path: Path, device: str = "auto") -> None:
        if device == "auto":
            device = "cuda" if torch.cuda.is_available() else "cpu"
        self.device = torch.device(device)
        model, manifest = load_checkpoint(manifest_path, map_location=self.device)  # verifies hash
        self.model = model.to(self.device).eval()
        self.manifest: CheckpointManifest = manifest
        cfg_path = manifest_path.parent / "config.json"
        self.config = ExperimentConfig.model_validate_json(cfg_path.read_text(encoding="utf-8"))
        self.preprocessing = PreprocessingConfig(normalization=self.config.data.normalization)
        self.run_name = manifest_path.parent.name
        self.lock = threading.Lock()  # one inference at a time (dev slice, no job queue)

    @property
    def version(self) -> str:
        digest = self.manifest.weights_sha256.removeprefix("sha256:")
        return f"{self.manifest.model.architecture}@{digest[:12]}"

    def info(self) -> dict[str, Any]:
        m = self.manifest
        return {
            "model_version": self.version,
            "run": self.run_name,
            "architecture": m.model.architecture,
            "weights_sha256": m.weights_sha256,
            "epoch": m.epoch,
            "validation_metrics": {
                k: v for k, v in m.metrics.items() if k in ("val_dice_fg", "val_iou_fg", "val_loss")
            },
            "trained_on_dataset": m.dataset_version,
            "split_id": m.split_id,
            "ontology_version": m.ontology_version,
            "label_mapping": {str(k): v for k, v in m.label_mapping.items()},
            "label_encoding": "transport value = band + 1; 0 = unlabelled",
            "dropout": m.model.dropout,
            "research_only": m.research_only,
            "git_commit": m.git_commit,
            "device": str(self.device),
            "disclaimers": list(DISCLAIMERS),
        }

    def predict(
        self, volume: npt.NDArray[Any], n_samples: int, seed: int, batch_size: int = 8
    ) -> Prediction:
        import time

        t0 = time.perf_counter()
        z = volume.shape[0]
        n_bands = self.manifest.model.out_channels
        fg = list(self.config.evaluation.foreground_classes or range(1, n_bands - 1))
        labels = np.empty(volume.shape, np.uint8)
        ent = np.empty(volume.shape, np.float32)
        mi = np.empty(volume.shape, np.float32)
        per: list[dict[str, float]] = []
        with self.lock:
            for start in range(0, z, batch_size):
                stop = min(start + batch_size, z)
                batch = np.stack(
                    [
                        normalize_intensity(volume[i], self.preprocessing)[0]
                        for i in range(start, stop)
                    ]
                )
                x = torch.from_numpy(batch).unsqueeze(1).to(self.device)
                res = mc_predict(
                    self.model,
                    x,
                    n_samples,
                    seed=seed + start,
                    amp=self.device.type == "cuda",
                    downsample_factor=self.manifest.model.downsample_factor,
                )
                norm = res.normalised()
                labels[start:stop] = res.prediction.cpu().numpy().astype(np.uint8)
                ent[start:stop] = norm["entropy"].cpu().numpy()
                mi[start:stop] = norm["mutual_information"].cpu().numpy()
        for i in range(z):
            retina = np.isin(labels[i], fg)
            per.append(
                {
                    "bscan": float(i),
                    "retina_mean_entropy": float(ent[i][retina].mean())
                    if retina.any()
                    else float("nan"),
                    "max_column_entropy": _max_column_mean(ent[i], retina),
                    "retina_pixels": float(retina.sum()),
                }
            )
        return Prediction(labels, ent, mi, per, time.perf_counter() - t0)


def _max_column_mean(entropy: npt.NDArray[np.float32], retina: npt.NDArray[np.bool_]) -> float:
    """Highest mean retina entropy over A-scan columns that contain retina (NaN if none)."""
    cols = retina.sum(axis=0)
    if not cols.any():
        return float("nan")
    col_mean = (entropy * retina).sum(axis=0) / np.maximum(cols, 1)
    return float(col_mean[cols > 0].max())
