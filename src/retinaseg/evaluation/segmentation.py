"""Full-image segmentation evaluation and inference benchmarking.

Metrics per B-scan, computed against **every usable grading** and averaged over them:

* Dice / IoU per class (confusion counts; undefined when the class is absent in both).
* Boundary error per boundary k = 1..C-1, in native pixels along the A-scan:
  boundary row ``b_k(col) = #{pixels in col with label < k}``. For anatomically ordered
  label maps this is exactly the top row of band k; for disordered predictions it is a
  robust "cumulative thickness" position. MAE = mean |b_pred - b_ref| over columns;
  signed bias = mean (b_pred - b_ref) (positive = predicted deeper).
* HD95 per class (MONAI ``compute_hausdorff_distance``, percentile 95, pixels). A class
  present in the reference but missing from the prediction is counted in
  ``hd95_missing`` instead of silently averaged.

Micrometre units are not used: dataset calibration is unverified.
"""

from __future__ import annotations

import time
import warnings
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import torch
import torch.nn.functional as F  # noqa: N812

from retinaseg.evaluation.metrics import confusion_counts, dice_iou, nanmean
from retinaseg.training.data import IGNORE_INDEX, SplitTensors

FloatArray = np.ndarray[Any, np.dtype[np.float64]]


def label_boundaries(labels: torch.Tensor, n_classes: int) -> torch.Tensor:
    """(H, W) labels -> (n_classes-1, W) float boundary rows; NaN in columns with ignore."""
    valid_cols = ~(labels == IGNORE_INDEX).any(dim=0)
    rows = torch.stack([(labels < k).sum(dim=0) for k in range(1, n_classes)]).double()
    rows[:, ~valid_cols] = float("nan")
    return rows


def boundary_errors(
    pred: torch.Tensor, ref: torch.Tensor, n_classes: int
) -> tuple[FloatArray, FloatArray]:
    """Per-boundary (MAE, signed bias) in pixels for one image."""
    diff = (label_boundaries(pred, n_classes) - label_boundaries(ref, n_classes)).cpu().numpy()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        return np.nanmean(np.abs(diff), axis=1), np.nanmean(diff, axis=1)


def hd95_per_class(
    pred: torch.Tensor, ref: torch.Tensor, n_classes: int
) -> tuple[FloatArray, np.ndarray[Any, np.dtype[np.bool_]]]:
    """HD95 per class (pixels) and a mask of classes present in ref but missing in pred."""
    from monai.metrics.hausdorff_distance import compute_hausdorff_distance

    valid = ref != IGNORE_INDEX
    safe_ref = torch.where(valid, ref, torch.zeros_like(ref))
    safe_pred = torch.where(valid, pred, torch.zeros_like(pred))
    p1 = F.one_hot(safe_pred.long(), n_classes).permute(2, 0, 1)[None].float() * valid
    r1 = F.one_hot(safe_ref.long(), n_classes).permute(2, 0, 1)[None].float() * valid
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        hd = compute_hausdorff_distance(p1, r1, include_background=True, percentile=95)
    present_ref = r1.sum(dim=(0, 2, 3)) > 0
    present_pred = p1.sum(dim=(0, 2, 3)) > 0
    missing = (present_ref & ~present_pred).cpu().numpy()
    values = hd[0].double().cpu().numpy()
    values[~np.isfinite(values)] = np.nan
    return values, missing


@dataclass
class EvaluationResult:
    rows: list[dict[str, Any]] = field(default_factory=list)
    summary: dict[str, float] = field(default_factory=dict)


def _pad(x: torch.Tensor, multiple: int) -> tuple[torch.Tensor, int, int]:
    h, w = x.shape[-2:]
    return F.pad(x, (0, (-w) % multiple, 0, (-h) % multiple)), h, w


