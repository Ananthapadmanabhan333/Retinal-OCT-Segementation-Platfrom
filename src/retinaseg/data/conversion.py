"""Annotation geometry conversion (docs/datasets/oct5k.md §5.3).

* Boundaries drawn in a resized pixel space are mapped back to native pixel
  coordinates with the pixel-centre convention used by ``cv2.resize``:
  ``native = (resized + 0.5) * native_size / resized_size - 0.5``.
* Boundaries are resampled at native column centres by linear interpolation.
* Rasterisation rule ``label(r) = #{k : y_k <= r}`` (verified against OCT5k's own masks:
  99.9997 % pixel agreement on a 120-scan sample).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import numpy as np
import numpy.typing as npt

from retinaseg.data.loaders.base import BoundaryAnnotation, FloatArray, LabelArray

CrossingPolicy = Literal["cumulative_max", "flag_only"]


def resized_to_native(coords: FloatArray, resized_size: int, native_size: int) -> FloatArray:
    """Map pixel coordinates from a resized axis back to the native axis."""
    return (coords + 0.5) * (native_size / resized_size) - 0.5


def native_to_resized(coords: FloatArray, native_size: int, resized_size: int) -> FloatArray:
    """Inverse of :func:`resized_to_native`."""
    return (coords + 0.5) * (resized_size / native_size) - 0.5


def rescale_boundaries(
    annotation: BoundaryAnnotation, height: int, width: int
) -> BoundaryAnnotation:
    """Express boundaries in a ``height x width`` pixel space (e.g. the native image).

    Depth values are mapped analytically; columns are resampled by linear interpolation
    at the target column centres (values beyond the outermost annotated column centres
    are held constant). NaN (missing) samples stay missing in their neighbourhood.
    """
    src_w, src_h = annotation.space_width, annotation.space_height
    y_mapped = resized_to_native(annotation.y, src_h, height)
    src_cols = resized_to_native(np.arange(src_w, dtype=np.float64), src_w, width)
    dst_cols = np.arange(width, dtype=np.float64)
    out = np.empty((len(annotation.names), width), dtype=np.float64)
    for k in range(len(annotation.names)):
        row = y_mapped[k]
        valid = np.isfinite(row)
        if valid.sum() < 2:
            out[k] = np.nan
            continue
        out[k] = np.interp(dst_cols, src_cols[valid], row[valid])
        # Re-introduce gaps: a target column is missing if its nearest source column is.
        nearest = np.clip(np.rint(native_to_resized(dst_cols, width, src_w)), 0, src_w - 1)
        out[k, ~valid[nearest.astype(int)]] = np.nan
    return BoundaryAnnotation(
        names=annotation.names, y=out, space_height=height, space_width=width
    )


@dataclass(frozen=True)
class OrderingResult:
    y: FloatArray
    corrected_columns: npt.NDArray[np.bool_]


def enforce_order(y: FloatArray) -> OrderingResult:
    """Make boundaries non-decreasing top->bottom per column (cumulative maximum).

    Returns the ordered array and a per-column flag for columns that were changed.
    Missing values (NaN) are left as NaN and do not participate.
    """
    filled = np.where(np.isfinite(y), y, -np.inf)
    ordered = np.maximum.accumulate(filled, axis=0)
    ordered = np.where(np.isfinite(y), ordered, np.nan)
    changed = np.any(np.isfinite(y) & (ordered != y), axis=0)
    return OrderingResult(y=ordered, corrected_columns=changed)


def rasterize(y: FloatArray, height: int, unannotated_value: int = 255) -> LabelArray:
    """Band labels per pixel: ``label = number of boundaries with y <= row``.

    Columns with any missing boundary are filled with ``unannotated_value``.
    """
    rows = np.arange(height, dtype=np.float64)[:, None, None]
    labels: LabelArray = np.asarray((y[None, :, :] <= rows).sum(axis=1), dtype=np.uint8)
    missing_cols = ~np.all(np.isfinite(y), axis=0)
    labels[:, missing_cols] = unannotated_value
    return labels


def boundaries_to_labels(
    annotation: BoundaryAnnotation,
    height: int,
    width: int,
    crossing_policy: CrossingPolicy = "cumulative_max",
) -> tuple[LabelArray, npt.NDArray[np.bool_]]:
    """Native-resolution band labels from boundaries drawn in any pixel space.

    Returns ``(labels, corrected_columns)``.
    """
    native = rescale_boundaries(annotation, height, width)
    y = native.y
    corrected = np.zeros(width, dtype=bool)
    if crossing_policy == "cumulative_max":
        result = enforce_order(y)
        y, corrected = result.y, result.corrected_columns
    return rasterize(y, height), corrected
