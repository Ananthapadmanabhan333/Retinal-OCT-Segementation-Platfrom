"""Run outputs: curves, segmentation visualisations, experiment report.

* Curves + report (no patient images) -> ``reports/experiments/<run>/`` (version-controlled).
* Visualisations (contain research-only images) -> run directory (git-ignored) + MLflow.
Every number in the report is read from the run's own history/metrics.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

import matplotlib as mpl

mpl.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import torch

from retinaseg import RUO_NOTICE
from retinaseg.data.reporting import BAND_COLOURS
from retinaseg.training.loop_support import format_float

if TYPE_CHECKING:
    from retinaseg.config.schemas import ExperimentConfig
    from retinaseg.data.schema import DatasetIndex
    from retinaseg.models.checkpoint import CheckpointManifest
    from retinaseg.provenance.git import GitInfo
    from retinaseg.training.data import SplitTensors
    from retinaseg.training.loop import RunResult
    from retinaseg.training.losses import DiceCELoss


def _colour(labels: np.ndarray[Any, Any]) -> np.ndarray[Any, Any]:
    rgb = np.zeros((*labels.shape, 3), dtype=np.uint8)
    for value, colour in enumerate(BAND_COLOURS):
        rgb[labels == value] = colour
    rgb[labels == 255] = (128, 128, 128)
    return rgb


def plot_curves(history: list[dict[str, float]], out_dir: Path, n_classes: int) -> list[Path]:
    epochs = [h["epoch"] for h in history]
    out_dir.mkdir(parents=True, exist_ok=True)

    fig, axes = plt.subplots(1, 3, figsize=(15, 4))
    axes[0].plot(epochs, [h["train_loss"] for h in history], label="train (patches, augmented)")
    axes[0].plot(epochs, [h["val_loss"] for h in history], label="validation (full B-scans)")
    axes[0].set(title="Loss (Dice + CE)", xlabel="epoch", ylabel="loss")
    axes[0].legend()
    axes[1].plot(epochs, [h["train_dice_loss"] for h in history], label="train Dice loss")
    axes[1].plot(epochs, [h["train_ce_loss"] for h in history], label="train CE loss")
    axes[1].set(title="Training loss components", xlabel="epoch")
    axes[1].legend()
    axes[2].plot(epochs, [h["learning_rate"] for h in history])
    axes[2].set(title="Learning rate", xlabel="epoch", yscale="log")
    if "gpu_util_mean_pct" in history[0]:
        ax2 = axes[2].twinx()
        ax2.plot(
            epochs, [h.get("gpu_util_mean_pct", np.nan) for h in history], "g:", label="GPU util %"
        )
        ax2.set_ylabel("GPU utilisation (%)", color="g")
    fig.tight_layout()
    training = out_dir / "training_curves.png"
    fig.savefig(training, dpi=110)
    plt.close(fig)

    fig, axes = plt.subplots(1, 2, figsize=(13, 4))
    for c in range(n_classes):
        axes[0].plot(epochs, [h[f"val_dice_c{c}"] for h in history], label=f"class {c}")
        axes[1].plot(epochs, [h[f"val_iou_c{c}"] for h in history], label=f"class {c}")
    axes[0].plot(epochs, [h["val_dice_fg"] for h in history], "k--", lw=2, label="foreground mean")
    axes[1].plot(epochs, [h["val_iou_fg"] for h in history], "k--", lw=2, label="foreground mean")
    axes[0].set(title="Validation Dice", xlabel="epoch", ylim=(0, 1))
    axes[1].set(title="Validation IoU", xlabel="epoch", ylim=(0, 1))
    axes[0].legend(fontsize=8)
    axes[1].legend(fontsize=8)
    fig.tight_layout()
    validation = out_dir / "validation_curves.png"
    fig.savefig(validation, dpi=110)
    plt.close(fig)
    return [training, validation]


@torch.no_grad()
def save_visualizations(
    model: torch.nn.Module,
    data: SplitTensors,
    cfg: ExperimentConfig,
    device: torch.device,
    out_dir: Path,
) -> list[Path]:
    """image | reference (first usable grading) | prediction | disagreement, per sample."""
    from retinaseg.training.loop import pad_to_multiple

    n = min(cfg.tracking.num_visualizations, len(data))
    if n == 0:
        return []
    rng = np.random.default_rng(cfg.training.seed)
    groups = sorted(set(data.diagnosis))
    chosen: list[int] = []
    while len(chosen) < n:
        for g in groups:
            pool = [i for i, d in enumerate(data.diagnosis) if d == g and i not in chosen]
            if pool and len(chosen) < n:
                chosen.append(int(rng.choice(pool)))
        if all(
            not [i for i, d in enumerate(data.diagnosis) if d == g and i not in chosen]
            for g in groups
        ):
            break
    out_dir.mkdir(parents=True, exist_ok=True)
    model.eval()
    paths: list[Path] = []
    for i in chosen:
        x, (h, w) = pad_to_multiple(
            data.images[i : i + 1].float().unsqueeze(1).to(device), cfg.model.downsample_factor
        )
        pred = model(x)[..., :h, :w].argmax(1)[0].cpu().numpy().astype(np.uint8)
        slot = int(torch.nonzero(data.available[i]).flatten()[0])
        ref = data.labels[i, slot].numpy()
        error = (pred != ref) & (ref != 255)
        fig, axes = plt.subplots(1, 4, figsize=(16, 4.4))
        axes[0].imshow(data.images[i].float().numpy(), cmap="gray")
        axes[0].set_title("B-scan (native res.)")
        axes[1].imshow(_colour(ref))
        axes[1].set_title(f"reference: {data.slots[slot]}")
        axes[2].imshow(_colour(pred))
        axes[2].set_title("prediction (best checkpoint)")
        axes[3].imshow(data.images[i].float().numpy(), cmap="gray")
        overlay = np.zeros((*error.shape, 4))
        overlay[error] = (1, 0, 0, 0.7)
        axes[3].imshow(overlay)
        axes[3].set_title(f"disagreement: {error.mean():.2%} of pixels")
        for ax in axes:
            ax.axis("off")
        fig.suptitle(f"{data.image_ids[i]}  ({data.diagnosis[i]})  - {RUO_NOTICE}", fontsize=9)
        fig.tight_layout()
        path = out_dir / f"val_{len(paths):02d}.png"
        fig.savefig(path, dpi=100)
        plt.close(fig)
        paths.append(path)
    model.train()
    return paths


def _metric_table(
    best: dict[str, float], reference: dict[str, float], labels: dict[int, str]
) -> list[str]:
    lines = [
        "| Class | Label | Val Dice | Val IoU | Inter-grader Dice (same val scans) |",
        "|---|---|---|---|---|",
    ]
    for c, name in sorted(labels.items()):
        lines.append(
            f"| {c} | {name} | {format_float(best.get(f'val_dice_c{c}'))} | "
            f"{format_float(best.get(f'val_iou_c{c}'))} | "
            f"{format_float(reference.get(f'ref_intergrader_dice_c{c}'))} |"
        )
    return lines


def write_run_outputs(
    *,
    cfg: ExperimentConfig,
    repo_root: Path,
    result: RunResult,
    model: torch.nn.Module,
    val_data: SplitTensors,
    loss_fn: DiceCELoss,
    device: torch.device,
    reference: dict[str, float],
    env: dict[str, Any],
    git: GitInfo | None,
    config_hash: str,
    manifests: tuple[CheckpointManifest, CheckpointManifest],
    index: DatasetIndex,
    smoke: bool,
) -> Path:
    run_name = result.run_dir.name
    report_dir = (
        result.run_dir / "report" if smoke else repo_root / cfg.tracking.report_dir / run_name
    )
    curves = plot_curves(result.history, report_dir, cfg.model.out_channels)
    visuals = save_visualizations(model, val_data, cfg, device, result.run_dir / "visualizations")
    best_manifest, last_manifest = manifests
    h = result.history
    total_s = h[-1]["elapsed_seconds"]
    gpu = [r["gpu_util_mean_pct"] for r in h if "gpu_util_mean_pct" in r]
    accel = env.get("accelerator", {})
    device_name = (accel.get("devices") or [{}])[0].get("name", str(device))
    fg = cfg.evaluation.foreground_classes
    best = result.best_metrics
    step = max(1, len(h) // 15)
    rows = [h[i] for i in range(0, len(h), step)]
    if rows[-1] is not h[-1]:
        rows.append(h[-1])
    lines = [
        f"# Experiment Report: {run_name}",
        "",
        f"> {RUO_NOTICE}",
        "> **Research-only data** (image licence not granted). Results below are validation-set",
        "> measurements of this single run. They are **not** clinical performance claims and **not**",
        "> test-set results: the test split was not used.",
        "",
        "## 1. Run identity",
        "",
        "| Field | Value |",
        "|---|---|",
        f"| MLflow run ID | `{result.run_id}` (experiment `{cfg.tracking.experiment_name}`) |",
        f"| Config | `{cfg.name}`, hash `{config_hash}` |",
        f"| Dataset / split | `{cfg.data.dataset_version}` / `{cfg.data.split_id}` (ontology {index.ontology_version}) |",
        f"| Code | git `{git.commit if git else 'none'}`{' (dirty)' if git and git.dirty else ''}, engine {best_manifest.engine_version} |",
        f"| Device | {device_name}; torch {env['packages'].get('torch')}, MONAI {env['packages'].get('monai')} |",
        f"| Model | {cfg.model.architecture}, channels {list(cfg.model.channels)}, strides {list(cfg.model.strides)}, "
        f"res units {cfg.model.num_res_units}, norm {cfg.model.norm}, dropout {cfg.model.dropout}, "
        f"{int(_n_params(model)):,} parameters |",
        f"| Data | {len(val_data)} validation B-scans; train patches {list(cfg.data.patch_size)}, "
        f"batch {cfg.training.batch_size}, label strategy `{cfg.data.label_strategy}` |",
        f"| Training | {cfg.training.optimizer} lr {cfg.training.learning_rate}, {cfg.training.scheduler} "
        f"(warm-up {cfg.training.warmup_epochs}), Dice x{cfg.training.dice_weight} + CE x{cfg.training.ce_weight}, "
        f"AMP {cfg.training.amp}, deterministic {cfg.training.deterministic}, seed {cfg.training.seed} |",
        "",
        "## 2. Outcome",
        "",
        f"- Epochs run: **{result.epochs_run}** / {cfg.training.max_epochs}"
        + (
            f" (early stopping, patience {cfg.training.early_stopping_patience})"
            if result.stopped_early
            else ""
        ),
        f"- Best epoch (max validation foreground Dice): **{result.best_epoch}**",
        f"- Total training time: **{total_s / 60:.1f} min**; mean epoch {np.mean([r['epoch_seconds'] for r in h]):.1f} s",
        "- GPU utilisation (nvidia-smi samples, epoch means): "
        + (
            f"mean {np.mean(gpu):.0f} %, range {min(gpu):.0f}-{max(gpu):.0f} %"
            if gpu
            else "not sampled"
        ),
        "- Peak GPU memory allocated by PyTorch: "
        + (
            f"{max(r.get('gpu_mem_peak_allocated_mib', 0) for r in h):.0f} MiB"
            if device.type == "cuda"
            else "n/a (CPU)"
        ),
        "",
        f"### Validation metrics at best epoch (foreground classes = {list(fg) if fg else 'all'})",
        "",
        f"- Foreground Dice **{format_float(best.get('val_dice_fg'))}**, IoU **{format_float(best.get('val_iou_fg'))}**; "
        f"all-class Dice {format_float(best.get('val_dice_mean'))}; validation loss {format_float(best.get('val_loss'))}",
        f"- Human inter-grader reference on the same validation scans: foreground Dice "
        f"**{format_float(reference.get('ref_intergrader_dice_fg'))}** "
        f"({int(reference.get('ref_intergrader_pairs', 0))} grading pairs). Model metrics average over all usable gradings per scan.",
        "",
        *_metric_table(best, reference, index.label_mapping),
        "",
        "> **Comparability caveat:** model scores average agreement with *each* usable grading, whereas the inter-grader column compares graders *with each other*. A model trained on all gradings tends towards their average, which agrees with each individual grader more than graders agree with one another. Model > inter-grader therefore does **not** imply better-than-human accuracy. It is context only.",
        "",
        "## 3. Curves",
        "",
        *[f"![{p.stem}]({p.name})" for p in curves],
        "",
        "## 4. Per-epoch history (subsampled)",
        "",
        "| Epoch | Train loss | Val loss | Val Dice fg | Val IoU fg | LR | Epoch s | GPU util % |",
        "|---|---|---|---|---|---|---|---|",
        *[
            f"| {int(r['epoch'])} | {r['train_loss']:.4f} | {r['val_loss']:.4f} | {r['val_dice_fg']:.4f} | "
            f"{r['val_iou_fg']:.4f} | {r['learning_rate']:.2e} | {r['epoch_seconds']:.1f} | "
            f"{format_float(r.get('gpu_util_mean_pct'), 0)} |"
            for r in rows
        ],
        "",
        "## 5. Artefacts",
        "",
        f"- Best checkpoint: `{(result.run_dir / best_manifest.weights_file).relative_to(repo_root).as_posix()}` "
        f"(epoch {best_manifest.epoch}, `{best_manifest.weights_sha256}`)",
        f"- Last checkpoint: `{(result.run_dir / last_manifest.weights_file).relative_to(repo_root).as_posix()}` "
        f"(epoch {last_manifest.epoch}, `{last_manifest.weights_sha256}`)",
        f"- Segmentation visualisations ({len(visuals)}, contain research-only images, git-ignored): "
        f"`{(result.run_dir / 'visualizations').relative_to(repo_root).as_posix()}/`",
        "- All metrics per epoch: MLflow run above and `history.json` in the run directory.",
        "",
        "## 6. Limitations",
        "",
        f"- Single run, single seed; validation set is {len(val_data)} B-scans from a handful of volumes, so metrics have wide, unquantified uncertainty.",
        "- Labels are model-assisted manual gradings; three graders' boundaries differ (see inter-grader column).",
        "- Overlap metrics only; boundary-distance metrics, calibration and uncertainty are not yet evaluated (later WPs).",
        "- Spatial calibration unverified, so no micrometre measurements.",
        "- Seeded, but not bit-reproducible on GPU: PyTorch's CUDA cross-entropy kernel (nll_loss2d) has no deterministic implementation (warned at run time).",
        "- Research-only images; not usable for any commercial or clinical claim.",
        "",
    ]
    report_dir.mkdir(parents=True, exist_ok=True)
    report = report_dir / "report.md"
    with report.open("x", encoding="utf-8", newline="\n") as handle:
        handle.write("\n".join(lines))
    _ = loss_fn  # kept in signature for future per-class loss reporting
    return report


def _n_params(model: torch.nn.Module) -> int:
    return sum(p.numel() for p in model.parameters())
