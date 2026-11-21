"""MC-dropout uncertainty evaluation on a (validation) split.

Pixel populations:
* ``all``  - every labelled pixel (dominated by easy vitreous / sub-RPE background);
* ``roi``  - pixels where the reference *or* the prediction is a retinal band
  (``evaluation.foreground_classes``). This is where errors and decisions matter.

Errors are counted against **each usable grading** separately (each pixel-grading pair
is one observation). Threshold candidates are chosen on one half of the volumes and
checked on the other half; no threshold is fixed by this module.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import torch

from retinaseg.config.schemas import ExperimentConfig
from retinaseg.data.preprocessing import PreprocessingConfig
from retinaseg.evaluation.metrics import confusion_counts, dice_iou, nanmean
from retinaseg.evaluation.segmentation import boundary_errors
from retinaseg.models import load_checkpoint
from retinaseg.models.checkpoint import CheckpointManifest
from retinaseg.training.data import (
    IGNORE_INDEX,
    SplitTensors,
    build_split_tensors,
    load_index,
    load_split_ids,
)
from retinaseg.training.loop import resolve_device
from retinaseg.uncertainty.mc_dropout import MCResult, mc_predict
from retinaseg.uncertainty.metrics import CalibrationAccumulator, ScoreHistogram
from retinaseg.uncertainty.regions import region_scores

SCORES = ("entropy", "mutual_information", "variance", "one_minus_confidence")
POPULATIONS = ("all", "roi")
HALVES = ("selection", "holdout")


@dataclass
class UncertaintyRun:
    out_dir: Path
    report_dir: Path
    summary: dict[str, Any] = field(default_factory=dict)
    report_path: Path | None = None


def split_volumes(volumes: list[str], seed: int) -> dict[str, str]:
    """Deterministically assign volumes to 'selection' / 'holdout' halves."""
    order = sorted(volumes)
    rng = np.random.default_rng(seed)
    rng.shuffle(order)
    cut = len(order) // 2
    return {v: ("selection" if i < cut else "holdout") for i, v in enumerate(order)}


def spearman_with_volume_ci(
    x: list[float], y: list[float], volumes: list[str], n_boot: int = 5000, seed: int = 0
) -> dict[str, float]:
    """Spearman rho over images with a volume-cluster bootstrap 95 % CI."""
    from scipy.stats import spearmanr

    xa, ya, va = np.asarray(x), np.asarray(y), np.asarray(volumes)
    ok = np.isfinite(xa) & np.isfinite(ya)
    xa, ya, va = xa[ok], ya[ok], va[ok]
    if xa.size < 3:
        return {
            "rho": float("nan"),
            "ci_low": float("nan"),
            "ci_high": float("nan"),
            "n_images": float(xa.size),
        }
    rho = float(spearmanr(xa, ya).statistic)
    uniq = np.unique(va)
    idx = {v: np.nonzero(va == v)[0] for v in uniq}
    rng = np.random.default_rng(seed)
    boots = []
    for _ in range(n_boot):
        pick = np.concatenate([idx[v] for v in rng.choice(uniq, size=uniq.size)])
        if np.unique(xa[pick]).size > 1 and np.unique(ya[pick]).size > 1:
            boots.append(spearmanr(xa[pick], ya[pick]).statistic)
    return {
        "rho": rho,
        "ci_low": float(np.percentile(boots, 2.5)) if boots else float("nan"),
        "ci_high": float(np.percentile(boots, 97.5)) if boots else float("nan"),
        "n_images": float(xa.size),
        "n_volumes": float(uniq.size),
    }


def _load_run(
    manifest_path: Path, device: torch.device
) -> tuple[torch.nn.Module, CheckpointManifest, ExperimentConfig]:
    model, manifest = load_checkpoint(manifest_path, map_location=device)
    cfg_path = manifest_path.parent / "config.json"
    if not cfg_path.is_file():
        raise FileNotFoundError(
            f"{cfg_path} missing: cannot reproduce preprocessing for this checkpoint"
        )
    cfg = ExperimentConfig.model_validate_json(cfg_path.read_text(encoding="utf-8"))
    return model.to(device), manifest, cfg


def _per_image(
    i: int,
    mc: MCResult,
    j: int,
    data: SplitTensors,
    fg: list[int],
    n_classes: int,
    calib: dict[str, CalibrationAccumulator],
    hists: dict[tuple[str, str, str], ScoreHistogram],
    disagreement: dict[str, ScoreHistogram],
    half: str,
) -> dict[str, Any]:
    probs, pred = mc.mean_probs[j], mc.prediction[j]
    norm = {k: v[j] for k, v in mc.normalised().items()}
    fg_t = torch.tensor(fg, device=pred.device)
    dices, maes = [], []
    gradings = torch.nonzero(data.available[i]).flatten().tolist()
    refs = []
    for g in gradings:
        ref = data.labels[i, g].to(pred.device).long()
        refs.append(ref)
        valid = ref != IGNORE_INDEX
        error = (pred != ref) & valid
        roi = valid & (torch.isin(ref, fg_t) | torch.isin(pred, fg_t))
        for pop, mask in (("all", valid), ("roi", roi)):
            calib[f"mc_{pop}"].update(probs, ref, mask)
            for s in SCORES:
                hists[(s, pop, half)].update(norm[s], error, mask)
        d, _ = dice_iou(
            confusion_counts(pred[None].cpu(), ref[None].cpu(), n_classes, IGNORE_INDEX)
        )
        dices.append(float(nanmean(d[0][fg])))
        mae, _ = boundary_errors(pred.cpu(), ref.cpu(), n_classes)
        maes.append(float(nanmean(mae)))
    if len(refs) >= 2:
        valid_all = torch.stack([r != IGNORE_INDEX for r in refs]).all(0)
        disagree = torch.stack([r != refs[0] for r in refs[1:]]).any(0) & valid_all
        roi_any = valid_all & (
            torch.stack([torch.isin(r, fg_t) for r in refs]).any(0) | torch.isin(pred, fg_t)
        )
        for s in SCORES:
            disagreement[s].update(norm[s], disagree, roi_any)
    regions = region_scores(norm["entropy"], pred, n_classes, fg)
    mi_regions = region_scores(norm["mutual_information"], pred, n_classes, fg)
    return {
        "image_id": data.image_ids[i],
        "volume_id": data.image_ids[i].rsplit("/", 1)[0],
        "diagnosis": data.diagnosis[i],
        "half": half,
        "n_gradings": len(gradings),
        "dice_fg": float(np.mean(dices)),
        "error_1_minus_dice_fg": 1.0 - float(np.mean(dices)),
        "boundary_mae_px": float(np.mean(maes)),
        "entropy": {k: v for k, v in regions.items() if k != "column_profile"},
        "mutual_information": {k: v for k, v in mi_regions.items() if k != "column_profile"},
        "entropy_column_profile": regions["column_profile"],
    }


def evaluate_uncertainty(
    manifest_path: Path,
    repo_root: Path,
    n_samples: int = 20,
    seed: int = 0,
    split: str = "val",
    save_maps: bool = True,
    max_images: int | None = None,
    convergence_samples: tuple[int, ...] = (2, 5, 10, 20, 30),
    convergence_images: int = 40,
    num_visualizations: int = 6,
    coverage_targets: tuple[float, ...] = (0.95, 0.90, 0.80),
    review_fractions: tuple[float, ...] = (0.10, 0.20),
    report_root: Path | None = None,
) -> UncertaintyRun:
    from retinaseg.uncertainty.report import write_uncertainty_report
    from retinaseg.uncertainty.visualize import save_uncertainty_figures

    if split == "test":
        raise ValueError("the test split is locked; evaluate uncertainty on 'val'")
    manifest_path, repo_root = manifest_path.resolve(), repo_root.resolve()
    device = resolve_device("auto")
    model, manifest, cfg = _load_run(manifest_path, device)
    data_root = repo_root / cfg.data.data_root
    index = load_index(data_root, manifest.dataset_version)
    if manifest.split_id is None:
        raise ValueError("checkpoint has no split_id")
    ids = load_split_ids(data_root, manifest.dataset_version, manifest.split_id)[split]
    data = build_split_tensors(
        index, data_root, ids, PreprocessingConfig(normalization=cfg.data.normalization), max_images
    )
    n_classes = manifest.model.out_channels
    fg = list(cfg.evaluation.foreground_classes or range(1, n_classes - 1))
    factor = manifest.model.downsample_factor
    halves = split_volumes(sorted({i.rsplit("/", 1)[0] for i in data.image_ids}), seed)

    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    uid = f"mc{n_samples}-{split}-{stamp}"
    out_dir = manifest_path.parent / "uncertainty" / uid
    (out_dir / "maps").mkdir(parents=True, exist_ok=False)
    report_dir = (
        (report_root or repo_root / cfg.tracking.report_dir)
        / "uncertainty"
        / f"{manifest_path.parent.name}-{uid}"
    )
    report_dir.mkdir(parents=True, exist_ok=False)

    calib = {
        f"{k}_{p}": CalibrationAccumulator(cfg.evaluation.ece_bins)
        for k in ("mc", "deterministic")
        for p in POPULATIONS
    }
    hists = {(s, p, h): ScoreHistogram() for s in SCORES for p in POPULATIONS for h in HALVES}
    disagreement = {s: ScoreHistogram() for s in SCORES}
    rows: list[dict[str, Any]] = []
    bs = cfg.training.batch_size
    fg_t = torch.tensor(fg, device=device)
    for start in range(0, len(data), bs):
        stop = min(start + bs, len(data))
        x = data.images[start:stop].float().unsqueeze(1).to(device)
        mc = mc_predict(
            model, x, n_samples, seed=seed + start, amp=cfg.training.amp, downsample_factor=factor
        )
        model.eval()
        with (
            torch.no_grad(),
            torch.autocast(
                device.type, dtype=torch.float16, enabled=cfg.training.amp and device.type == "cuda"
            ),
        ):
            xp = torch.nn.functional.pad(
                x, (0, (-x.shape[-1]) % factor, 0, (-x.shape[-2]) % factor)
            )
            det = torch.softmax(model(xp)[..., : x.shape[-2], : x.shape[-1]].float(), dim=1)
        for j, i in enumerate(range(start, stop)):
            half = halves[data.image_ids[i].rsplit("/", 1)[0]]
            for g in torch.nonzero(data.available[i]).flatten().tolist():
                ref = data.labels[i, g].to(device).long()
                valid = ref != IGNORE_INDEX
                roi = valid & (torch.isin(ref, fg_t) | torch.isin(det[j].argmax(0), fg_t))
                calib["deterministic_all"].update(det[j], ref, valid)
                calib["deterministic_roi"].update(det[j], ref, roi)
            rows.append(_per_image(i, mc, j, data, fg, n_classes, calib, hists, disagreement, half))
            if save_maps:
                np.savez_compressed(
                    out_dir / "maps" / f"{i:04d}.npz",
                    image_id=np.array(data.image_ids[i]),
                    prediction=mc.prediction[j].to(torch.uint8).cpu().numpy(),
                    mean_probs=mc.mean_probs[j].half().cpu().numpy(),
                    entropy=mc.entropy[j].half().cpu().numpy(),
                    mutual_information=mc.mutual_information[j].half().cpu().numpy(),
                    variance_predicted=mc.variance_predicted[j].half().cpu().numpy(),
                    n_samples=np.array(n_samples),
                )

    # Merge halves for overall error-detection results.
    overall: dict[str, dict[str, Any]] = {}
    for s in SCORES:
        for p in POPULATIONS:
            h = ScoreHistogram()
            for half in HALVES:
                h.merge(hists[(s, p, half)])
            overall[f"{s}_{p}"] = h.result()

    # Threshold validation: choose on selection half, measure on holdout half.
    thresholds = []
    for target in coverage_targets:
        tau = hists[("entropy", "roi", "selection")].threshold_for_coverage(target)
        thresholds.append(
            {
                "target_coverage": target,
                "threshold_normalised_entropy": tau,
                "selection": hists[("entropy", "roi", "selection")].at_threshold(tau),
                "holdout": hists[("entropy", "roi", "holdout")].at_threshold(tau),
                "holdout_baseline_risk": hists[("entropy", "roi", "holdout")].result()[
                    "error_rate"
                ],
            }
        )
    image_review = []
    sel = [r for r in rows if r["half"] == "selection"]
    hold = [r for r in rows if r["half"] == "holdout"]
    for frac in review_fractions:
        if not sel or not hold:
            break
        tau = float(np.quantile([r["entropy"]["retina_mean"] for r in sel], 1 - frac))
        flagged = [r for r in hold if r["entropy"]["retina_mean"] >= tau]
        kept = [r for r in hold if r["entropy"]["retina_mean"] < tau]
        image_review.append(
            {
                "target_review_fraction": frac,
                "threshold_retina_mean_entropy": tau,
                "holdout_flagged_fraction": len(flagged) / len(hold),
                "holdout_mean_error_flagged": float(
                    np.mean([r["error_1_minus_dice_fg"] for r in flagged])
                )
                if flagged
                else float("nan"),
                "holdout_mean_error_kept": float(
                    np.mean([r["error_1_minus_dice_fg"] for r in kept])
                )
                if kept
                else float("nan"),
            }
        )

    volumes = [r["volume_id"] for r in rows]
    correlations = {
        f"{score}_{region}_vs_{err}": spearman_with_volume_ci(
            [r[score][region] for r in rows], [r[err] for r in rows], volumes, seed=seed
        )
        for score in ("entropy", "mutual_information")
        for region in ("retina_mean", "boundary_zone_mean")
        for err in ("error_1_minus_dice_fg", "boundary_mae_px")
    }
    order = np.argsort([r["entropy"]["retina_mean"] for r in rows])
    errs = np.asarray([rows[k]["error_1_minus_dice_fg"] for k in order])
    image_rc = {
        "coverage": (np.arange(1, len(errs) + 1) / len(errs)).tolist(),
        "risk": (np.cumsum(errs) / np.arange(1, len(errs) + 1)).tolist(),
        "oracle_risk": (np.cumsum(np.sort(errs)) / np.arange(1, len(errs) + 1)).tolist(),
    }

    convergence = _convergence(
        model, data, convergence_samples, convergence_images, seed, cfg, factor, n_classes, fg
    )
    figures = save_uncertainty_figures(
        model, data, rows, out_dir / "figures", n_samples, seed, cfg, factor, num_visualizations
    )

    summary = {
        "uncertainty_id": uid,
        "checkpoint": manifest_path.relative_to(repo_root).as_posix()
        if manifest_path.is_relative_to(repo_root)
        else str(manifest_path),
        "weights_sha256": manifest.weights_sha256,
        "architecture": manifest.model.architecture,
        "dropout": manifest.model.dropout,
        "dataset_version": manifest.dataset_version,
        "split_id": manifest.split_id,
        "split": split,
        "n_images": len(rows),
        "n_volumes": len(set(volumes)),
        "volume_halves": halves,
        "n_samples": n_samples,
        "seed": seed,
        "foreground_classes": fg,
        "calibration": {k: v.result() for k, v in calib.items()},
        "error_detection": overall,
        "inter_grader_disagreement_detection": {s: h.result() for s, h in disagreement.items()},
        "image_level_correlation": correlations,
        "image_level_risk_coverage": image_rc,
        "threshold_validation_pixel": thresholds,
        "threshold_validation_image_review": image_review,
        "convergence": convergence,
        "maps_saved": save_maps,
    }
    (out_dir / "per_image.json").write_text(json.dumps(rows, indent=1), encoding="utf-8")
    (report_dir / "uncertainty_summary.json").write_text(
        json.dumps(
            {k: v for k, v in summary.items() if k != "volume_halves"}, indent=1, default=str
        ),
        encoding="utf-8",
    )
    run = UncertaintyRun(out_dir=out_dir, report_dir=report_dir, summary=summary)
    run.report_path = write_uncertainty_report(run, rows, figures, repo_root)
    return run


def _convergence(
    model: torch.nn.Module,
    data: SplitTensors,
    samples: tuple[int, ...],
    n_images: int,
    seed: int,
    cfg: ExperimentConfig,
    factor: int,
    n_classes: int,
    fg: list[int],
) -> list[dict[str, float]]:
    """How error-detection AUROC, ECE and predictions change with the number of samples."""
    if not samples:
        return []
    device = next(model.parameters()).device
    count = min(n_images, len(data))
    pick = np.linspace(0, len(data) - 1, count).astype(int).tolist()
    fg_t = torch.tensor(fg, device=device)
    ref_pred: dict[int, torch.Tensor] = {}
    out = []
    for n in sorted(samples, reverse=True):
        hist, cal = ScoreHistogram(), CalibrationAccumulator(cfg.evaluation.ece_bins)
        flips, total = 0, 0
        for i in pick:
            mc = mc_predict(
                model,
                data.images[i : i + 1].float().unsqueeze(1).to(device),
                n,
                seed=seed + i,
                amp=cfg.training.amp,
                downsample_factor=factor,
            )
            pred, score = mc.prediction[0], mc.normalised()["entropy"][0]
            if i not in ref_pred:
                ref_pred[i] = pred
            flips += int((pred != ref_pred[i]).sum())
            total += pred.numel()
            for g in torch.nonzero(data.available[i]).flatten().tolist():
                ref = data.labels[i, g].to(device).long()
                valid = ref != IGNORE_INDEX
                roi = valid & (torch.isin(ref, fg_t) | torch.isin(pred, fg_t))
                hist.update(score, (pred != ref) & valid, roi)
                cal.update(mc.mean_probs[0], ref, roi)
        res = hist.result()
        out.append(
            {
                "n_samples": float(n),
                "auroc_entropy_roi": res["auroc"],
                "ece_roi": cal.result()["ece"],
                "prediction_change_vs_max_samples": flips / total if total else math.nan,
            }
        )
    return sorted(out, key=lambda r: r["n_samples"])
