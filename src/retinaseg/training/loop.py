"""Training loop with validation, early stopping, checkpoints and MLflow tracking.

All reported numbers come from this loop's own measurements; nothing is estimated.
The test split is never touched here (it stays locked for later, pre-specified use).
"""

from __future__ import annotations

import copy
import json
import math
import os
import random
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import torch

from retinaseg import __version__
from retinaseg.config.loader import config_hash
from retinaseg.config.schemas import ExperimentConfig
from retinaseg.data.preprocessing import PreprocessingConfig
from retinaseg.evaluation.metrics import confusion_counts, dice_iou, nanmean
from retinaseg.models import build_model, count_parameters, save_checkpoint
from retinaseg.provenance import capture_environment, git_info
from retinaseg.training.augment import augment_batch
from retinaseg.training.data import (
    IGNORE_INDEX,
    DataSetupError,
    SplitTensors,
    build_split_tensors,
    load_index,
    load_split_ids,
    sample_batch,
)
from retinaseg.training.gpu_monitor import GpuMonitor
from retinaseg.training.losses import DiceCELoss

# Full-resolution validation/evaluation runs one B-scan at a time (2026-11-21). Scores are
# per image, so this changes memory use, not results: an 8 GB GPU shared with desktop
# programs ran out of memory validating the attention U-Net in batches of 8.
EVAL_BATCH_SIZE = 1


@dataclass
class RunResult:
    run_id: str
    run_dir: Path
    best_epoch: int
    epochs_run: int
    stopped_early: bool
    best_metrics: dict[str, float]
    history: list[dict[str, float]] = field(default_factory=list)
    report_path: Path | None = None


def seed_everything(seed: int, deterministic: bool) -> None:
    os.environ.setdefault("CUBLAS_WORKSPACE_CONFIG", ":4096:8")
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    torch.backends.cudnn.benchmark = False
    torch.backends.cudnn.deterministic = deterministic
    torch.use_deterministic_algorithms(deterministic, warn_only=True)


def resolve_device(choice: str) -> torch.device:
    if choice == "cpu":
        return torch.device("cpu")
    if choice == "cuda" and not torch.cuda.is_available():
        raise RuntimeError("training.device=cuda but CUDA is not available")
    return torch.device("cuda" if torch.cuda.is_available() else "cpu")


def lr_lambda_factory(cfg: ExperimentConfig) -> Any:
    t = cfg.training
    floor = t.min_learning_rate / t.learning_rate

    def factor(epoch: int) -> float:
        if t.warmup_epochs and epoch < t.warmup_epochs:
            # every warm-up epoch runs below the base rate: 1/(W+1), ..., W/(W+1)
            return (epoch + 1) / (t.warmup_epochs + 1)
        if t.scheduler != "cosine":
            return 1.0
        span = max(t.max_epochs - t.warmup_epochs, 1)
        progress = min((epoch - t.warmup_epochs) / span, 1.0)
        return floor + (1 - floor) * 0.5 * (1 + math.cos(math.pi * progress))

    return factor


def build_optimizer(model: torch.nn.Module, cfg: ExperimentConfig) -> torch.optim.Optimizer:
    t = cfg.training
    params = model.parameters()
    if t.optimizer == "sgd":
        return torch.optim.SGD(
            params, lr=t.learning_rate, momentum=t.momentum, weight_decay=t.weight_decay
        )
    cls = torch.optim.AdamW if t.optimizer == "adamw" else torch.optim.Adam
    return cls(params, lr=t.learning_rate, weight_decay=t.weight_decay)


def pad_to_multiple(x: torch.Tensor, multiple: int) -> tuple[torch.Tensor, tuple[int, int]]:
    h, w = x.shape[-2:]
    ph, pw = (-h) % multiple, (-w) % multiple
    if ph or pw:
        x = torch.nn.functional.pad(x, (0, pw, 0, ph))
    return x, (h, w)