@torch.no_grad()
def evaluate_model(
    model: torch.nn.Module,
    data: SplitTensors,
    n_classes: int,
    foreground: list[int],
    device: torch.device,
    downsample_factor: int,
    amp: bool = True,
    batch_size: int = 8,
) -> EvaluationResult:
    """Evaluate a model on full-resolution B-scans (no patching, no test-time tricks)."""
    model.eval()
    result = EvaluationResult()
    for start in range(0, len(data), batch_size):
        stop = min(start + batch_size, len(data))
        x, h, w = _pad(data.images[start:stop].float().unsqueeze(1).to(device), downsample_factor)
        with torch.autocast(
            device.type, dtype=torch.float16, enabled=amp and device.type == "cuda"
        ):
            logits = model(x)
        preds = logits[..., :h, :w].float().argmax(1).cpu()
        for j, i in enumerate(range(start, stop)):
            per: dict[str, list[FloatArray]] = {
                "dice": [],
                "iou": [],
                "mae": [],
                "bias": [],
                "hd95": [],
            }
            missing_total = np.zeros(n_classes, dtype=np.int64)
            for g in torch.nonzero(data.available[i]).flatten().tolist():
                ref = data.labels[i, g].long()
                d, iou = dice_iou(
                    confusion_counts(preds[j : j + 1], ref[None], n_classes, IGNORE_INDEX)
                )
                mae, bias = boundary_errors(preds[j], ref, n_classes)
                hd, missing = hd95_per_class(preds[j], ref, n_classes)
                per["dice"].append(d[0])
                per["iou"].append(iou[0])
                per["mae"].append(mae)
                per["bias"].append(bias)
                per["hd95"].append(hd)
                missing_total += missing
            row: dict[str, Any] = {
                "image_id": data.image_ids[i],
                "volume_id": data.image_ids[i].rsplit("/", 1)[0],
                "diagnosis": data.diagnosis[i],
                "n_gradings": len(per["dice"]),
                "hd95_missing": missing_total.tolist(),
            }
            for key, values in per.items():
                row[key] = np.asarray(nanmean(np.stack(values), axis=0)).tolist()
            result.rows.append(row)
    result.summary = summarise(result.rows, foreground)
    model.train()
    return result


def summarise(rows: list[dict[str, Any]], foreground: list[int]) -> dict[str, float]:
    """Image-level means (classes undefined in an image are skipped)."""
    out: dict[str, float] = {"n_images": float(len(rows))}
    for key in ("dice", "iou", "mae", "bias", "hd95"):
        arr = np.asarray([r[key] for r in rows], dtype=np.float64)
        per = np.asarray(nanmean(arr, axis=0))
        for c, v in enumerate(per):
            out[f"{key}_{c}"] = float(v)
        if key in ("dice", "iou", "hd95"):
            out[f"{key}_fg"] = float(nanmean(per[foreground]))
        else:  # boundary metrics: mean over all boundaries
            out[f"{key}_all"] = float(nanmean(per))
    out["hd95_missing_total"] = float(np.sum([r["hd95_missing"] for r in rows]))
    return out


def volume_means(rows: list[dict[str, Any]], key: str) -> dict[str, float]:
    """Per-volume mean of an image-level scalar (for clustered statistics)."""
    acc: dict[str, list[float]] = {}
    for r in rows:
        acc.setdefault(r["volume_id"], []).append(float(r[key]))
    return {v: float(np.mean(vals)) for v, vals in acc.items()}


@torch.no_grad()
def benchmark_inference(
    model: torch.nn.Module,
    shape: tuple[int, int],
    device: torch.device,
    amp: bool = True,
    batch_sizes: tuple[int, ...] = (1, 8),
    warmup: int = 10,
    iters: int = 50,
) -> dict[str, float]:
    """Latency/throughput/peak memory on synthetic input of the given native shape.

    Timing uses CUDA synchronisation; results are measurements of *this* machine.
    """
    model.eval()
    out: dict[str, float] = {}
    for bs in batch_sizes:
        x = torch.randn(bs, 1, *shape, device=device)
        if device.type == "cuda":
            torch.cuda.empty_cache()
            torch.cuda.reset_peak_memory_stats(device)
        ctx = {
            "device_type": device.type,
            "dtype": torch.float16,
            "enabled": amp and device.type == "cuda",
        }
        for _ in range(warmup):
            with torch.autocast(**ctx):  # type: ignore[arg-type]
                model(x)
        times = []
        for _ in range(iters):
            if device.type == "cuda":
                torch.cuda.synchronize(device)
            t0 = time.perf_counter()
            with torch.autocast(**ctx):  # type: ignore[arg-type]
                model(x)
            if device.type == "cuda":
                torch.cuda.synchronize(device)
            times.append(time.perf_counter() - t0)
        ms = np.asarray(times) * 1000
        out[f"latency_ms_median_b{bs}"] = float(np.median(ms))
        out[f"latency_ms_p90_b{bs}"] = float(np.percentile(ms, 90))
        out[f"throughput_img_per_s_b{bs}"] = float(bs / (np.median(ms) / 1000))
        if device.type == "cuda":
            out[f"inference_peak_mem_mib_b{bs}"] = torch.cuda.max_memory_allocated(device) / 2**20
    model.train()
    return out
