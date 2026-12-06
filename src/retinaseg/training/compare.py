"""Controlled architecture comparison (ADR-0016).

Trains every config under every seed with identical data, split, augmentation, input
resolution and training settings (enforced: configs may differ only in architecture
and name), evaluates each best checkpoint with the same evaluator on the same
validation B-scans, benchmarks inference, and writes a comparative report.

Statistics: per-image metrics are averaged across seeds per model, then per volume;
differences between models are paired by volume and summarised with a cluster
(volume-level) bootstrap 95 % CI. Findings text is generated from those intervals.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import matplotlib as mpl

mpl.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import torch

from retinaseg import RUO_NOTICE
from retinaseg.config.loader import config_hash, load_experiment_config
from retinaseg.config.schemas import ExperimentConfig
from retinaseg.data.preprocessing import PreprocessingConfig
from retinaseg.evaluation.metrics import nanmean
from retinaseg.evaluation.segmentation import benchmark_inference, evaluate_model
from retinaseg.models import count_parameters, load_checkpoint
from retinaseg.provenance import git_info
from retinaseg.training.data import build_split_tensors, load_index, load_split_ids
from retinaseg.training.loop import EVAL_BATCH_SIZE, resolve_device, train
from retinaseg.training.loop_support import format_float

ALLOWED_DIFFERENCES = {"name", "description", "model.architecture"}
# metric key -> (label, higher_is_better)
HEADLINE = {
    "dice_fg": ("Dice (foreground mean)", True),
    "iou_fg": ("IoU (foreground mean)", True),
    "mae_all": ("Boundary MAE (px, mean of boundaries)", False),
    "hd95_fg": ("HD95 (px, foreground mean)", False),
}


class ComparisonError(RuntimeError):
    """Configs are not comparable under identical conditions."""


def _flatten(d: Any, prefix: str = "") -> dict[str, Any]:
    if isinstance(d, dict):
        out: dict[str, Any] = {}
        for k, v in d.items():
            out.update(_flatten(v, f"{prefix}.{k}" if prefix else k))
        return out
    return {prefix: d}


def config_differences(configs: list[ExperimentConfig]) -> dict[str, list[Any]]:
    flat = [_flatten(c.model_dump(mode="json")) for c in configs]
    keys = sorted(set().union(*flat))
    return {
        k: [f.get(k) for f in flat] for k in keys if len({json.dumps(f.get(k)) for f in flat}) > 1
    }


def check_identical_conditions(configs: list[ExperimentConfig]) -> dict[str, list[Any]]:
    diffs = config_differences(configs)
    illegal = set(diffs) - ALLOWED_DIFFERENCES
    if illegal:
        raise ComparisonError(f"configs differ beyond architecture/name: {sorted(illegal)}")
    if len({c.model.architecture for c in configs}) != len(configs):
        raise ComparisonError("each config must use a different architecture")
    return diffs


def paired_volume_bootstrap(
    a: dict[str, float], b: dict[str, float], n_boot: int = 10_000, seed: int = 0
) -> dict[str, float]:
    """Mean of (b - a) over volumes with a cluster-bootstrap 95 % CI."""
    vols = sorted(set(a) & set(b))
    diffs = np.asarray([b[v] - a[v] for v in vols], dtype=np.float64)
    diffs = diffs[np.isfinite(diffs)]
    if diffs.size == 0:
        return {
            "mean_diff": float("nan"),
            "ci_low": float("nan"),
            "ci_high": float("nan"),
            "n_volumes": 0.0,
        }
    rng = np.random.default_rng(seed)
    boots = diffs[rng.integers(0, diffs.size, size=(n_boot, diffs.size))].mean(axis=1)
    return {
        "mean_diff": float(diffs.mean()),
        "ci_low": float(np.percentile(boots, 2.5)),
        "ci_high": float(np.percentile(boots, 97.5)),
        "n_volumes": float(diffs.size),
        "volumes_favouring_b": float(np.sum(diffs > 0)),
    }


def finding(label: str, higher_better: bool, stats: dict[str, float], a: str, b: str) -> str:
    lo, hi, m = stats["ci_low"], stats["ci_high"], stats["mean_diff"]
    if not np.isfinite(m):
        return f"- {label}: not estimable."
    ci = f"{m:+.4f} (95% CI {lo:+.4f} to {hi:+.4f}, {int(stats['n_volumes'])} volumes)"
    if lo <= 0 <= hi:
        verdict = "the interval includes 0: **no reliable difference detected** at this sample size"
    else:
        better = b if (m > 0) == higher_better else a
        verdict = f"the interval excludes 0: **favours {better}**"
    return f"- {label}, {b} - {a}: {ci}; {verdict}."


def _image_scalars(row: dict[str, Any], fg: list[int]) -> dict[str, float]:
    return {
        "dice_fg": float(nanmean(np.asarray(row["dice"])[fg])),
        "iou_fg": float(nanmean(np.asarray(row["iou"])[fg])),
        "mae_all": float(nanmean(np.asarray(row["mae"]))),
        "hd95_fg": float(nanmean(np.asarray(row["hd95"])[fg])),
    }


@dataclass
class ModelRuns:
    label: str
    architecture: str
    reference: bool = False
    runs: list[dict[str, Any]] = field(default_factory=list)


def _attention_figure(
    model: torch.nn.Module, data: Any, device: torch.device, out: Path, n: int = 2
) -> list[Path]:
    from retinaseg.models.unet2d import UNet2D

    if not isinstance(model, UNet2D) or not model.attention:
        return []
    out.mkdir(parents=True, exist_ok=True)
    paths = []
    model.eval()
    for k, i in enumerate(np.linspace(0, len(data) - 1, n).astype(int).tolist()):
        x = data.images[i : i + 1].float().unsqueeze(1).to(device)
        with torch.no_grad():
            model(x, keep_attention=True)
        maps = model.last_attention
        fig, axes = plt.subplots(1, len(maps) + 1, figsize=(4 * (len(maps) + 1), 4))
        axes[0].imshow(data.images[i].float().numpy(), cmap="gray")
        axes[0].set_title("B-scan")
        for ax, (lvl, a) in zip(axes[1:], enumerate(maps), strict=True):
            ax.imshow(a[0, 0].float().cpu().numpy(), cmap="magma", vmin=0, vmax=1)
            ax.set_title(f"gate {lvl} ({a.shape[-2]}x{a.shape[-1]})")
        for ax in axes:
            ax.axis("off")
        fig.suptitle(
            f"{data.image_ids[i]} - attention coefficients (coarse -> fine). {RUO_NOTICE}",
            fontsize=8,
        )
        fig.tight_layout()
        path = out / f"attention_{k}.png"
        fig.savefig(path, dpi=90)
        plt.close(fig)
        paths.append(path)
    model.train()
    return paths


def run_comparison(
    config_paths: list[Path],
    seeds: list[int],
    repo_root: Path,
    reference_manifests: list[Path] | None = None,
    smoke: bool = False,
) -> Path:
    configs = [load_experiment_config(p) for p in config_paths]
    diffs = check_identical_conditions(configs)
    base = configs[0]
    device = resolve_device(base.training.device)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    comp_id = f"compare-{stamp}"
    work = (
        repo_root / base.tracking.output_dir / ("smoke" if smoke else "") / "comparisons" / comp_id
    )
    report_dir = (
        work / "report" if smoke else repo_root / base.tracking.report_dir / "comparisons" / comp_id
    )
    work.mkdir(parents=True, exist_ok=False)
    report_dir.mkdir(parents=True, exist_ok=True)

    models: list[ModelRuns] = []
    for cfg in configs:
        group = ModelRuns(label=cfg.model.architecture, architecture=cfg.model.architecture)
        for seed in seeds:
            run_cfg = cfg.model_copy(
                update={
                    "name": f"{cfg.name}-s{seed}",
                    "training": cfg.training.model_copy(update={"seed": seed}),
                }
            )
            result = train(run_cfg, repo_root, smoke=smoke)
            group.runs.append(
                {
                    "seed": seed,
                    "run_id": result.run_id,
                    "manifest": result.run_dir / "best.json",
                    "epochs_run": result.epochs_run,
                    "best_epoch": result.best_epoch,
                    "stopped_early": result.stopped_early,
                    "history": result.history,
                    "config_hash": config_hash(run_cfg),
                }
            )
        models.append(group)
    for manifest in reference_manifests or []:
        _, m = load_checkpoint(manifest)
        hist_path = manifest.parent / "history.json"
        history = json.loads(hist_path.read_text(encoding="utf-8")) if hist_path.is_file() else []
        models.append(
            ModelRuns(
                label=f"{m.model.architecture} (reference)",
                architecture=m.model.architecture,
                reference=True,
                runs=[
                    {
                        "seed": None,
                        "run_id": manifest.parent.name,
                        "manifest": manifest,
                        "epochs_run": len(history),
                        "best_epoch": m.epoch,
                        "stopped_early": None,
                        "history": history,
                        "config_hash": m.config_hash,
                    }
                ],
            )
        )

    # Identical evaluation data for every model.
    data_root = repo_root / base.data.data_root
    index = load_index(data_root, base.data.dataset_version)
    if base.data.split_id is None:
        raise ComparisonError("data.split_id is required for a comparison")
    ids = load_split_ids(data_root, base.data.dataset_version, base.data.split_id)
    val = build_split_tensors(
        index,
        data_root,
        ids["val"],
        PreprocessingConfig(normalization=base.data.normalization),
        limit=8 if smoke else None,
    )
    n_classes = base.model.out_channels
    fg = list(base.evaluation.foreground_classes or range(n_classes))
    shape = (int(val.images.shape[1]), int(val.images.shape[2]))
    attention_paths: list[Path] = []
    for group in models:
        for run in group.runs:
            model, ckpt = load_checkpoint(run["manifest"], map_location=device)
            model.to(device)
            if (
                ckpt.dataset_version != base.data.dataset_version
                or ckpt.split_id != base.data.split_id
            ):
                raise ComparisonError(f"{run['manifest']}: trained on different data/split")
            ev = evaluate_model(
                model,
                val,
                n_classes,
                fg,
                device,
                ckpt.model.downsample_factor,
                base.training.amp,
                EVAL_BATCH_SIZE,
            )
            run["eval_rows"] = ev.rows
            run["summary"] = ev.summary
            run["benchmark"] = benchmark_inference(
                model, shape, device, base.training.amp, iters=10 if smoke else 50
            )
            run["params"] = count_parameters(model)
            peaks = [
                h.get("gpu_mem_peak_allocated_mib")
                for h in run["history"]
                if "gpu_mem_peak_allocated_mib" in h
            ]
            run["train_peak_mem_mib"] = max(peaks) if peaks else float("nan")
            run["train_minutes"] = (
                run["history"][-1]["elapsed_seconds"] / 60 if run["history"] else float("nan")
            )
            run["epoch_seconds"] = (
                float(np.mean([h["epoch_seconds"] for h in run["history"]]))
                if run["history"]
                else float("nan")
            )
            if not attention_paths and not group.reference:
                attention_paths = _attention_figure(model, val, device, work / "attention_maps")
            del model
            if device.type == "cuda":
                torch.cuda.empty_cache()

    # Per-model, per-image scalars averaged across seeds -> per-volume means.
    per_volume: dict[str, dict[str, dict[str, float]]] = {}
    for group in models:
        scalars: dict[str, dict[str, list[float]]] = {}
        vol_of: dict[str, str] = {}
        for run in group.runs:
            for row in run["eval_rows"]:
                vol_of[row["image_id"]] = row["volume_id"]
                for k, v in _image_scalars(row, fg).items():
                    scalars.setdefault(k, {}).setdefault(row["image_id"], []).append(v)
        per_volume[group.label] = {}
        for k, by_image in scalars.items():
            vols: dict[str, list[float]] = {}
            for image_id, vals in by_image.items():
                vols.setdefault(vol_of[image_id], []).append(float(np.nanmean(vals)))
            per_volume[group.label][k] = {v: float(np.nanmean(x)) for v, x in vols.items()}

    trained = [g for g in models if not g.reference]
    a, b = trained[0].label, trained[1].label if len(trained) > 1 else trained[0].label
    stats = (
        {k: paired_volume_bootstrap(per_volume[a][k], per_volume[b][k]) for k in HEADLINE}
        if len(trained) > 1
        else {}
    )
    per_seed: dict[str, list[float]] = {}
    if len(trained) > 1:
        for ra, rb in zip(trained[0].runs, trained[1].runs, strict=True):
            for k in HEADLINE:
                per_seed.setdefault(k, []).append(rb["summary"][k] - ra["summary"][k])

    curves = _plot_curves(models, report_dir)
    summary_json = {
        "comparison_id": comp_id,
        "seeds": seeds,
        "config_differences": diffs,
        "models": [
            {
                "label": g.label,
                "reference": g.reference,
                "runs": [
                    {
                        k: (str(v) if isinstance(v, Path) else v)
                        for k, v in r.items()
                        if k not in ("eval_rows", "history")
                    }
                    for r in g.runs
                ],
            }
            for g in models
        ],
        "paired_bootstrap": stats,
        "per_seed_differences": per_seed,
    }
    (report_dir / "comparison.json").write_text(
        json.dumps(summary_json, indent=1, default=str), encoding="utf-8"
    )
    (work / "per_image_metrics.json").write_text(
        json.dumps({g.label: [r["eval_rows"] for r in g.runs] for g in models}, default=str),
        encoding="utf-8",
    )
    report = _write_report(
        report_dir,
        comp_id,
        configs,
        config_paths,
        seeds,
        diffs,
        models,
        stats,
        per_seed,
        curves,
        attention_paths,
        work,
        repo_root,
        val,
        fg,
        n_classes,
        index.label_mapping,
        a,
        b,
        device,
    )
    return report


def _ms(values: list[float], digits: int = 4) -> str:
    vals = np.asarray([v for v in values if v is not None and np.isfinite(v)], dtype=np.float64)
    if vals.size == 0:
        return "n/a"
    if vals.size == 1:
        return f"{vals[0]:.{digits}f}"
    return f"{vals.mean():.{digits}f} ± {vals.std(ddof=1):.{digits}f}"


def _plot_curves(models: list[ModelRuns], out: Path) -> Path:
    fig, axes = plt.subplots(1, 2, figsize=(13, 4))
    for group in models:
        hs = [r["history"] for r in group.runs if r["history"]]
        if not hs:
            continue
        n = min(len(h) for h in hs)
        ep = np.arange(1, n + 1)
        for ax, key in zip(axes, ("val_dice_fg", "val_loss"), strict=True):
            arr = np.asarray([[h[i][key] for i in range(n)] for h in hs])
            ax.plot(
                ep,
                arr.mean(0),
                label=f"{group.label} (n={len(hs)})",
                ls="--" if group.reference else "-",
            )
            if len(hs) > 1:
                ax.fill_between(ep, arr.min(0), arr.max(0), alpha=0.2)
    axes[0].set(title="Validation foreground Dice (mean, min-max over seeds)", xlabel="epoch")
    axes[1].set(title="Validation loss", xlabel="epoch", yscale="log")
    for ax in axes:
        ax.legend(fontsize=8)
    fig.tight_layout()
    path = out / "comparison_curves.png"
    fig.savefig(path, dpi=110)
    plt.close(fig)
    return path


def _write_report(
    report_dir: Path,
    comp_id: str,
    configs: list[ExperimentConfig],
    config_paths: list[Path],
    seeds: list[int],
    diffs: dict[str, list[Any]],
    models: list[ModelRuns],
    stats: dict[str, dict[str, float]],
    per_seed: dict[str, list[float]],
    curves: Path,
    attention_paths: list[Path],
    work: Path,
    repo_root: Path,
    val: Any,
    fg: list[int],
    n_classes: int,
    labels: dict[int, str],
    a: str,
    b: str,
    device: torch.device,
) -> Path:
    git = git_info(repo_root)
    base = configs[0]
    lines = [
        f"# Comparative Experiment Report: {comp_id}",
        "",
        f"> {RUO_NOTICE}",
        "> Research-only data. **Validation-set** comparison (the test split stays locked). Numbers are",
        "> measured by this comparison run; nothing is estimated or carried over by hand.",
        "",
        "## 1. Question and design",
        "",
        f"Does adding attention gates to the skip connections change retinal layer segmentation quality? "
        f"`{a}` and `{b}` are built from identical in-house blocks (ADR-0016) and differ **only** in the "
        f"attention gates. Each is trained with {len(seeds)} seed(s) ({', '.join(map(str, seeds))}).",
        "",
        "| Condition | Value (identical for all trained models) |",
        "|---|---|",
        f"| Dataset / split | `{base.data.dataset_version}` / `{base.data.split_id}`; evaluation on {len(val)} validation B-scans, "
        f"{len({i.rsplit('/', 1)[0] for i in val.image_ids})} volumes |",
        f"| Input resolution | native {val.images.shape[1]}x{val.images.shape[2]} px (validation, unresized); training patches {list(base.data.patch_size)} |",
        f"| Augmentation | {base.augmentation.model_dump()} |",
        f"| Training | {base.training.optimizer} lr {base.training.learning_rate}, {base.training.scheduler}, warm-up "
        f"{base.training.warmup_epochs}, {base.training.max_epochs} epochs max, batch {base.training.batch_size}, "
        f"Dicex{base.training.dice_weight}+CEx{base.training.ce_weight}, AMP {base.training.amp}, early stopping "
        f"{base.training.early_stopping_patience} |",
        f"| Model (shared) | channels {list(base.model.channels)}, strides {list(base.model.strides)}, norm {base.model.norm}, "
        f"dropout {base.model.dropout}, upsample {base.model.upsample} |",
        f"| Configs | {', '.join(f'`{p.as_posix()}`' for p in config_paths)}; enforced differences: "
        f"{', '.join(f'`{k}`' for k in diffs) or 'none'} |",
        f"| Code | git `{git.commit if git else 'none'}`{' (dirty)' if git and git.dirty else ''}; device {device} |",
        "",
        "## 2. Runs",
        "",
        "| Model | Seed | MLflow run / source | Epochs | Best epoch | Train min | s/epoch |",
        "|---|---|---|---|---|---|---|",
    ]
    for g in models:
        for r in g.runs:
            lines.append(
                f"| {g.label} | {r['seed'] if r['seed'] is not None else '-'} | `{r['run_id']}` | {r['epochs_run']} | "
                f"{r['best_epoch']} | {format_float(r['train_minutes'], 1)} | {format_float(r['epoch_seconds'], 1)} |"
            )
    lines += [
        "",
        "## 3. Segmentation quality (validation; mean ± SD over seeds)",
        "",
        "| Model | Dice fg | IoU fg | Boundary MAE (px) | Boundary bias (px) | HD95 fg (px) | HD95 missing-class cases |",
        "|---|---|---|---|---|---|---|",
    ]
    for g in models:
        s = [r["summary"] for r in g.runs]
        lines.append(
            f"| {g.label} | {_ms([x['dice_fg'] for x in s])} | {_ms([x['iou_fg'] for x in s])} | "
            f"{_ms([x['mae_all'] for x in s], 3)} | {_ms([x['bias_all'] for x in s], 3)} | "
            f"{_ms([x['hd95_fg'] for x in s], 2)} | {int(sum(x['hd95_missing_total'] for x in s))} |"
        )
    lines += ["", "Per class / boundary (mean over seeds):", ""]
    header = (
        "| Model | " + " | ".join(f"Dice {c}:{labels.get(c, c)}" for c in range(n_classes)) + " |"
    )
    lines += [header, "|---|" + "---|" * n_classes]
    for g in models:
        lines.append(
            f"| {g.label} | "
            + " | ".join(_ms([r["summary"][f"dice_{c}"] for r in g.runs]) for c in range(n_classes))
            + " |"
        )
    lines += [
        "",
        "| Model | " + " | ".join(f"HD95 {c}" for c in range(n_classes)) + " |",
        "|---|" + "---|" * n_classes,
    ]
    for g in models:
        lines.append(
            f"| {g.label} | "
            + " | ".join(
                _ms([r["summary"][f"hd95_{c}"] for r in g.runs], 2) for c in range(n_classes)
            )
            + " |"
        )
    lines += [
        "",
        "| Model | " + " | ".join(f"MAE boundary {k}/{k + 1}" for k in range(n_classes - 1)) + " |",
        "|---|" + "---|" * (n_classes - 1),
    ]
    for g in models:
        lines.append(
            f"| {g.label} | "
            + " | ".join(
                _ms([r["summary"][f"mae_{k}"] for r in g.runs], 3) for k in range(n_classes - 1)
            )
            + " |"
        )
    lines += [
        "",
        "Boundary k/k+1 = top of band k+1 (OCT5k: 0/1 ILM, 1/2 OPL, 2/3 IS-OS, 3/4 IBRPE, 4/5 OBRPE).",
        "",
        "## 4. Efficiency (this machine)",
        "",
        "| Model | Parameters | Latency b=1 (ms, median) | Throughput b=8 (img/s) | Inference peak mem b=1 / b=8 (MiB) | Training peak mem (MiB) |",
        "|---|---|---|---|---|---|",
    ]
    for g in models:
        bm = [r["benchmark"] for r in g.runs]
        lines.append(
            f"| {g.label} | {g.runs[0]['params']:,} | {_ms([x['latency_ms_median_b1'] for x in bm], 2)} | "
            f"{_ms([x['throughput_img_per_s_b8'] for x in bm], 1)} | "
            f"{_ms([x.get('inference_peak_mem_mib_b1', float('nan')) for x in bm], 0)} / "
            f"{_ms([x.get('inference_peak_mem_mib_b8', float('nan')) for x in bm], 0)} | "
            f"{_ms([r['train_peak_mem_mib'] for r in g.runs], 0)} |"
        )
    lines += [
        "",
        "Latency: AMP fp16, native-size input, CUDA-synchronised, after warm-up. Laptop GPU clocks vary with power/thermal state.",
        "",
        f"## 5. Paired comparison: {b} - {a}",
        "",
        "Per-image metrics averaged over seeds, then per volume; difference paired by volume; 95 % CI from "
        "10,000 volume-level bootstrap resamples. Positive Dice/IoU differences favour "
        f"{b}; for MAE/HD95 negative differences favour {b}.",
        "",
    ]
    if stats:
        for k, (label, hib) in HEADLINE.items():
            lines.append(finding(label, hib, stats[k], a, b))
        lines += ["", "Per-seed differences (seed-paired summary metrics):", ""]
        for k, (label, _) in HEADLINE.items():
            lines.append(f"- {label}: " + ", ".join(f"{d:+.4f}" for d in per_seed.get(k, [])))
    else:
        lines.append("Not computed (fewer than two trained models).")
    lines += [
        "",
        "## 6. Curves",
        "",
        f"![comparison curves]({curves.name})",
        "",
        "## 7. Attention maps",
        "",
        (
            f"{len(attention_paths)} figure(s) of gate coefficients (contain research-only images, git-ignored): "
            f"`{(work / 'attention_maps').relative_to(repo_root).as_posix()}/`"
        )
        if attention_paths
        else "None (no in-house attention model).",
        "",
        "## 8. Limitations",
        "",
        f"- Validation set: {len(val)} B-scans from {len({i.rsplit('/', 1)[0] for i in val.image_ids})} volumes; "
        "intervals are wide and volume-level only.",
        "- Model selection (best epoch) used the same validation set as this comparison, so absolute values are optimistic for every model equally.",
        "- Each model's result is an average of seeds; seeds also change data sampling and augmentation order.",
        "- Not bit-reproducible on GPU (non-deterministic CUDA cross-entropy kernel).",
        "- Reference rows (if any) come from earlier runs with a different implementation and their own seeds; they are context, not part of the controlled comparison.",
        "- Research-only images; no clinical or commercial claim.",
        "",
    ]
    path = report_dir / "report.md"
    with path.open("x", encoding="utf-8", newline="\n") as handle:
        handle.write("\n".join(lines))
    return path
