"""Image-quality and annotation validation.

Checks *flag*; they never modify or delete data. Thresholds are configurable screening
heuristics, not validated clinical image-quality indices.
"""

from __future__ import annotations

from itertools import combinations
from typing import Any

import numpy as np
import numpy.typing as npt
from pydantic import BaseModel, ConfigDict, Field

from retinaseg.data.loaders.base import BoundaryAnnotation, LabelArray


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


# --- Image quality ---------------------------------------------------------------------


class ImageQualityConfig(_Strict):
    expected_dtypes: tuple[str, ...] = ("uint8", "uint16")
    min_dynamic_range: float = Field(
        default=30.0, ge=0, description="p99 - p1, in native intensity units"
    )
    max_saturated_fraction: float = Field(default=0.02, ge=0, le=1)
    max_zero_fraction: float = Field(default=0.60, ge=0, le=1)
    max_blank_column_fraction: float = Field(default=0.05, ge=0, le=1)
    min_signal_to_background: float = Field(default=3.0, ge=0)


class ImageQuality(_Strict):
    metrics: dict[str, float | int | str]
    flags: tuple[str, ...]

    @property
    def passed(self) -> bool:
        return not self.flags


def assess_image(image: npt.NDArray[Any], cfg: ImageQualityConfig | None = None) -> ImageQuality:
    """Compute screening metrics and flags for one B-scan.

    ``signal_to_background`` = mean of the brightest 5 % of pixels divided by the
    standard deviation of the darkest 50 % (+1). It is a crude speckle-noise screen.
    """
    cfg = cfg or ImageQualityConfig()
    flags: list[str] = []
    dtype = str(image.dtype)
    if image.ndim != 2:
        return ImageQuality(metrics={"ndim": image.ndim}, flags=("not_2d",))
    a = image.astype(np.float64)
    finite = np.isfinite(a)
    if not finite.all():
        flags.append("non_finite_values")
        a = np.where(finite, a, 0.0)
    dtype_max = float(np.iinfo(image.dtype).max) if np.issubdtype(image.dtype, np.integer) else float(a.max())
    p1, p50, p99 = np.percentile(a, [1, 50, 99])
    flat = np.sort(a.ravel())
    n = flat.size
    bright = flat[int(n * 0.95):].mean()
    dark_std = flat[: n // 2].std()
    blank_cols = int(np.sum(a.max(axis=0) == a.min()))
    metrics: dict[str, float | int | str] = {
        "height": int(a.shape[0]),
        "width": int(a.shape[1]),
        "dtype": dtype,
        "min": float(flat[0]),
        "max": float(flat[-1]),
        "mean": float(a.mean()),
        "std": float(a.std()),
        "p1": float(p1),
        "p50": float(p50),
        "p99": float(p99),
        "dynamic_range": float(p99 - p1),
        "zero_fraction": float(np.mean(a == 0)),
        "saturated_fraction": float(np.mean(a >= dtype_max)),
        "blank_columns": blank_cols,
        "signal_to_background": float(bright / (dark_std + 1.0)),
    }
    if dtype not in cfg.expected_dtypes:
        flags.append(f"unexpected_dtype:{dtype}")
    if float(metrics["std"]) == 0.0:
        flags.append("constant_image")
    if float(metrics["dynamic_range"]) < cfg.min_dynamic_range:
        flags.append("low_dynamic_range")
    if float(metrics["saturated_fraction"]) > cfg.max_saturated_fraction:
        flags.append("saturation")
    if float(metrics["zero_fraction"]) > cfg.max_zero_fraction:
        flags.append("mostly_zero")
    if blank_cols / a.shape[1] > cfg.max_blank_column_fraction:
        flags.append("blank_columns")
    if float(metrics["signal_to_background"]) < cfg.min_signal_to_background:
        flags.append("low_signal_to_background")
    return ImageQuality(metrics=metrics, flags=tuple(flags))


# --- Annotation validation -------------------------------------------------------------


DEGENERATE_BORDER_FRACTION = 0.5
# Evidence (OCT5k, 2026-11-21): of 5,016 manual annotations, 4 had a boundary on the image
# border in 100 % of columns (placeholder annotations); all others were <= 0.2 %.


class BoundaryValidation(_Strict):
    names_ok: bool
    max_border_fraction: float = Field(
        description="Largest fraction of columns in which one boundary lies on the image border."
    )
    missing_values: int
    missing_columns: int
    out_of_bounds_values: int
    crossing_columns: int
    max_crossing_px: float
    zero_thickness_columns: dict[str, int]
    flags: tuple[str, ...]

    @property
    def passed(self) -> bool:
        return not self.flags


def validate_boundaries(
    annotation: BoundaryAnnotation,
    expected_names: tuple[str, ...],
    degenerate_border_fraction: float = DEGENERATE_BORDER_FRACTION,
) -> BoundaryValidation:
    """Structural checks on one boundary annotation (in its own pixel space).

    ``degenerate_boundary`` flags placeholder annotations: a boundary lying on the image
    border (row 0 or last row) in at least ``degenerate_border_fraction`` of columns.
    Such an annotation is not a grading and must not be used as ground truth.
    """
    y = annotation.y
    finite = np.isfinite(y)
    on_border = finite & ((y <= 0) | (y >= annotation.space_height - 1))
    border_fraction = float(on_border.mean(axis=1).max(initial=0.0))
    names_ok = annotation.names == expected_names
    missing_values = int((~finite).sum())
    missing_columns = int((~finite.all(axis=0)).sum())
    oob = int(np.sum(finite & ((y < 0) | (y > annotation.space_height - 1))))
    diffs = np.diff(np.where(finite, y, np.nan), axis=0)  # (K-1, W): next minus previous
    # Positive where the next (outer) boundary lies above the previous one.
    crossing = np.maximum(np.nan_to_num(-diffs, nan=0.0), 0.0)
    crossing_columns = int(np.sum(np.any(crossing > 0, axis=0)))
    max_cross = float(crossing.max(initial=0.0)) + 0.0  # normalise -0.0
    zero = {
        f"{annotation.names[k]}/{annotation.names[k + 1]}": int(np.sum(np.nan_to_num(diffs[k], nan=1.0) == 0))
        for k in range(len(annotation.names) - 1)
    }
    flags: list[str] = []
    if not names_ok:
        flags.append("unexpected_boundary_names")
    if missing_values:
        flags.append("missing_values")
    if oob:
        flags.append("out_of_bounds")
    if crossing_columns:
        flags.append("boundary_crossing")
    if border_fraction >= degenerate_border_fraction:
        flags.append("degenerate_boundary")
    return BoundaryValidation(
        names_ok=names_ok,
        max_border_fraction=border_fraction,
        missing_values=missing_values,
        missing_columns=missing_columns,
        out_of_bounds_values=oob,
        crossing_columns=crossing_columns,
        max_crossing_px=max_cross,
        zero_thickness_columns=zero,
        flags=tuple(flags),
    )


def validate_label_mask(labels: LabelArray, allowed: frozenset[int]) -> tuple[str, ...]:
    """Flags for a label mask: unexpected values and non-monotonic band order per column."""
    flags: list[str] = []
    values = set(np.unique(labels).tolist())
    if values - allowed:
        flags.append(f"unexpected_values:{sorted(values - allowed)}")
    if np.any(np.diff(labels.astype(np.int16), axis=0) < 0):
        flags.append("non_monotonic_bands")
    return tuple(flags)


def mask_agreement(labels_a: LabelArray, labels_b: LabelArray) -> float:
    """Fraction of identical pixels between two label maps of equal shape."""
    if labels_a.shape != labels_b.shape:
        raise ValueError(f"shape mismatch {labels_a.shape} vs {labels_b.shape}")
    return float(np.mean(labels_a == labels_b))


def inter_grader_distances(
    gradings: dict[str, BoundaryAnnotation],
) -> dict[str, dict[str, float]]:
    """Mean absolute boundary distance (pixels) for every pair of gradings.

    Returns ``{"g1|g2": {boundary_name: mean_abs_px, ...}, ...}``; columns where either
    grading is missing are ignored.
    """
    out: dict[str, dict[str, float]] = {}
    for (a, ann_a), (b, ann_b) in combinations(sorted(gradings.items()), 2):
        if ann_a.y.shape != ann_b.y.shape:
            raise ValueError("gradings must share pixel space and boundaries")
        diff = np.abs(ann_a.y - ann_b.y)
        out[f"{a}|{b}"] = {
            name: float(np.nanmean(diff[k])) if np.isfinite(diff[k]).any() else float("nan")
            for k, name in enumerate(ann_a.names)
        }
    return out