@torch.no_grad()
def validate(
    model: torch.nn.Module,
    data: SplitTensors,
    loss_fn: DiceCELoss,
    cfg: ExperimentConfig,
    device: torch.device,
    keep_predictions: int = 0,
) -> tuple[dict[str, float], dict[int, np.ndarray[Any, Any]]]:
    """Validate against every usable grading of every image.

    Per image: loss and per-class Dice/IoU are averaged over available gradings; then
    averaged over images (classes undefined in an image are skipped).
    """
    model.eval()
    n_classes = cfg.model.out_channels
    losses: list[float] = []
    dice_rows: list[np.ndarray[Any, Any]] = []
    iou_rows: list[np.ndarray[Any, Any]] = []
    kept: dict[int, np.ndarray[Any, Any]] = {}
    bs = EVAL_BATCH_SIZE
    for start in range(0, len(data), bs):
        stop = min(start + bs, len(data))
        x = data.images[start:stop].float().unsqueeze(1).to(device)
        x, (h, w) = pad_to_multiple(x, cfg.model.downsample_factor)
        with torch.autocast(
            device_type=device.type,
            dtype=torch.float16,
            enabled=cfg.training.amp and device.type == "cuda",
        ):
            logits = model(x)
        logits = logits[..., :h, :w].float()
        pred = logits.argmax(1)
        for j, i in enumerate(range(start, stop)):
            per_grading_dice, per_grading_iou, per_grading_loss = [], [], []
            for g in torch.nonzero(data.available[i]).flatten().tolist():
                target = data.labels[i, g].long().to(device).unsqueeze(0)
                total, _, _ = loss_fn(logits[j : j + 1], target)
                per_grading_loss.append(float(total))
                d, iou = dice_iou(
                    confusion_counts(pred[j : j + 1], target, n_classes, IGNORE_INDEX)
                )
                per_grading_dice.append(d[0])
                per_grading_iou.append(iou[0])
            losses.append(float(np.mean(per_grading_loss)))
            dice_rows.append(np.asarray(nanmean(np.stack(per_grading_dice), axis=0)))
            iou_rows.append(np.asarray(nanmean(np.stack(per_grading_iou), axis=0)))
            if i < keep_predictions:
                kept[i] = pred[j].to(torch.uint8).cpu().numpy()
    dice = np.asarray(nanmean(np.stack(dice_rows), axis=0))
    iou = np.asarray(nanmean(np.stack(iou_rows), axis=0))
    fg = list(cfg.evaluation.foreground_classes or range(n_classes))
    metrics = {
        "val_loss": float(np.mean(losses)),
        "val_dice_mean": float(np.nanmean(dice)),
        "val_iou_mean": float(np.nanmean(iou)),
        "val_dice_fg": float(np.nanmean(dice[fg])),
        "val_iou_fg": float(np.nanmean(iou[fg])),
        **{f"val_dice_c{c}": float(dice[c]) for c in range(n_classes)},
        **{f"val_iou_c{c}": float(iou[c]) for c in range(n_classes)},
    }
    model.train()
    return metrics, kept


def inter_grader_reference(data: SplitTensors, n_classes: int, fg: list[int]) -> dict[str, float]:
    """Dice/IoU between pairs of human gradings on the same images (context, not a target)."""
    dice_rows, iou_rows = [], []
    for i in range(len(data)):
        avail = torch.nonzero(data.available[i]).flatten().tolist()
        for a_ix, a in enumerate(avail):
            for b in avail[a_ix + 1 :]:
                d, iou = dice_iou(
                    confusion_counts(
                        data.labels[i, a].long().unsqueeze(0),
                        data.labels[i, b].long().unsqueeze(0),
                        n_classes,
                        IGNORE_INDEX,
                    )
                )
                dice_rows.append(d[0])
                iou_rows.append(iou[0])
    if not dice_rows:
        return {}
    dice = np.asarray(nanmean(np.stack(dice_rows), axis=0))
    iou = np.asarray(nanmean(np.stack(iou_rows), axis=0))
    return {
        "ref_intergrader_dice_fg": float(np.nanmean(dice[fg])),
        "ref_intergrader_iou_fg": float(np.nanmean(iou[fg])),
        "ref_intergrader_pairs": float(len(dice_rows)),
        **{f"ref_intergrader_dice_c{c}": float(dice[c]) for c in range(n_classes)},
    }


