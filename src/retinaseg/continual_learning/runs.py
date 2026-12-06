"""Platform learning runs and gate runs (``retinaseg learn run`` / ``retinaseg learn gates``).

A learning run starts from the champion's verified checkpoint and the export bundle of a
learning-queue snapshot, and ends with a **candidate** checkpoint. It never registers,
approves or activates anything: the platform registers the candidate, gates evaluate it, and
people decide.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from retinaseg.config.schemas import ExperimentConfig
from retinaseg.continual_learning.data import (
    CorrectionSet,
    Source,
    correction_tensors,
    ingest_bundle,
    load_correction_set,
    split_by_subject,
)
from retinaseg.continual_learning.gates import run_gates
from retinaseg.continual_learning.learner import learn
from retinaseg.continual_learning.protocol import (
    METHOD_LABEL,
    GatePolicy,
    LearningConfig,
    Method,
)
from retinaseg.continual_learning.replay import select_replay
from retinaseg.continual_learning.validation import LeakageIndex, validate_correction_set
from retinaseg.data.preprocessing import PreprocessingConfig
from retinaseg.models.checkpoint import CheckpointManifest, load_checkpoint
from retinaseg.provenance.hashing import sha256_file
from retinaseg.training.data import (
    SplitTensors,
    build_split_tensors,
    load_index,
    load_split_ids,
)
from retinaseg.training.loop import resolve_device


class LearningRunError(RuntimeError):
    """The learning run cannot proceed (invalid data, missing champion, ...)."""


def champion_config(manifest_path: Path) -> ExperimentConfig:
    path = manifest_path.parent / "config.json"
    if not path.is_file():
        raise LearningRunError(f"champion run has no config.json: {path}")
    return ExperimentConfig.model_validate_json(path.read_text(encoding="utf-8"))


def load_splits(
    repo_root: Path,
    cfg: ExperimentConfig,
    dataset_version: str,
    split_id: str | None,
    only: tuple[str, ...] | None = None,
) -> tuple[dict[str, SplitTensors], Any]:
    """Tensors of the split's parts; ``only`` restricts which parts are read at all (e.g. a
    validation-only audit never opens the locked test images)."""
    if split_id is None:
        raise LearningRunError("the champion has no split id; cannot locate its data")
    data_root = repo_root / cfg.data.data_root
    index = load_index(data_root, dataset_version)
    ids = load_split_ids(data_root, dataset_version, split_id)
    prep = PreprocessingConfig(normalization=cfg.data.normalization)
    wanted = {k: v for k, v in ids.items() if only is None or k in only}
    return {k: build_split_tensors(index, data_root, v, prep) for k, v in wanted.items()}, index


def foreground_of(cfg: ExperimentConfig) -> list[int]:
    return list(cfg.evaluation.foreground_classes or range(1, cfg.model.out_channels - 1))


def run_learning(
    *,
    repo_root: Path,
    bundle: Path,
    champion_path: Path,
    method: Method,
    config: LearningConfig,
    seed: int,
    out_dir: Path,
    device_choice: str = "auto",
) -> dict[str, Any]:
    """Ingest, validate, train one candidate. Returns the run summary (also written to disk)."""
    device = resolve_device(device_choice)
    _, champion = load_checkpoint(champion_path)
    cfg = champion_config(champion_path)
    n_bands = champion.model.out_channels
    data_root = repo_root / cfg.data.data_root
    cs = ingest_bundle(bundle, data_root, n_bands)
    splits, _ = load_splits(repo_root, cfg, champion.dataset_version, champion.split_id)
    prep = PreprocessingConfig(normalization=cfg.data.normalization)
    leakage = LeakageIndex([splits["val"], splits["test"]], config.leakage_similarity)
    report = validate_correction_set(cs, prep, leakage, config.max_layer_order_violation)
    summary: dict[str, Any] = {
        "correction_set": cs.version,
        "correction_set_dir": str(cs.directory),
        "validation": report.as_dict(),
        "method": method,
        "champion": {"manifest": str(champion_path), "weights_sha256": champion.weights_sha256},
    }
    if not report.ok:
        summary["status"] = "invalid_training_data"
        return summary
    usable = [e for e in cs.entries if e["entry_id"] not in _fully_excluded(cs, report)]
    train_ids, holdout_ids = split_by_subject(usable, config.holdout_fraction, seed)
    if not train_ids:
        summary["status"] = "no_training_subjects"
        return summary
    excluded = report.excluded_indices()
    new = correction_tensors(cs, train_ids, prep, excluded)
    if not new:
        summary["status"] = "no_training_bscans"
        return summary
    state = {k: v.cpu() for k, v in load_checkpoint(champion_path)[0].state_dict().items()}
    recipe = config.full if method == "full" else config.finetune
    sources: list[Source]
    replay_info: dict[str, Any] | None = None
    if method == "full":
        state_init = None
        parts = [splits["train"], *new]
        sources = [Source(f"part{i}", p, float(len(p))) for i, p in enumerate(parts)]
    else:
        state_init = state
        n_new = sum(len(p) for p in new)
        if method == "replay":
            buffer = select_replay(splits["train"], config.replay.buffer_size, seed)
            replay_info = {
                "buffer_size": len(buffer.image_ids),
                "buffer_hash": buffer.buffer_hash,
                "allocation": buffer.allocation,
                "ratio": config.replay.ratio,
            }
            share = 1 - config.replay.ratio
            sources = [Source("new", p, share * len(p) / n_new, "new") for p in new]
            sources.append(Source("replay", buffer.data, config.replay.ratio, "replay"))
        else:
            sources = [Source("new", p, len(p) / n_new) for p in new]
    lineage = {
        "method": method,
        "method_label": METHOD_LABEL[method],
        "parent": {
            "weights_sha256": champion.weights_sha256,
            "manifest": str(champion_path),
            "dataset_version": champion.dataset_version,
            "split_id": champion.split_id,
        },
        "initialised_from": "scratch" if method == "full" else "parent weights",
        "correction_set": cs.version,
        "correction_set_dir": str(
            cs.directory.relative_to(repo_root)
            if cs.directory.is_relative_to(repo_root)
            else cs.directory
        ),
        "queue_entries_train": sorted(train_ids),
        "queue_entries_holdout": sorted(holdout_ids),
        "excluded_bscans": report.as_dict()["excluded"],
        "replay": replay_info,
        "simulated": bool(cs.manifest.get("simulated")),
    }
    result = learn(
        cfg=cfg,
        recipe=recipe,
        init_state=state_init,
        sources=sources,
        val_sources=[("original validation", splits["val"])],
        seed=seed,
        device=device,
        out_dir=out_dir,
        name=f"candidate-{method}",
        manifest_fields={
            "dataset_version": champion.dataset_version,
            "split_id": champion.split_id,
            "ontology_version": champion.ontology_version,
            "label_mapping": champion.label_mapping,
            "research_only": True,
        },
        lineage=lineage,
        repo_root=repo_root,
    )
    summary |= {
        "status": "candidate_written",
        "candidate_manifest": str(result.manifest_path),
        "weights_sha256": result.manifest.weights_sha256,
        "best_epoch": result.best_epoch,
        "selection_score": result.best_score,
        "train_seconds": round(result.train_seconds, 1),
        "lineage": lineage,
    }
    (result.run_dir / "learning_run.json").write_text(
        json.dumps(summary, indent=1, default=str), encoding="utf-8"
    )
    return summary


def _fully_excluded(cs: CorrectionSet, report: Any) -> set[str]:
    """Entries all of whose B-scans were removed by validation."""
    out = set()
    for e in cs.entries:
        if len(report.excluded.get(e["entry_id"], {})) >= e["shape"][0]:
            out.add(e["entry_id"])
    return out


def run_gate_job(
    *,
    repo_root: Path,
    champion_path: Path,
    candidate_path: Path,
    policy: GatePolicy,
    policy_path: Path,
    gate_runs: int,
    device_choice: str = "auto",
) -> tuple[Path, dict[str, Any]]:
    device = resolve_device(device_choice)
    candidate = CheckpointManifest.model_validate_json(candidate_path.read_text(encoding="utf-8"))
    cfg = champion_config(champion_path)
    _, champion = load_checkpoint(champion_path)
    splits, _ = load_splits(repo_root, cfg, champion.dataset_version, champion.split_id)
    holdout: list[SplitTensors] = []
    lineage = candidate.lineage or {}
    if (lineage.get("parent") or {}).get("weights_sha256") not in (None, champion.weights_sha256):
        raise LearningRunError("the candidate was not trained from this champion")
    if (candidate.dataset_version, candidate.split_id) != (
        champion.dataset_version,
        champion.split_id,
    ):
        raise LearningRunError("candidate and champion refer to different dataset versions/splits")
    if lineage.get("correction_set_dir") and lineage.get("queue_entries_holdout"):
        cs = load_correction_set(repo_root / lineage["correction_set_dir"])
        if cs.version != lineage.get("correction_set"):
            raise LearningRunError("correction set on disk is not the one in the lineage")
        prep = PreprocessingConfig(normalization=cfg.data.normalization)
        excluded = {
            e: {int(k) for k in ks} for e, ks in (lineage.get("excluded_bscans") or {}).items()
        }
        holdout = correction_tensors(cs, lineage["queue_entries_holdout"], prep, excluded)
    return run_gates(
        champion_path=champion_path,
        candidate_path=candidate_path,
        policy=policy,
        gate_set=[splits["test"]],
        holdout=holdout,
        foreground=foreground_of(cfg),
        device=device,
        out_dir=candidate_path.parent,
        gate_runs=gate_runs,
        context={
            "gate_set": {
                "dataset_version": champion.dataset_version,
                "split_id": champion.split_id,
                "split": "test",
            },
            "policy_file": str(policy_path),
            "policy_file_sha256": sha256_file(policy_path),
            "holdout_entries": lineage.get("queue_entries_holdout", []),
        },
    )
