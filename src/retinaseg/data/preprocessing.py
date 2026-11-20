"""Configurable preprocessing: intensity normalisation and optional, recorded resampling.

Defaults preserve native dimensions. Normalisation uses **per-image** statistics, so no
information flows from validation/test images into training preprocessing.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

import cv2
import numpy as np
import numpy.typing as npt
from pydantic import BaseModel, ConfigDict, Field, model_validator

from retinaseg.data.conversion import CrossingPolicy, boundaries_to_labels
from retinaseg.data.loaders.base import BoundaryAnnotation, LabelArray
from retinaseg.data.schema import SpatialCalibration
from retinaseg.provenance.hashing import sha256_json

Float32Array = npt.NDArray[np.float32]


class PreprocessingConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    normalization: Literal["none", "zscore", "minmax", "percentile"] = "percentile"
    percentile_low: float = Field(default=1.0, ge=0, lt=100)
    percentile_high: float = Field(default=99.0, gt=0, le=100)
    clip: bool = True
    target_size: tuple[int, int] | None = Field(
        default=None,
        description="(height, width). None = keep native size (default).",
    )
    crossing_policy: CrossingPolicy = "cumulative_max"

    @model_validator(mode="after")
    def _check(self) -> PreprocessingConfig:
        if self.percentile_low >= self.percentile_high:
            raise ValueError("percentile_low must be < percentile_high")
        if self.target_size is not None and min(self.target_size) < 16:
            raise ValueError("target_size dimensions must be >= 16")
        return self

    @property
    def config_hash(self) -> str:
        return sha256_json(self.model_dump(mode="json"))


@dataclass(frozen=True)
class Geometry:
    native_height: int
    native_width: int
    height: int
    width: int

    @property
    def axial_factor(self) -> float:
        return self.height / self.native_height

    @property
    def lateral_factor(self) -> float:
        return self.width / self.native_width


@dataclass(frozen=True)
class PreprocessedSample:
    image: Float32Array
    labels: dict[str, LabelArray]
    corrected_columns: dict[str, npt.NDArray[np.bool_]]
    geometry: Geometry
    calibration: SpatialCalibration
    normalization_stats: dict[str, float]
    config_hash: str


def normalize_intensity(
    image: npt.NDArray[Any], cfg: PreprocessingConfig
) -> tuple[Float32Array, dict[str, float]]:
    a = image.astype(np.float64)
    stats: dict[str, float] = {"input_min": float(a.min()), "input_max": float(a.max())}
    if cfg.normalization == "none":
        out = a
    elif cfg.normalization == "zscore":
        mean, std = float(a.mean()), float(a.std())
        stats |= {"mean": mean, "std": std}
        out = (a - mean) / (std if std > 0 else 1.0)
    else:
        if cfg.normalization == "minmax":
            lo, hi = float(a.min()), float(a.max())
        else:
            lo, hi = (float(v) for v in np.percentile(a, [cfg.percentile_low, cfg.percentile_high]))
        stats |= {"low": lo, "high": hi}
        out = (a - lo) / (hi - lo if hi > lo else 1.0)
        if cfg.clip:
            out = np.clip(out, 0.0, 1.0)
    return out.astype(np.float32), stats


def preprocess(
    image: npt.NDArray[Any],
    gradings: dict[str, BoundaryAnnotation],
    calibration: SpatialCalibration,
    cfg: PreprocessingConfig,
) -> PreprocessedSample:
    """Normalise an image and build band labels for each grading at the output size.

    Labels are rasterised directly from boundaries at the output geometry. They are
    never produced by nearest-neighbour resizing of another mask.
    """
    native_h, native_w = image.shape
    out_h, out_w = cfg.target_size or (native_h, native_w)
    geometry = Geometry(native_h, native_w, out_h, out_w)

    normalized, stats = normalize_intensity(image, cfg)
    if (out_h, out_w) != (native_h, native_w):
        normalized = np.asarray(
            cv2.resize(normalized, (out_w, out_h), interpolation=cv2.INTER_LINEAR),
            dtype=np.float32,
        )
        calibration = calibration.scaled(geometry.axial_factor, geometry.lateral_factor)

    labels: dict[str, LabelArray] = {}
    corrected: dict[str, npt.NDArray[np.bool_]] = {}
    for slot, annotation in gradings.items():
        labels[slot], corrected[slot] = boundaries_to_labels(
            annotation, out_h, out_w, crossing_policy=cfg.crossing_policy
        )
    return PreprocessedSample(
        image=normalized.astype(np.float32),
        labels=labels,
        corrected_columns=corrected,
        geometry=geometry,
        calibration=calibration,
        normalization_stats=stats,
        config_hash=cfg.config_hash,
    )
