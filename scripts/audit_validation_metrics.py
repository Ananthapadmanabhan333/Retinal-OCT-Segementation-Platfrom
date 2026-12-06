"""Audit measurement: every trained checkpoint on the VALIDATION split (RLS-AUD-001).

Measures, per model: foreground Dice and IoU, mean absolute boundary error (px), HD95 (px),
expected calibration error of the softmax output, and inference latency. The test split is
never touched (it stays locked for pre-registered use). Validation was also used to pick each
checkpoint's epoch, so these numbers are optimistic; the report says so.

Usage:
    uv run python scripts/audit_validation_metrics.py --device cpu
    uv run python scripts/audit_validation_metrics.py --device cuda --benchmark-only
"""

from __future__ import annotations

import argparse
import json
import platform
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import torch

from retinaseg.config.schemas import ExperimentConfig
from retinaseg.continual_learning.evaluation import evaluate as evaluate_ece
from retinaseg.continual_learning.runs import load_splits
from retinaseg.evaluation.metrics import nanmean
from retinaseg.evaluation.segmentation import benchmark_inference, evaluate_model
from retinaseg.models.checkpoint import load_checkpoint

REPO = Path(__file__).resolve().parents[1]
FG = [1, 2, 3, 4]
RUNS = [
    "oct5k-unet-baseline-20261120T202307Z-0f9925f1",
    "oct5k-rls-unet-s20261121-20261120T210151Z-01970010",
    "oct5k-rls-unet-s20261122-20261121T064545Z-faed7364",
    "oct5k-rls-unet-s20261123-20261121T082155Z-40d6abd1",
]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--device", default="cpu", choices=("cpu", "cuda"))
    ap.add_argument("--benchmark-only", action="store_true")
    ap.add_argument("--out", default=str(REPO / "reports" / "audit"))
    ap.add_argument("--runs", nargs="*", default=None, help="subset of run folders")
    args = ap.parse_args()
    device = torch.device(args.device)
    torch.set_num_threads(max(1, (torch.get_num_threads() or 4)))
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    first = REPO / "checkpoints" / RUNS[0]
    cfg = ExperimentConfig.model_validate_json((first / "config.json").read_text(encoding="utf-8"))
    splits = None
    if not args.benchmark_only:
        splits, _ = load_splits(
            REPO, cfg, cfg.data.dataset_version, cfg.data.split_id, only=("val",)
        )  # the locked test split is never read
    results: dict[str, Any] = {
        "generated_utc": datetime.now(UTC).replace(microsecond=0).isoformat(),
        "split": "val",
        "device": str(device),
        "host": platform.processor() or platform.machine(),
        "torch": torch.__version__,
        "cuda_device": torch.cuda.get_device_name(0) if device.type == "cuda" else None,
        "models": {},
    }
    name = "validation_metrics" if not args.benchmark_only else f"inference_benchmark_{device.type}"
    target = out_dir / f"{name}.json"
    if target.is_file():  # resume: keep models already measured
        results["models"] = json.loads(target.read_text(encoding="utf-8")).get("models", {})
    for run in args.runs or RUNS:
        if run in results["models"]:
            continue
        manifest = REPO / "checkpoints" / run / "best.json"
        model, man = load_checkpoint(manifest, map_location=device)
        model = model.to(device).eval()
        entry: dict[str, Any] = {
            "architecture": man.model.architecture,
            "weights_sha256": man.weights_sha256,
            "epoch": man.epoch,
            "parameters": int(sum(p.numel() for p in model.parameters())),
        }
        if splits is not None:
            val = splits["val"]
            t0 = time.perf_counter()
            ev = evaluate_model(  # one B-scan at a time: metrics are per image anyway
                model,
                val,
                man.model.out_channels,
                FG,
                device,
                man.model.downsample_factor,
                amp=device.type == "cuda",
                batch_size=1,
            )
            entry["eval_seconds"] = time.perf_counter() - t0
            s = ev.summary
            mae = np.asarray([s[f"mae_{b}"] for b in range(man.model.out_channels - 1)])
            entry |= {
                "n_images": int(s["n_images"]),
                "dice_fg": s["dice_fg"],
                "iou_fg": s["iou_fg"],
                "hd95_fg_px": s["hd95_fg"],
                "boundary_mae_px": float(nanmean(mae)),
                "boundary_mae_px_per_boundary": [float(v) for v in mae],
                "dice_per_class": {str(c): s[f"dice_{c}"] for c in range(man.model.out_channels)},
                "hd95_missing": s["hd95_missing_total"],
            }
            ece = evaluate_ece(
                model, val, man.model.out_channels, FG, device, man.model.downsample_factor, 15
            )
            entry["ece_all_labelled_pixels"] = ece.ece
        h, w = (496, 512)
        bench = benchmark_inference(
            model, (h, w), device, amp=device.type == "cuda", batch_sizes=(1,), warmup=3, iters=10
        )
        entry["benchmark"] = {k: float(v) for k, v in bench.items()}
        results["models"][run] = entry
        target.write_text(json.dumps(results, indent=1), encoding="utf-8")  # after every model
        print(
            run,
            {k: v for k, v in entry.items() if k in ("dice_fg", "boundary_mae_px", "hd95_fg_px")},
            flush=True,
        )
    print(f"written: {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
