"""Pre-registered continual-learning study (ADR-0020 §6): ``retinaseg learn study``.

Simulation: existing OCT5k manual gradings of a held-back diagnosis group (DME) arrive in
rounds and stand in for expert corrections. Three methods learn from them:
full retraining, incremental fine-tuning, and fine-tuning with experience replay.

Phases:
1. **train** - base model, then every method x round x seed. Resumable: finished runs are
   recorded in ``study_state.json`` and skipped on restart.
2. **evaluate** - every model on the locked test split, **once**. The state file records the
   use; a second evaluation is refused unless explicitly allowed, and is then reported as a
   protocol deviation. Smoke runs evaluate on the validation split and never touch the test
   split.
3. **report** - tables, figures and paired comparisons, written to ``reports/continual_learning``.

All numbers in the report come from these runs; nothing is estimated or filled in.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import torch

from retinaseg.config import load_experiment_config
from retinaseg.config.schemas import ExperimentConfig
from retinaseg.continual_learning.data import (
    Source,
    arrival_rounds,
    by_groups,
    by_volumes,
    concat,
    subset,
    volume_of,
)
from retinaseg.continual_learning.evaluation import EvalResult, ImageScores, evaluate, paired
from retinaseg.continual_learning.gates import decide
from retinaseg.continual_learning.learner import learn
from retinaseg.continual_learning.protocol import (
    METHOD_LABEL,
    GatePolicy,
    Method,
    Recipe,
    StudyProtocol,
    load_protocol,
)
from retinaseg.continual_learning.replay import select_replay
from retinaseg.continual_learning.runs import foreground_of, load_splits
from retinaseg.models.checkpoint import load_checkpoint
from retinaseg.provenance import capture_environment, git_info
from retinaseg.provenance.hashing import sha256_file
from retinaseg.training.data import SplitTensors
from retinaseg.training.loop import inter_grader_reference, resolve_device

STATE = "study_state.json"


class StudyError(RuntimeError):
    """The study cannot continue as pre-registered."""


@dataclass
class StudyData:
    old_train: SplitTensors
    old_val: SplitTensors
    new_val: SplitTensors
    rounds: list[SplitTensors]
    round_volumes: list[list[str]]
    eval_set: SplitTensors
    eval_split: str
    val_all: SplitTensors


def _limit(data: SplitTensors, n: int | None, per_volume: int = 4) -> SplitTensors:
    """Smoke mode: the first ``per_volume`` B-scans of each of the first ``n`` volumes."""
    if n is None:
        return data
    taken: dict[str, int] = {}
    idx = []
    for i, image_id in enumerate(data.image_ids):
        v = volume_of(image_id)
        if v not in taken and len(taken) >= n:
            continue
        if taken.get(v, 0) < per_volume:
            taken[v] = taken.get(v, 0) + 1
            idx.append(i)
    return subset(data, idx)


def prepare_data(
    protocol: StudyProtocol, splits: dict[str, SplitTensors], smoke: bool
) -> StudyData:
    old, new = protocol.old_groups, protocol.new_groups
    lim = 3 if smoke else None
    new_train = _limit(by_groups(splits["train"], new), (protocol.rounds * 1) if smoke else None)
    round_volumes = arrival_rounds(new_train, protocol.rounds, protocol.round_seed)
    rounds = [by_volumes(new_train, set(v)) for v in round_volumes]
    eval_split = "val" if smoke else "test"
    return StudyData(
        old_train=_limit(by_groups(splits["train"], old), lim),
        old_val=_limit(by_groups(splits["val"], old), lim),
        new_val=_limit(by_groups(splits["val"], new), lim),
        rounds=rounds,
        round_volumes=round_volumes,
        eval_set=_limit(splits[eval_split], lim and lim * 2),
        eval_split=eval_split,
        val_all=_limit(splits["val"], lim and lim * 2),
    )


class State:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.data: dict[str, Any] = (
            json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {"runs": {}}
        )

    def save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=1, default=str), encoding="utf-8")
        tmp.replace(self.path)

    def run(self, key: str) -> dict[str, Any] | None:
        """A recorded run, only if its weights still verify against the recorded hash."""
        r = self.data["runs"].get(key)
        if not r:
            return None
        manifest = Path(r["manifest"])
        if not manifest.is_file():
            raise StudyError(
                f"{key}: recorded run is missing ({manifest}); restore it or start a new study"
            )
        meta = json.loads(manifest.read_text(encoding="utf-8"))
        weights = manifest.parent / meta["weights_file"]
        if (
            meta["weights_sha256"] != r["weights_sha256"]
            or sha256_file(weights) != r["weights_sha256"]
        ):
            raise StudyError(f"{key}: weights changed since they were recorded")
        return dict(r)

    @property
    def test_accessed(self) -> bool:
        return bool(self.data.get("test_access_started_at"))

    def put(self, key: str, value: dict[str, Any]) -> None:
        self.data["runs"][key] = value
        self.save()


def _state_dict(manifest: str) -> dict[str, torch.Tensor]:
    model, _ = load_checkpoint(Path(manifest))
    return {k: v.cpu() for k, v in model.state_dict().items()}


def _smoke_recipe(r: Recipe) -> Recipe:
    return r.model_copy(
        update={
            "max_epochs": 2,
            "iterations_per_epoch": 2,
            "warmup_epochs": 0,
            "early_stopping_patience": None,
        }
    )


def train_phase(
    protocol: StudyProtocol,
    cfg: ExperimentConfig,
    data: StudyData,
    state: State,
    run_root: Path,
    repo_root: Path,
    device: torch.device,
    manifest_fields: dict[str, Any],
    smoke: bool,
) -> None:
    if state.test_accessed and not smoke:
        raise StudyError(
            "the test split has been used: training is closed for this study (pre-registration)"
        )
    base_recipe = _smoke_recipe(protocol.base) if smoke else protocol.base
    ft_recipe = _smoke_recipe(protocol.finetune) if smoke else protocol.finetune
    val_old = [("old", data.old_val)]
    val_both = [("old", data.old_val), ("new", data.new_val)]
    common_lineage = {
        "study": protocol.name,
        "protocol_hash": protocol.protocol_hash,
        "simulated": True,
        "simulation_note": "existing OCT5k manual gradings stand in for expert corrections",
    }

    def record(key: str, res: Any, method: str, rnd: int, seed: int, extra: dict[str, Any]) -> None:
        state.put(
            key,
            {
                "method": method,
                "round": rnd,
                "seed": seed,
                "manifest": str(res.manifest_path),
                "weights_sha256": res.manifest.weights_sha256,
                "best_epoch": res.best_epoch,
                "epochs_run": res.epochs_run,
                "selection_score": res.best_score,
                "train_seconds": res.train_seconds,
                "best_row": res.history[res.best_epoch - 1],
                **extra,
            },
        )

    for seed in protocol.seeds:
        seed_dir = run_root / f"s{seed}"
        key = f"{seed}/base/0"
        if state.run(key) is None:
            print(f"[study] seed {seed}: base model", flush=True)
            res = learn(
                cfg=cfg,
                recipe=base_recipe,
                init_state=None,
                sources=[Source("old", data.old_train, 1.0)],
                val_sources=val_old,
                seed=seed,
                device=device,
                out_dir=seed_dir,
                name="base",
                manifest_fields=manifest_fields,
                lineage={
                    **common_lineage,
                    "method": "base",
                    "round": 0,
                    "initialised_from": "scratch",
                    "training_groups": list(protocol.old_groups),
                },
                repo_root=repo_root,
            )
            record(key, res, "base", 0, seed, {"new_bscans": 0})
        base = state.run(key)
        if base is None:
            raise StudyError("base model missing after training")
        prev = dict.fromkeys(protocol.methods, base["manifest"])
        for rnd in range(1, protocol.rounds + 1):
            seen_new = data.rounds[:rnd]
            n_new = sum(len(r) for r in seen_new)
            for method in protocol.methods:
                key = f"{seed}/{method}/{rnd}"
                done = state.run(key)
                if done is not None:
                    prev[method] = done["manifest"]
                    continue
                print(f"[study] seed {seed}: {method} round {rnd}", flush=True)
                lineage: dict[str, Any] = {
                    **common_lineage,
                    "method": method,
                    "method_label": METHOD_LABEL[method],
                    "round": rnd,
                    "parent_manifest": None if method == "full" else prev[method],
                    "new_volumes_this_round": data.round_volumes[rnd - 1],
                    "new_volumes_seen": [v for r in data.round_volumes[:rnd] for v in r],
                }
                replay_extra: dict[str, Any] = {}
                if method == "full":
                    parts = [data.old_train, *seen_new]
                    sources = [Source(f"part{i}", p, float(len(p))) for i, p in enumerate(parts)]
                    init, recipe = None, base_recipe
                elif method == "finetune":
                    sources = [Source("new", data.rounds[rnd - 1], 1.0)]
                    init, recipe = _state_dict(prev[method]), ft_recipe
                else:
                    pool = concat([data.old_train, *data.rounds[: rnd - 1]])
                    buffer = select_replay(pool, protocol.replay.buffer_size, seed * 100 + rnd)
                    replay_extra = {
                        "buffer_hash": buffer.buffer_hash,
                        "buffer_allocation": buffer.allocation,
                        "buffer_size": len(buffer.image_ids),
                    }
                    lineage["replay"] = {**replay_extra, "ratio": protocol.replay.ratio}
                    sources = [
                        Source("new", data.rounds[rnd - 1], 1 - protocol.replay.ratio, "new"),
                        Source("replay", buffer.data, protocol.replay.ratio, "replay"),
                    ]
                    init, recipe = _state_dict(prev[method]), ft_recipe
                res = learn(
                    cfg=cfg,
                    recipe=recipe,
                    init_state=init,
                    sources=sources,
                    val_sources=val_both,
                    seed=seed,
                    device=device,
                    out_dir=seed_dir,
                    name=f"{method}-r{rnd}",
                    manifest_fields=manifest_fields,
                    lineage=lineage,
                    repo_root=repo_root,
                )
                record(key, res, method, rnd, seed, {"new_bscans": n_new, **replay_extra})
                prev[method] = str(res.manifest_path)


def _rows_to_json(rows: list[ImageScores]) -> list[dict[str, Any]]:
    return [
        {
            "image_id": r.image_id,
            "volume_id": r.volume_id,
            "diagnosis": r.diagnosis,
            "dice": r.dice,
            "dice_fg": r.dice_fg,
            "ece": r.ece,
        }
        for r in rows
    ]


def evaluate_phase(
    protocol: StudyProtocol,
    cfg: ExperimentConfig,
    data: StudyData,
    state: State,
    run_root: Path,
    device: torch.device,
    allow_reuse: bool,
    smoke: bool,
) -> Path:
    out = run_root / f"evaluation-{data.eval_split}.json"
    if data.eval_split == "test" and state.test_accessed:
        if not allow_reuse:
            if out.is_file():
                return out
            raise StudyError(
                "the test split was already used for this study; re-evaluation needs "
                "--allow-test-reuse and is reported as a protocol deviation"
            )
        state.data.setdefault("deviations", []).append(
            f"{datetime.now(UTC).isoformat()}: test split evaluated again (--allow-test-reuse)"
        )
    expected = len(protocol.seeds) * (1 + protocol.rounds * len(protocol.methods))
    runs = state.data["runs"]
    if len(runs) < expected:
        raise StudyError(f"{len(runs)}/{expected} runs trained; evaluation waits for all of them")
    for key in runs:  # every model must still verify before the test split is opened
        state.run(key)
    if data.eval_split == "test":
        # Recorded BEFORE the first model sees the test split: an interrupted evaluation still
        # counts as a use (no silent second look).
        state.data.setdefault("test_access_started_at", datetime.now(UTC).isoformat())
        state.save()
    fg = foreground_of(cfg)
    results: dict[str, Any] = {"split": data.eval_split, "smoke": smoke, "models": {}}
    for key, run in sorted(runs.items()):
        model, man = load_checkpoint(Path(run["manifest"]), map_location=device)
        model = model.to(device)
        ev = evaluate(
            model,
            data.eval_set,
            man.model.out_channels,
            fg,
            device,
            man.model.downsample_factor,
            protocol.calibration_bins,
        )
        val = evaluate(
            model,
            data.val_all,
            man.model.out_channels,
            fg,
            device,
            man.model.downsample_factor,
            protocol.calibration_bins,
        )
        results["models"][key] = {
            "weights_sha256": run["weights_sha256"],
            "rows": _rows_to_json(ev.rows),
            "ece": ev.ece,
            "seconds": ev.seconds,
            "val_dice_fg": val.summary(fg)["dice_fg"],
            "val_rows": _rows_to_json(val.rows),
        }
        print(f"[study] evaluated {key}", flush=True)  # no scores in logs before the report
    out.write_text(json.dumps(results), encoding="utf-8")
    if data.eval_split == "test":
        state.data.setdefault("test_evaluated_at", datetime.now(UTC).isoformat())
        state.data.setdefault("test_evaluations", []).append(datetime.now(UTC).isoformat())
        state.save()
    return out


# --- analysis -----------------------------------------------------------------------------------


def _scores(rows: list[dict[str, Any]]) -> list[ImageScores]:
    return [
        ImageScores(
            r["image_id"], r["volume_id"], r["diagnosis"], r["dice"], r["dice_fg"], r["ece"]
        )
        for r in rows
    ]


def _mean(rows: list[ImageScores], groups: tuple[str, ...] | None, key: str = "dice_fg") -> float:
    vals = [
        (r.dice_fg if key == "dice_fg" else float(r.dice[int(key.split("_")[1])]))
        for r in rows
        if groups is None or r.diagnosis in groups
    ]
    vals = [v for v in vals if np.isfinite(v)]
    return float(np.mean(vals)) if vals else float("nan")


def analyse(
    protocol: StudyProtocol, state: State, evaluation: dict[str, Any], fg: list[int]
) -> dict[str, Any]:
    old, new = protocol.old_groups, protocol.new_groups
    models = evaluation["models"]
    runs = state.data["runs"]
    table: list[dict[str, Any]] = []
    for key, run in runs.items():
        seed, method, rnd = key.split("/")
        rows = _scores(models[key]["rows"])
        base_rows = _scores(models[f"{seed}/base/0"]["rows"])
        entry = {
            "seed": int(seed),
            "method": method,
            "round": int(rnd),
            "new_bscans": run["new_bscans"],
            "new_dice": _mean(rows, new),
            "old_dice": _mean(rows, old),
            "all_dice": _mean(rows, None),
            "ece": models[key]["ece"],
            "val_dice": models[key]["val_dice_fg"],
            "forgetting": _mean(base_rows, old) - _mean(rows, old),
            "train_minutes": run["train_seconds"] / 60,
            "epochs_run": run["epochs_run"],
            **{f"new_dice_{c}": _mean(rows, new, f"dice_{c}") for c in fg},
            **{f"old_dice_{c}": _mean(rows, old, f"dice_{c}") for c in fg},
            **{f"dice_{g}": _mean(rows, (g,)) for g in (*old, *new)},
        }
        table.append(entry)
    # backward transfer: change on old data relative to the same method's previous round
    by = {(e["seed"], e["method"], e["round"]): e for e in table}
    for e in table:
        if e["round"] == 0:
            e["bwt_old"] = float("nan")
            continue
        prev = by.get((e["seed"], e["method"], e["round"] - 1)) or by[(e["seed"], "base", 0)]
        e["bwt_old"] = e["old_dice"] - prev["old_dice"]
    # cumulative training minutes per method (base counted for every method)
    for e in table:
        if e["round"] == 0:
            e["cum_minutes"] = e["train_minutes"]
            continue
        steps = [by[(e["seed"], e["method"], r)]["train_minutes"] for r in range(1, e["round"] + 1)]
        e["cum_minutes"] = by[(e["seed"], "base", 0)]["train_minutes"] + sum(steps)
    # paired method comparisons at the last round (per-image scores averaged over seeds)
    last = protocol.rounds
    pooled: dict[str, list[ImageScores]] = {}
    for method in ("base", *protocol.methods):
        rnd = 0 if method == "base" else last
        per_seed = [_scores(models[f"{s}/{method}/{rnd}"]["rows"]) for s in protocol.seeds]
        pooled[method] = _average_rows(per_seed)
    comparisons = []
    pairs = [("finetune", "replay"), ("full", "replay"), ("full", "finetune")]
    pairs += [("base", m) for m in protocol.methods]
    for a, b in pairs:
        if a not in pooled or b not in pooled:
            continue
        for label, groups in (("new", new), ("old", old), ("all", None)):
            ra = [r for r in pooled[a] if groups is None or r.diagnosis in groups]
            rb = [r for r in pooled[b] if groups is None or r.diagnosis in groups]
            s = paired(ra, rb, "dice_fg", protocol.bootstrap_samples, 0.95, 0)
            comparisons.append({"a": a, "b": b, "subset": label, **s})
    return {"table": table, "comparisons": comparisons, "pooled_last": pooled}


def _average_rows(per_seed: list[list[ImageScores]]) -> list[ImageScores]:
    by_id: dict[str, list[ImageScores]] = {}
    for rows in per_seed:
        for r in rows:
            by_id.setdefault(r.image_id, []).append(r)
    out = []
    for image_id, rs in sorted(by_id.items()):
        dice = np.nanmean(np.asarray([r.dice for r in rs], dtype=np.float64), axis=0).tolist()
        out.append(
            ImageScores(
                image_id,
                rs[0].volume_id,
                rs[0].diagnosis,
                dice,
                float(np.nanmean([r.dice_fg for r in rs])),
                float(np.nanmean([r.ece for r in rs])),
            )
        )
    return out


def gate_illustration(
    protocol: StudyProtocol, evaluation: dict[str, Any], policy: GatePolicy, fg: list[int]
) -> list[dict[str, Any]]:
    """Would the provisional gates have accepted each last-round model over the base model?

    Gate set = old-domain images, holdout = new-domain images, both from the single
    evaluation already done (no further access to the test split). Functional checks were
    not run in the study and are not part of this illustration.
    """
    out = []
    old, new = set(protocol.old_groups), set(protocol.new_groups)
    for seed in protocol.seeds:
        base = evaluation["models"][f"{seed}/base/0"]
        for method in protocol.methods:
            cand = evaluation["models"][f"{seed}/{method}/{protocol.rounds}"]
            parts = []
            for who in (base, cand):
                rows = _scores(who["rows"])
                g = EvalResult(rows=[r for r in rows if r.diagnosis in old], seconds=1.0)
                h = EvalResult(rows=[r for r in rows if r.diagnosis in new], seconds=1.0)
                parts.append((g, h))
            gates = decide(policy, fg, parts[0][0], parts[1][0], parts[0][1], parts[1][1], [])
            gates = [g for g in gates if g.key not in ("calibration", "regression_tests")]
            out.append(
                {
                    "seed": seed,
                    "method": method,
                    "passed": all(g.passed for g in gates),
                    "failed": [g.title for g in gates if not g.passed],
                }
            )
    return out


# --- entry point --------------------------------------------------------------------------------


def run_study(
    *,
    repo_root: Path,
    protocol_path: Path,
    policy: GatePolicy,
    device_choice: str = "auto",
    smoke: bool = False,
    phases: tuple[str, ...] = ("train", "evaluate", "report"),
    allow_test_reuse: bool = False,
) -> Path | None:
    protocol = load_protocol(protocol_path)
    if smoke:
        protocol = protocol.model_copy(update={"seeds": protocol.seeds[:1]})
    cfg = load_experiment_config(repo_root / protocol.base_config)
    if (cfg.data.dataset_version, cfg.data.split_id) != (
        protocol.dataset_version,
        protocol.split_id,
    ):
        raise StudyError("base config data does not match the protocol")
    device = resolve_device(device_choice)
    run_root = (
        repo_root / "checkpoints" / "continual" / (protocol.name + ("-smoke" if smoke else ""))
    )
    run_root.mkdir(parents=True, exist_ok=True)
    state = State(run_root / STATE)
    if state.data.get("protocol_hash") not in (None, protocol.protocol_hash):
        raise StudyError(
            "the protocol changed after the study started; start a new study (new name) "
            "instead of mixing protocols"
        )
    from retinaseg.config.loader import config_hash

    base_hash = config_hash(cfg)
    if state.data.get("base_config_hash") not in (None, base_hash):
        raise StudyError(
            "the base experiment config changed after the study started; start a new study"
        )
    state.data.setdefault("base_config_hash", base_hash)
    state.data.setdefault("protocol_hash", protocol.protocol_hash)
    state.data.setdefault("started_at", datetime.now(UTC).isoformat())
    state.save()
    splits, index = load_splits(repo_root, cfg, protocol.dataset_version, protocol.split_id)
    data = prepare_data(protocol, splits, smoke)
    manifest_fields = {
        "dataset_version": protocol.dataset_version,
        "split_id": protocol.split_id,
        "ontology_version": index.ontology_version,
        "label_mapping": index.label_mapping,
        "research_only": index.research_only,
    }
    if "train" in phases:
        train_phase(protocol, cfg, data, state, run_root, repo_root, device, manifest_fields, smoke)
    if "evaluate" in phases:
        evaluate_phase(protocol, cfg, data, state, run_root, device, allow_test_reuse, smoke)
    if "report" not in phases:
        return None
    eval_path = run_root / f"evaluation-{data.eval_split}.json"
    if not eval_path.is_file():
        raise StudyError("no evaluation yet; run the evaluate phase first")
    evaluation = json.loads(eval_path.read_text(encoding="utf-8"))
    for key, run in state.data["runs"].items():
        got = evaluation["models"].get(key, {}).get("weights_sha256")
        if got != run["weights_sha256"]:
            raise StudyError(f"{key}: evaluation file does not match the trained weights")
    fg = foreground_of(cfg)
    analysis = analyse(protocol, state, evaluation, fg)
    gates = gate_illustration(protocol, evaluation, policy, fg)
    reference = {
        "old": inter_grader_reference(
            by_groups(data.eval_set, protocol.old_groups), cfg.model.out_channels, fg
        ),
        "new": inter_grader_reference(
            by_groups(data.eval_set, protocol.new_groups), cfg.model.out_channels, fg
        ),
    }
    from retinaseg.continual_learning.report import write_study_report

    return write_study_report(
        repo_root=repo_root,
        protocol=protocol,
        protocol_path=protocol_path,
        policy=policy,
        state=state.data,
        data=data,
        analysis=analysis,
        gates=gates,
        reference=reference,
        evaluation_path=eval_path,
        smoke=smoke,
        env=capture_environment(),
        git=git_info(repo_root),
        protocol_file_sha256=sha256_file(protocol_path),
        foreground=fg,
    )


def finite(x: float) -> bool:
    return isinstance(x, float) and math.isfinite(x)


__all__ = ["Method", "StudyError", "run_study"]
