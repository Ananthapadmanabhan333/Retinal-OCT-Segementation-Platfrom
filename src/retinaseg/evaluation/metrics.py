"""Overlap metrics from per-class confusion counts.

Dice = 2TP / (2TP + FP + FN); IoU = TP / (TP + FP + FN). A class absent from both the
prediction and the reference of an image is *undefined* (NaN) for that image and is
skipped when averaging, rather than being counted as a perfect score.
"""

from __future__ import annotations

import warnings

import numpy as np
import numpy.typing as npt
import torch

FloatArray = npt.NDArray[np.float64]


def confusion_counts(
    pred: torch.Tensor, target: torch.Tensor, num_classes: int, ignore_index: int = 255
) -> torch.Tensor:
    """Per-image, per-class (TP, FP, FN). pred/target (B,H,W) -> (B, C, 3) int64."""
    valid = target != ignore_index
    out = torch.zeros((pred.shape[0], num_classes, 3), dtype=torch.int64, device=pred.device)
    for b in range(pred.shape[0]):
        p = pred[b][valid[b]]
        t = target[b][valid[b]]
        cm = torch.bincount(t * num_classes + p, minlength=num_classes * num_classes)
        cm = cm.view(num_classes, num_classes)  # rows = truth, cols = prediction
        tp = torch.diagonal(cm)
        out[b, :, 0] = tp
        out[b, :, 1] = cm.sum(0) - tp
        out[b, :, 2] = cm.sum(1) - tp
    return out


def dice_iou(counts: torch.Tensor) -> tuple[FloatArray, FloatArray]:
    """counts (..., C, 3) -> dice (..., C), iou (..., C) as float64 arrays (NaN = undefined)."""
    c = counts.double().cpu().numpy()
    tp, fp, fn = c[..., 0], c[..., 1], c[..., 2]
    denom = tp + fp + fn
    with np.errstate(invalid="ignore", divide="ignore"):
        dice = np.where(denom > 0, 2 * tp / (2 * tp + fp + fn), np.nan)
        iou = np.where(denom > 0, tp / denom, np.nan)
    return dice, iou


def nanmean(values: FloatArray, axis: int | None = None) -> FloatArray | float:
    """Mean ignoring NaN. Entries that are undefined everywhere stay NaN (no warning).

    With ``axis`` the result always has the reduced shape, even if a column is all-NaN.
    """
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        result = np.nanmean(values, axis=axis)
    return np.asarray(result, dtype=np.float64) if axis is not None else float(result)
