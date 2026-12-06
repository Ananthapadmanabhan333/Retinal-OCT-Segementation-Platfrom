"""Training-data validation for correction sets (ADR-0020 §2).

Entry-level problems (not approved, not queued, no pseudonym, blocking quality issues) make
the whole set invalid: these should never have reached a learning run. B-scan-level problems
(empty, broken layer order, leakage into evaluation data) remove only that B-scan, with the
reason recorded. Nothing is repaired or relabelled.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import numpy.typing as npt

from retinaseg.continual_learning.data import CorrectionSet, correction_arrays
from retinaseg.data.duplicates import thumbnail
from retinaseg.data.preprocessing import PreprocessingConfig, normalize_intensity
from retinaseg.training.data import IGNORE_INDEX, SplitTensors


@dataclass
class ValidationReport:
    correction_set: str
    errors: list[str] = field(default_factory=list)
    excluded: dict[str, dict[int, str]] = field(default_factory=dict)
    n_entries: int = 0
    n_bscans: int = 0
    n_usable: int = 0

    @property
    def ok(self) -> bool:
        return not self.errors and self.n_usable > 0

    def exclude(self, entry_id: str, k: int, reason: str) -> None:
        self.excluded.setdefault(entry_id, {})[k] = reason

    def excluded_indices(self) -> dict[str, set[int]]:
        return {e: set(ks) for e, ks in self.excluded.items()}

    def as_dict(self) -> dict[str, Any]:
        reasons: dict[str, int] = {}
        for ks in self.excluded.values():
            for r in ks.values():
                key = r.split(":")[0]
                reasons[key] = reasons.get(key, 0) + 1
        return {
            "correction_set": self.correction_set,
            "ok": self.ok,
            "errors": self.errors,
            "n_entries": self.n_entries,
            "n_bscans": self.n_bscans,
            "n_usable": self.n_usable,
            "n_excluded": sum(len(v) for v in self.excluded.values()),
            "excluded_by_reason": reasons,
            "excluded": {e: {str(k): r for k, r in v.items()} for e, v in self.excluded.items()},
        }


def layer_order_violation(labels: npt.NDArray[np.uint8]) -> float:
    """Share of labelled columns whose band ids decrease from top to bottom."""
    lab = labels.astype(np.int16)
    valid = lab != IGNORE_INDEX
    filled = np.where(valid, lab, -1)
    running = np.maximum.accumulate(filled, axis=0)
    broken = (valid & (lab < running)).any(axis=0)
    columns = valid.any(axis=0)
    n = int(columns.sum())
    return float(broken[columns].sum() / n) if n else 0.0


class LeakageIndex:
    """Evaluation images (validation and test) for exact and near-duplicate matching."""

    def __init__(self, splits: list[SplitTensors], threshold: float) -> None:
        self.threshold = threshold
        self.ids: list[str] = []
        self.exact: dict[str, str] = {}
        feats = []
        for data in splits:
            for i, image_id in enumerate(data.image_ids):
                img = data.images[i].float().numpy()
                self.exact[_digest(img)] = image_id
                feats.append(thumbnail(img))
                self.ids.append(image_id)
        self.features = np.stack(feats) if feats else np.zeros((0, 1), np.float32)

    def match(self, image: npt.NDArray[np.float32]) -> str | None:
        if (hit := self.exact.get(_digest(image))) is not None:
            return f"exact pixel match with evaluation image {hit}"
        if not len(self.ids):
            return None
        for variant, label in ((image, ""), (image[:, ::-1], " (mirrored)")):
            sims = self.features @ thumbnail(np.ascontiguousarray(variant))
            j = int(np.argmax(sims))
            if float(sims[j]) >= self.threshold:
                return f"near-duplicate{label} of evaluation image {self.ids[j]} ({sims[j]:.3f})"
        return None


def _digest(normalised: npt.NDArray[np.float32]) -> str:
    return hashlib.sha256(np.ascontiguousarray(normalised, dtype=np.float16).tobytes()).hexdigest()


def validate_correction_set(
    cs: CorrectionSet,
    preprocessing: PreprocessingConfig,
    leakage: LeakageIndex | None,
    max_layer_order_violation: float,
) -> ValidationReport:
    report = ValidationReport(cs.version, n_entries=len(cs.entries))
    if cs.manifest.get("n_bands") is None:
        report.errors.append("manifest has no n_bands")
    for e in cs.entries:
        eid = e["entry_id"]
        if e.get("annotation_status") != "approved":
            report.errors.append(f"{eid}: annotation is {e.get('annotation_status')}, not approved")
        if e.get("status") != "queued":
            report.errors.append(f"{eid}: queue status is {e.get('status')}, not queued")
        if not e.get("subject_pseudonym"):
            report.errors.append(f"{eid}: no patient pseudonym")
        quality = e.get("quality") or {}
        if quality.get("blocking"):
            report.errors.append(f"{eid}: blocking quality issues {quality['blocking']}")
        image, labels = correction_arrays(cs, e)
        for k in range(image.shape[0]):
            report.n_bscans += 1
            lab = labels[k]
            if (lab != IGNORE_INDEX).sum() == 0:
                report.exclude(eid, k, "empty: no labelled pixels")
                continue
            share = layer_order_violation(lab)
            if share > max_layer_order_violation:
                report.exclude(eid, k, f"layer order: broken in {share:.1%} of columns")
                continue
            if leakage is not None:
                norm = normalize_intensity(image[k], preprocessing)[0]
                if (hit := leakage.match(norm)) is not None:
                    report.exclude(eid, k, f"leakage: {hit}")
                    continue
            report.n_usable += 1
    if report.n_usable == 0 and not report.errors:
        report.errors.append("no usable B-scans after validation")
    return report