def _flatten(prefix: str, value: Any, out: dict[str, str]) -> None:
    if isinstance(value, dict):
        for k, v in value.items():
            _flatten(f"{prefix}.{k}" if prefix else str(k), v, out)
    else:
        out[prefix] = json.dumps(value) if isinstance(value, list | tuple) else str(value)


def train(
    cfg: ExperimentConfig,
    repo_root: Path,
    *,
    smoke: bool = False,
    limit_train: int | None = None,
    limit_val: int | None = None,
) -> RunResult:
    """Train one run end to end. ``smoke`` = 1 short epoch, separate experiment, no report."""
    import mlflow

    from retinaseg.training.report import write_run_outputs

    if cfg.data.is_placeholder_dataset or cfg.data.split_id is None:
        raise DataSetupError("config needs a real data.dataset_version and data.split_id")
    split_id = cfg.data.split_id
    t = cfg.training
    if smoke:
        t = t.model_copy(update={"max_epochs": 1, "iterations_per_epoch": 3, "warmup_epochs": 0})
        cfg = cfg.model_copy(update={"training": t})
    seed_everything(t.seed, t.deterministic)
    device = resolve_device(t.device)
    data_root = repo_root / cfg.data.data_root

    index = load_index(data_root, cfg.data.dataset_version)
    if index.ontology_version != cfg.data.ontology_version:
        raise DataSetupError(
            f"index ontology {index.ontology_version} != config {cfg.data.ontology_version}"
        )
    if cfg.model.out_channels != len(index.label_mapping):
        raise DataSetupError(
            f"model.out_channels={cfg.model.out_channels} but the dataset has "
            f"{len(index.label_mapping)} label values"
        )
    ids = load_split_ids(data_root, cfg.data.dataset_version, split_id)
    prep = PreprocessingConfig(normalization=cfg.data.normalization)
    t0 = time.perf_counter()
    train_data = build_split_tensors(index, data_root, ids["train"], prep, limit_train)
    val_data = build_split_tensors(index, data_root, ids["val"], prep, limit_val)
    load_seconds = time.perf_counter() - t0

    fg = list(cfg.evaluation.foreground_classes or range(cfg.model.out_channels))
    reference = inter_grader_reference(val_data, cfg.model.out_channels, fg)

    model = build_model(cfg.model).to(device)
    optimizer = build_optimizer(model, cfg)
    lr_factor = lr_lambda_factory(cfg)
    plateau = (
        torch.optim.lr_scheduler.ReduceLROnPlateau(
            optimizer,
            mode="max",
            factor=t.plateau_factor,
            patience=t.plateau_patience,
            min_lr=t.min_learning_rate,
        )
        if t.scheduler == "plateau"
        else None
    )
    loss_fn = DiceCELoss(cfg.model.out_channels, t.dice_weight, t.ce_weight)
    use_amp = t.amp and device.type == "cuda"
    scaler = torch.amp.GradScaler(device.type, enabled=use_amp)
    cpu_gen = torch.Generator().manual_seed(t.seed)
    dev_gen = torch.Generator(device=device).manual_seed(t.seed + 1)
    iters = t.iterations_per_epoch or math.ceil(len(train_data) / t.batch_size)

    git = git_info(repo_root)
    env = capture_environment()
    chash = config_hash(cfg)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    experiment = cfg.tracking.experiment_name + ("-smoke" if smoke else "")
    tracking_uri = cfg.tracking.tracking_uri
    if tracking_uri.startswith("sqlite:///") and not tracking_uri.startswith("sqlite:////"):
        db = repo_root / tracking_uri.removeprefix("sqlite:///")
        db.parent.mkdir(parents=True, exist_ok=True)
        tracking_uri = "sqlite:///" + db.as_posix()
    mlflow.set_tracking_uri(tracking_uri)
    if mlflow.get_experiment_by_name(experiment) is None:
        artifacts = (repo_root / cfg.tracking.artifact_location).resolve()
        artifacts.mkdir(parents=True, exist_ok=True)
        mlflow.create_experiment(experiment, artifact_location=artifacts.as_uri())
    mlflow.set_experiment(experiment)

    history: list[dict[str, float]] = []
    best_score, best_epoch, best_state, best_metrics = -math.inf, -1, None, {}
    stale, stopped_early = 0, False
    with (
        mlflow.start_run(run_name=f"{cfg.name}-{stamp}") as run,
        GpuMonitor(cfg.tracking.gpu_sample_seconds) as gpu,
    ):
        run_id = run.info.run_id
        run_dir = (
            repo_root
            / cfg.tracking.output_dir
            / ("smoke" if smoke else "")
            / f"{cfg.name}-{stamp}-{run_id[:8]}"
        )
        run_dir.mkdir(parents=True, exist_ok=False)
        params: dict[str, str] = {}
        _flatten("", cfg.model_dump(mode="json"), params)
        mlflow.log_params(params)
        mlflow.set_tags(
            {
                "config_hash": chash,
                "dataset_version": cfg.data.dataset_version,
                "split_id": cfg.data.split_id,
                "git_commit": git.commit if git else "none",
                "git_dirty": str(git.dirty) if git else "unknown",
                "engine_version": __version__,
                "research_only": str(index.research_only),
                "device": str(device),
                "smoke": str(smoke),
            }
        )
        mlflow.log_metrics(
            {
                "n_train_images": float(len(train_data)),
                "n_val_images": float(len(val_data)),
                "n_parameters": float(count_parameters(model)),
                "data_load_seconds": load_seconds,
                **reference,
            },
            step=0,
        )
        (run_dir / "environment.json").write_text(json.dumps(env, indent=1), encoding="utf-8")
        (run_dir / "config.json").write_text(cfg.model_dump_json(indent=1), encoding="utf-8")

        run_start = time.perf_counter()
        model.train()
        for epoch in range(t.max_epochs):
            if plateau is None or epoch < t.warmup_epochs:
                for group in optimizer.param_groups:
                    group["lr"] = t.learning_rate * lr_factor(epoch)
            lr = float(optimizer.param_groups[0]["lr"])
            epoch_start = time.perf_counter()
            if device.type == "cuda":
                torch.cuda.reset_peak_memory_stats(device)
            totals = {"loss": 0.0, "dice_loss": 0.0, "ce_loss": 0.0}
            optimizer.zero_grad(set_to_none=True)
            for it in range(iters):
                x, y = sample_batch(
                    train_data, t.batch_size, cfg.data.patch_size, cfg.data.label_strategy, cpu_gen
                )
                x, y = x.to(device, non_blocking=True), y.to(device, non_blocking=True)
                x, y = augment_batch(x, y, cfg.augmentation, dev_gen)
                with torch.autocast(device_type=device.type, dtype=torch.float16, enabled=use_amp):
                    logits = model(x)
                total, dice_l, ce_l = loss_fn(logits, y)
                scaler.scale(total / t.grad_accum_steps).backward()
                if (it + 1) % t.grad_accum_steps == 0 or it + 1 == iters:
                    if t.grad_clip_norm is not None:
                        scaler.unscale_(optimizer)
                        torch.nn.utils.clip_grad_norm_(model.parameters(), t.grad_clip_norm)
                    scaler.step(optimizer)
                    scaler.update()
                    optimizer.zero_grad(set_to_none=True)
                totals["loss"] += float(total.detach())
                totals["dice_loss"] += float(dice_l.detach())
                totals["ce_loss"] += float(ce_l.detach())
            if not math.isfinite(totals["loss"]):
                raise FloatingPointError(f"non-finite training loss at epoch {epoch}")
            train_seconds = time.perf_counter() - epoch_start
            val_metrics, _ = validate(model, val_data, loss_fn, cfg, device)
            if plateau is not None and epoch >= t.warmup_epochs:
                plateau.step(val_metrics["val_dice_fg"])
            row: dict[str, float] = {
                "epoch": float(epoch + 1),
                "train_loss": totals["loss"] / iters,
                "train_dice_loss": totals["dice_loss"] / iters,
                "train_ce_loss": totals["ce_loss"] / iters,
                "learning_rate": lr,
                "epoch_seconds": time.perf_counter() - epoch_start,
                "train_seconds": train_seconds,
                "elapsed_seconds": time.perf_counter() - run_start,
                **val_metrics,
                **gpu.pop_summary(),
            }
            if device.type == "cuda":
                row["gpu_mem_peak_allocated_mib"] = torch.cuda.max_memory_allocated(device) / 2**20
            history.append(row)
            mlflow.log_metrics({k: v for k, v in row.items() if k != "epoch"}, step=epoch + 1)
            print(
                f"epoch {epoch + 1:3d}/{t.max_epochs} loss {row['train_loss']:.4f} "
                f"val_loss {row['val_loss']:.4f} val_dice_fg {row['val_dice_fg']:.4f} "
                f"lr {lr:.2e} {row['epoch_seconds']:.1f}s",
                flush=True,
            )
            score = val_metrics["val_dice_fg"]
            if score > best_score:
                best_score, best_epoch, best_metrics, stale = score, epoch + 1, val_metrics, 0
                best_state = copy.deepcopy(
                    {k: v.detach().cpu() for k, v in model.state_dict().items()}
                )
            else:
                stale += 1
                if t.early_stopping_patience and stale >= t.early_stopping_patience:
                    stopped_early = True
                    break

        manifest_common: dict[str, Any] = {
            "model": cfg.model,
            "config_hash": chash,
            "dataset_version": cfg.data.dataset_version,
            "split_id": cfg.data.split_id,
            "ontology_version": index.ontology_version,
            "label_mapping": index.label_mapping,
            "git_commit": git.commit if git else None,
            "git_dirty": git.dirty if git else None,
            "engine_version": __version__,
            "research_only": index.research_only,
            "created_utc": datetime.now(UTC).replace(microsecond=0).isoformat(),
        }
        if os.environ.get("RETINASEG_JOB_ID"):  # platform job: who requested it (two-person rule)
            manifest_common["lineage"] = {"job_id": os.environ["RETINASEG_JOB_ID"]}
        last_manifest = save_checkpoint(
            model,
            run_dir,
            "last",
            {
                **manifest_common,
                "epoch": len(history),
                "metrics": dict(history[-1].items()),
            },
        )
        if best_state is None:
            raise RuntimeError("no epoch completed; nothing to checkpoint")
        model.load_state_dict(best_state)
        best_manifest = save_checkpoint(
            model,
            run_dir,
            "best",
            {**manifest_common, "epoch": best_epoch, "metrics": best_metrics},
        )
        (run_dir / "history.json").write_text(json.dumps(history, indent=1), encoding="utf-8")
        result = RunResult(
            run_id=run_id,
            run_dir=run_dir,
            best_epoch=best_epoch,
            epochs_run=len(history),
            stopped_early=stopped_early,
            best_metrics=best_metrics,
            history=history,
        )
        mlflow.log_metrics(
            {
                "best_epoch": float(best_epoch),
                "epochs_run": float(len(history)),
                "total_training_seconds": time.perf_counter() - run_start,
                **{f"best_{k}": v for k, v in best_metrics.items()},
            }
        )
        result.report_path = write_run_outputs(
            cfg=cfg,
            repo_root=repo_root,
            result=result,
            model=model,
            val_data=val_data,
            loss_fn=loss_fn,
            device=device,
            reference=reference,
            env=env,
            git=git,
            config_hash=chash,
            manifests=(best_manifest, last_manifest),
            index=index,
            smoke=smoke,
        )
        mlflow.log_artifacts(str(run_dir))
    return result
