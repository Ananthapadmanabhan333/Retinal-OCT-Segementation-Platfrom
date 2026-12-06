"""One learning step: full retraining, incremental fine-tuning, or fine-tuning with replay.

The three methods share this loop so that they differ only where ADR-0020 says they differ:
the starting weights (scratch or parent), the training sources and their mixing weights, and
the recipe. Model selection uses the mean foreground Dice over every validation source, with
equal weight per source. The output is a create-only, hash-verified **candidate** checkpoint
whose manifest carries the full lineage.
"""

from __future__ import annotations

import copy
import json
import math
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import torch

from retinaseg import __version__
from retinaseg.config.loader import config_hash
from retinaseg.config.schemas import ExperimentConfig
from retinaseg.continual_learning.data import Source, sample_mixture
from retinaseg.continual_learning.protocol import Recipe
from retinaseg.models import build_model, save_checkpoint
from retinaseg.models.checkpoint import CheckpointManifest
from retinaseg.provenance import git_info
from retinaseg.training.augment import augment_batch
from retinaseg.training.data import SplitTensors
from retinaseg.training.loop import build_optimizer, seed_everything, validate
from retinaseg.training.losses import DiceCELoss


@dataclass
class LearnResult:
    run_dir: Path
    manifest_path: Path
    manifest: CheckpointManifest
    best_epoch: int
    best_score: float
    epochs_run: int
    train_seconds: float
    history: list[dict[str, float]] = field(default_factory=list)


def recipe_config(cfg: ExperimentConfig, recipe: Recipe, seed: int, name: str) -> ExperimentConfig:
    """The experiment config with the recipe's schedule (what config.json records)."""
    training = cfg.training.model_copy(
        update={
            "seed": seed,
            "learning_rate": recipe.learning_rate,
            "max_epochs": recipe.max_epochs,
            "iterations_per_epoch": recipe.iterations_per_epoch,
            "warmup_epochs": recipe.warmup_epochs,
            "min_learning_rate": recipe.min_learning_rate,
            "early_stopping_patience": recipe.early_stopping_patience,
            "scheduler": "cosine",
        }
    )
    return cfg.model_copy(update={"training": training, "name": name})


def lr_factor(recipe: Recipe, epoch: int) -> float:
    if recipe.warmup_epochs and epoch < recipe.warmup_epochs:
        return (epoch + 1) / (recipe.warmup_epochs + 1)
    floor = recipe.min_learning_rate / recipe.learning_rate
    span = max(recipe.max_epochs - recipe.warmup_epochs, 1)
    progress = min((epoch - recipe.warmup_epochs) / span, 1.0)
    return floor + (1 - floor) * 0.5 * (1 + math.cos(math.pi * progress))


def learn(
    *,
    cfg: ExperimentConfig,
    recipe: Recipe,
    init_state: dict[str, torch.Tensor] | None,
    sources: list[Source],
    val_sources: list[tuple[str, SplitTensors]],
    seed: int,
    device: torch.device,
    out_dir: Path,
    name: str,
    manifest_fields: dict[str, Any],
    lineage: dict[str, Any],
    repo_root: Path,
    log: bool = True,
) -> LearnResult:
    """Train one candidate and write ``best`` (and ``last``) checkpoints into a new run dir."""
    if not sources or not val_sources:
        raise ValueError("a learning step needs training and validation sources")
    run_cfg = recipe_config(cfg, recipe, seed, name)
    t = run_cfg.training
    seed_everything(seed, t.deterministic)
    model = build_model(run_cfg.model).to(device)
    if init_state is not None:
        model.load_state_dict(init_state)
    optimizer = build_optimizer(model, run_cfg)
    loss_fn = DiceCELoss(run_cfg.model.out_channels, t.dice_weight, t.ce_weight)
    use_amp = t.amp and device.type == "cuda"
    scaler = torch.amp.GradScaler(device.type, enabled=use_amp)
    cpu_gen = torch.Generator().manual_seed(seed)
    dev_gen = torch.Generator(device=device).manual_seed(seed + 1)
    n_train = sum(len(s.data) for s in sources)
    iters = recipe.iterations_per_epoch or math.ceil(n_train / t.batch_size)

    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    run_dir = out_dir / f"{name}-{stamp}"
    run_dir.mkdir(parents=True, exist_ok=False)
    (run_dir / "config.json").write_text(run_cfg.model_dump_json(indent=1), encoding="utf-8")

    history: list[dict[str, float]] = []
    best: tuple[float, int, dict[str, torch.Tensor] | None, dict[str, float]] = (
        -math.inf,
        -1,
        None,
        {},
    )
    stale = 0
    start = time.perf_counter()
    model.train()
    for epoch in range(recipe.max_epochs):
        for group in optimizer.param_groups:
            group["lr"] = recipe.learning_rate * lr_factor(recipe, epoch)
        epoch_start = time.perf_counter()
        total_loss = 0.0
        for _ in range(iters):
            x, y = sample_mixture(
                sources, t.batch_size, run_cfg.data.patch_size, run_cfg.data.label_strategy, cpu_gen
            )
            x, y = x.to(device, non_blocking=True), y.to(device, non_blocking=True)
            x, y = augment_batch(x, y, run_cfg.augmentation, dev_gen)
            with torch.autocast(device_type=device.type, dtype=torch.float16, enabled=use_amp):
                logits = model(x)
            loss, _, _ = loss_fn(logits, y)
            optimizer.zero_grad(set_to_none=True)
            scaler.scale(loss).backward()
            if t.grad_clip_norm is not None:
                scaler.unscale_(optimizer)
                torch.nn.utils.clip_grad_norm_(model.parameters(), t.grad_clip_norm)
            scaler.step(optimizer)
            scaler.update()
            total_loss += float(loss.detach())
        if not math.isfinite(total_loss):
            raise FloatingPointError(f"non-finite training loss at epoch {epoch}")
        row: dict[str, float] = {
            "epoch": float(epoch + 1),
            "train_loss": total_loss / iters,
            "learning_rate": float(optimizer.param_groups[0]["lr"]),
        }
        scores = []
        for label, data in val_sources:
            metrics, _ = validate(model, data, loss_fn, run_cfg, device)
            row[f"val_dice_fg[{label}]"] = metrics["val_dice_fg"]
            scores.append(metrics["val_dice_fg"])
        row["selection_score"] = float(sum(scores) / len(scores))
        row["epoch_seconds"] = time.perf_counter() - epoch_start
        history.append(row)
        if log:
            print(
                f"epoch {epoch + 1:3d}/{recipe.max_epochs} loss {row['train_loss']:.4f} "
                f"selection {row['selection_score']:.4f} {row['epoch_seconds']:.1f}s",
                flush=True,
            )
        if row["selection_score"] > best[0]:
            state = copy.deepcopy({k: v.detach().cpu() for k, v in model.state_dict().items()})
            best = (row["selection_score"], epoch + 1, state, row)
            stale = 0
        else:
            stale += 1
            if recipe.early_stopping_patience and stale >= recipe.early_stopping_patience:
                break
    train_seconds = time.perf_counter() - start
    score, best_epoch, best_state, best_row = best
    if best_state is None:
        raise RuntimeError("no epoch completed; nothing to checkpoint")

    git = git_info(repo_root)
    common = {
        "model": run_cfg.model,
        "config_hash": config_hash(run_cfg),
        "git_commit": git.commit if git else None,
        "git_dirty": git.dirty if git else None,
        "engine_version": __version__,
        "created_utc": datetime.now(UTC).replace(microsecond=0).isoformat(),
        **manifest_fields,
    }
    full_lineage = {
        **lineage,
        "recipe": recipe.model_dump(mode="json"),
        "seed": seed,
        "n_train_samples": n_train,
        "sources": [{"name": s.name, "n": len(s.data), "weight": s.weight} for s in sources],
        "validation_sources": [{"name": n, "n": len(d)} for n, d in val_sources],
        "selection": "mean foreground Dice over validation sources (equal weight)",
        "train_seconds": round(train_seconds, 1),
        "epochs_run": len(history),
    }
    save_checkpoint(
        model,
        run_dir,
        "last",
        {**common, "epoch": len(history), "metrics": dict(history[-1]), "lineage": full_lineage},
    )
    model.load_state_dict(best_state)
    manifest = save_checkpoint(
        model,
        run_dir,
        "best",
        {**common, "epoch": best_epoch, "metrics": dict(best_row), "lineage": full_lineage},
    )
    (run_dir / "history.json").write_text(json.dumps(history, indent=1), encoding="utf-8")
    return LearnResult(
        run_dir=run_dir,
        manifest_path=run_dir / "best.json",
        manifest=manifest,
        best_epoch=best_epoch,
        best_score=score,
        epochs_run=len(history),
        train_seconds=train_seconds,
        history=history,
    )
