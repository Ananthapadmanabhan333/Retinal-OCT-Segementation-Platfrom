"""Continual-learning engine on synthetic data with known answers (ADR-0020)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import torch

from retinaseg.config import load_experiment_config
from retinaseg.continual_learning.data import (
    Source,
    arrival_rounds,
    by_groups,
    correction_tensors,
    ingest_bundle,
    load_correction_set,
    sample_mixture,
    split_by_subject,
)
from retinaseg.continual_learning.evaluation import EvalResult, ImageScores, paired
from retinaseg.continual_learning.gates import decide
from retinaseg.continual_learning.learner import learn
from retinaseg.continual_learning.protocol import GatePolicy, Recipe, load_policy, load_protocol
from retinaseg.continual_learning.replay import allocate, select_replay
from retinaseg.continual_learning.validation import (
    LeakageIndex,
    layer_order_violation,
    validate_correction_set,
)
from retinaseg.data.preprocessing import PreprocessingConfig, normalize_intensity
from retinaseg.models.checkpoint import load_checkpoint
from retinaseg.provenance.hashing import IntegrityError
from retinaseg.training.data import IGNORE_INDEX, SplitTensors

REPO = Path(__file__).resolve().parents[2]
N_BANDS = 6


def layered(h: int = 32, w: int = 24) -> np.ndarray:
    """Band ids in ordered horizontal layers."""
    edges = np.linspace(0, h, N_BANDS + 1).astype(int)
    lab = np.zeros((h, w), np.uint8)
    for b in range(N_BANDS):
        lab[edges[b] : edges[b + 1]] = b
    return lab


def split(
    volumes: dict[str, tuple[str, int]], h: int = 32, w: int = 24, fill: float = 0.5
) -> SplitTensors:
    """``volumes``: volume id -> (diagnosis, number of B-scans)."""
    ids, diag = [], []
    for v, (d, n) in volumes.items():
        for k in range(n):
            ids.append(f"{v}/{k}")
            diag.append(d)
    n = len(ids)
    rng = np.random.default_rng(0)
    images = torch.from_numpy(rng.random((n, h, w)).astype(np.float16)) * 0 + fill
    images = images + torch.arange(n, dtype=torch.float16)[:, None, None] * 1e-3
    labels = torch.from_numpy(np.stack([layered(h, w)] * n))[:, None].contiguous()
    return SplitTensors(
        tuple(ids), tuple(diag), ("g1",), images, labels, torch.ones((n, 1), dtype=torch.bool)
    )


# --- configs ------------------------------------------------------------------------------------


def test_shipped_protocol_and_policy_load_and_policy_is_marked_provisional() -> None:
    protocol = load_protocol(REPO / "configs/continual/oct5k-dme-incremental.yaml")
    assert protocol.old_groups == ("Normal", "AMD") and protocol.new_groups == ("DME",)
    assert protocol.methods == ("full", "finetune", "replay")
    policy = load_policy(REPO / "configs/governance/gate_policy.yaml")
    assert policy.status == "provisional"
    assert "not validated" in policy.status_note.lower()


# --- data ---------------------------------------------------------------------------------------


def test_arrival_rounds_are_volume_disjoint_complete_and_deterministic() -> None:
    data = split({f"D{i}": ("DME", 3) for i in range(7)})
    a = arrival_rounds(data, 3, seed=5)
    assert a == arrival_rounds(data, 3, seed=5)
    flat = [v for r in a for v in r]
    assert sorted(flat) == sorted({f"D{i}" for i in range(7)}) and len(flat) == 7
    assert sorted(len(r) for r in a) == [2, 2, 3]


def test_mixture_puts_the_exact_share_of_every_batch_on_each_source() -> None:
    new = split({"N1": ("DME", 4)}, fill=0.9)
    old = split({"O1": ("AMD", 4)}, fill=0.1)
    gen = torch.Generator().manual_seed(0)
    for _ in range(5):
        x, _ = sample_mixture(
            [Source("new", new, 0.5, "new"), Source("replay", old, 0.5, "replay")],
            8,
            (32, 24),
            "random_grading",
            gen,
        )
        means = x.mean(dim=(1, 2, 3))
        assert int((means > 0.5).sum()) == 4 and int((means < 0.5).sum()) == 4


def test_split_by_subject_never_puts_one_pseudonym_on_both_sides() -> None:
    entries = [{"entry_id": f"e{i}", "subject_pseudonym": f"S{i % 4}"} for i in range(10)]
    train, hold = split_by_subject(entries, 0.25, seed=1)
    subj = {e["entry_id"]: e["subject_pseudonym"] for e in entries}
    assert {subj[e] for e in train}.isdisjoint({subj[e] for e in hold})
    assert len(train) + len(hold) == 10 and hold
    one = [
        {"entry_id": "a", "subject_pseudonym": "S1"},
        {"entry_id": "b", "subject_pseudonym": "S1"},
    ]
    assert split_by_subject(one, 0.5, seed=0) == (["a", "b"], [])


# --- replay -------------------------------------------------------------------------------------


def test_allocation_is_proportional_with_one_per_group_and_exact_total() -> None:
    alloc = allocate({"A": 100, "B": 50, "C": 2}, 20)
    assert sum(alloc.values()) == 20 and alloc["C"] >= 1 and alloc["A"] > alloc["B"] > 0
    assert allocate({"A": 3, "B": 2}, 50) == {"A": 3, "B": 2}  # capped at the pool


def test_replay_buffer_is_stratified_spread_over_volumes_and_reproducible() -> None:
    pool = split({**{f"A{i}": ("AMD", 10) for i in range(3)}, "N0": ("Normal", 10)})
    a = select_replay(pool, 12, seed=3)
    b = select_replay(pool, 12, seed=3)
    assert a.image_ids == b.image_ids and a.buffer_hash == b.buffer_hash
    assert len(set(a.image_ids)) == 12 and a.allocation == {"AMD": 9, "Normal": 3}
    amd_vols = {
        i.split("/")[0]
        for i, d in zip(a.data.image_ids, a.data.diagnosis, strict=True)
        if d == "AMD"
    }
    assert amd_vols == {"A0", "A1", "A2"}  # round-robin across volumes
    assert select_replay(pool, 12, seed=4).image_ids != a.image_ids


# --- correction sets and validation -------------------------------------------------------------


def write_bundle(
    root: Path, entries: list[dict[str, Any]], arrays: dict[str, tuple[np.ndarray, np.ndarray]]
) -> Path:
    root.mkdir(parents=True)
    (root / "bundle.json").write_text(
        json.dumps({"snapshot_id": "snap-1", "entries": entries}), encoding="utf-8"
    )
    for eid, (img, lab) in arrays.items():
        np.savez_compressed(root / f"{eid}.npz", image=img, labels=lab)
    return root


def entry(eid: str, subject: str = "SUBJ-1", **kw: object) -> dict[str, Any]:
    return {
        "entry_id": eid,
        "annotation_id": f"ann-{eid}",
        "subject_pseudonym": subject,
        "status": "queued",
        "annotation_status": "approved",
        "quality": {"blocking": [], "warnings": []},
        **kw,
    }


def volume(z: int = 3, seed: int = 0) -> tuple[np.ndarray, np.ndarray]:
    rng = np.random.default_rng(seed)
    img = rng.integers(0, 255, (z, 32, 24), dtype=np.uint8)
    lab = np.stack([layered() + 1] * z).astype(np.uint8)  # stored encoding: band + 1
    return img, lab


def test_ingest_is_content_addressed_immutable_and_tamper_evident(tmp_path: Path) -> None:
    bundle = write_bundle(tmp_path / "b", [entry("e1")], {"e1": volume()})
    cs = ingest_bundle(bundle, tmp_path / "data", N_BANDS)
    again = ingest_bundle(bundle, tmp_path / "data", N_BANDS)
    assert cs.version == again.version and cs.directory == again.directory
    loaded = load_correction_set(cs.directory)
    assert loaded.version == cs.version
    with np.load(cs.directory / "e1.npz") as z:
        assert z["labels"].max() == N_BANDS - 1  # decoded to band ids
    (cs.directory / "e1.npz").write_bytes(b"tampered")
    with pytest.raises(IntegrityError):
        load_correction_set(cs.directory)


def test_validation_refuses_unapproved_entries_and_removes_bad_bscans(tmp_path: Path) -> None:
    img, lab = volume(z=4)
    lab[1] = 0  # empty B-scan
    lab[2, 2:6, :] = 6  # deepest band above band 0 everywhere: layer order broken
    eval_img = normalize_intensity(img[3], PreprocessingConfig(normalization="percentile"))[0]
    leak = LeakageIndex(
        [
            SplitTensors(
                ("val/v/0",),
                ("AMD",),
                ("g1",),
                torch.from_numpy(eval_img[None].astype(np.float16)),
                torch.zeros((1, 1, 32, 24), dtype=torch.uint8),
                torch.ones((1, 1), dtype=torch.bool),
            )
        ],
        0.95,
    )
    bundle = write_bundle(tmp_path / "b", [entry("e1")], {"e1": (img, lab)})
    cs = ingest_bundle(bundle, tmp_path / "data", N_BANDS)
    prep = PreprocessingConfig(normalization="percentile")
    report = validate_correction_set(cs, prep, leak, max_layer_order_violation=0.05)
    assert report.ok and report.n_usable == 1
    reasons = report.excluded["e1"]
    assert reasons[1].startswith("empty") and reasons[2].startswith("layer order")
    assert reasons[3].startswith("leakage: exact")
    tensors = correction_tensors(cs, ["e1"], prep, report.excluded_indices())
    assert sum(len(t) for t in tensors) == 1 and tensors[0].image_ids == ("corr/e1/0",)

    bad = write_bundle(
        tmp_path / "c",
        [entry("e2", annotation_status="submitted", subject="")],
        {"e2": volume(seed=1)},
    )
    report = validate_correction_set(
        ingest_bundle(bad, tmp_path / "data", N_BANDS), prep, None, 0.05
    )
    assert not report.ok
    assert any("not approved" in e for e in report.errors) and any(
        "pseudonym" in e for e in report.errors
    )


def test_mirrored_near_duplicate_counts_as_leakage() -> None:
    rng = np.random.default_rng(1)
    base = rng.random((64, 64)).astype(np.float32)
    leak = LeakageIndex(
        [
            SplitTensors(
                ("t/v/0",),
                ("DME",),
                ("g1",),
                torch.from_numpy(base[None].astype(np.float16)),
                torch.zeros((1, 1, 64, 64), dtype=torch.uint8),
                torch.ones((1, 1), dtype=torch.bool),
            )
        ],
        0.95,
    )
    assert "mirrored" in (leak.match(np.ascontiguousarray(base[:, ::-1])) or "")
    assert leak.match(rng.random((64, 64)).astype(np.float32)) is None


def test_layer_order_violation_known_answer() -> None:
    lab = layered(12, 10)
    assert layer_order_violation(lab) == 0.0
    lab[0, :3] = 5
    assert layer_order_violation(lab) == pytest.approx(0.3)
    lab[:, 9] = IGNORE_INDEX
    assert layer_order_violation(lab) == pytest.approx(3 / 9)


# --- comparison and gates -----------------------------------------------------------------------


def rows(dice_by_volume: dict[str, list[float]], diagnosis: str = "AMD") -> list[ImageScores]:
    out = []
    for v, values in dice_by_volume.items():
        for k, d in enumerate(values):
            out.append(ImageScores(f"{v}/{k}", v, diagnosis, [np.nan, d, d, d, d, np.nan], d, 0.05))
    return out


POLICY = GatePolicy(
    version="test",
    status="provisional",
    bootstrap_samples=500,
    non_inferiority_margin=0.01,
    per_layer_margin=0.02,
    forgetting_margin=0.01,
    subgroup_margin=0.02,
    calibration_margin=0.01,
    max_image_drop=0.1,
    min_holdout_images=4,
    min_holdout_volumes=2,
    max_inference_time_ratio=1.5,
)


def result(r: list[ImageScores]) -> EvalResult:
    return EvalResult(
        rows=r,
        bins_conf=np.ones(15),
        bins_acc=np.ones(15),
        bins_n=np.ones(15, dtype=np.int64),
        seconds=1.0,
    )


def test_paired_difference_is_clustered_by_volume() -> None:
    a = rows({"v1": [0.9, 0.9], "v2": [0.8, 0.8], "v3": [0.7, 0.7]})
    b = rows({"v1": [0.95, 0.95], "v2": [0.85, 0.85], "v3": [0.75, 0.75]})
    s = paired(a, b, "dice_fg", 500, 0.95, 0)
    assert s["n_volumes"] == 3 and s["n_images"] == 6
    assert s["mean_diff"] == pytest.approx(0.05) and s["ci_low"] == pytest.approx(0.05)


def test_identical_challenger_passes_and_a_worse_one_fails() -> None:
    gate = rows({f"v{i}": [0.9, 0.88] for i in range(4)})
    hold = rows({f"h{i}": [0.8, 0.82] for i in range(3)}, "corr")
    same = decide(POLICY, [1, 2, 3, 4], result(gate), result(gate), result(hold), result(hold), [])
    assert all(g.passed for g in same), [g.detail for g in same if not g.passed]
    worse_gate = rows({f"v{i}": [0.85, 0.83] for i in range(4)})
    worse = {
        g.key: g
        for g in decide(
            POLICY, [1, 2, 3, 4], result(gate), result(worse_gate), result(hold), result(hold), []
        )
    }
    assert not worse["forgetting"].passed and not worse["overall"].passed
    assert worse["new_samples"].passed and worse["per_image"].passed


def test_too_small_holdout_is_not_evaluable_and_fails() -> None:
    gate = rows({f"v{i}": [0.9] for i in range(4)})
    tiny = rows({"h0": [0.8]}, "corr")
    gates = {
        g.key: g
        for g in decide(
            POLICY, [1, 2, 3, 4], result(gate), result(gate), result(tiny), result(tiny), []
        )
    }
    assert not gates["new_samples"].passed and not gates["new_samples"].evaluable
    no_hold = {
        g.key: g for g in decide(POLICY, [1, 2, 3, 4], result(gate), result(gate), None, None, [])
    }
    assert not no_hold["new_samples"].passed


def test_a_single_collapsed_image_fails_the_per_image_gate() -> None:
    gate = rows({f"v{i}": [0.9] * 5 for i in range(6)})
    cand = rows({f"v{i}": [0.9] * 5 for i in range(6)})
    cand[0] = ImageScores(cand[0].image_id, cand[0].volume_id, "AMD", cand[0].dice, 0.5, 0.05)
    gates = {
        g.key: g for g in decide(POLICY, [1, 2, 3, 4], result(gate), result(cand), None, None, [])
    }
    assert not gates["per_image"].passed and gates["per_image"].stats["n_over_limit"] == 1


# --- learner ------------------------------------------------------------------------------------


def test_learner_writes_a_verified_candidate_with_lineage(tmp_path: Path) -> None:
    cfg = load_experiment_config(REPO / "configs/compare/oct5k-rls-unet.yaml")
    small = cfg.model.model_copy(update={"channels": (4, 8, 16, 32, 64)})
    cfg = cfg.model_copy(
        update={
            "model": small,
            "training": cfg.training.model_copy(update={"batch_size": 2, "amp": False}),
        }
    )
    data = split({"A0": ("AMD", 3), "D0": ("DME", 3)}, h=64, w=64)
    recipe = Recipe(learning_rate=1e-3, max_epochs=2, iterations_per_epoch=1)
    res = learn(
        cfg=cfg,
        recipe=recipe,
        init_state=None,
        sources=[Source("old", by_groups(data, ["AMD"]), 1.0)],
        val_sources=[("old", by_groups(data, ["AMD"])), ("new", by_groups(data, ["DME"]))],
        seed=1,
        device=torch.device("cpu"),
        out_dir=tmp_path,
        name="t",
        manifest_fields={
            "dataset_version": cfg.data.dataset_version,
            "split_id": cfg.data.split_id,
            "ontology_version": "test",
            "label_mapping": {i: f"band{i}" for i in range(N_BANDS)},
            "research_only": True,
        },
        lineage={"method": "base", "note": "unit test"},
        repo_root=REPO,
        log=False,
    )
    model, manifest = load_checkpoint(res.manifest_path)
    assert manifest.lineage is not None and manifest.lineage["method"] == "base"
    assert manifest.lineage["recipe"]["max_epochs"] == 2 and manifest.lineage["seed"] == 1
    assert len(res.history) == 2 and "val_dice_fg[new]" in res.history[0]
    assert (res.run_dir / "config.json").is_file()
    parent = {k: v.clone() for k, v in model.state_dict().items()}
    child = learn(
        cfg=cfg,
        recipe=recipe.model_copy(update={"max_epochs": 1}),
        init_state=parent,
        sources=[Source("new", by_groups(data, ["DME"]), 1.0)],
        val_sources=[("new", by_groups(data, ["DME"]))],
        seed=1,
        device=torch.device("cpu"),
        out_dir=tmp_path,
        name="c",
        manifest_fields={
            "dataset_version": cfg.data.dataset_version,
            "split_id": cfg.data.split_id,
            "ontology_version": "test",
            "label_mapping": {i: f"band{i}" for i in range(N_BANDS)},
            "research_only": True,
        },
        lineage={"method": "finetune", "parent": manifest.weights_sha256},
        repo_root=REPO,
        log=False,
    )
    assert child.manifest.weights_sha256 != manifest.weights_sha256
    assert child.manifest.lineage and child.manifest.lineage["parent"] == manifest.weights_sha256


# --- review fixes (2026-11-21) -------------------------------------------------------------------


def test_small_sources_are_sampled_at_their_true_rate_not_rounded_away() -> None:
    """Regression: per-batch fixed counts gave a 3 % source 0 rows in every batch."""
    big = split({"B1": ("AMD", 4)}, fill=0.1)
    small = split({"S1": ("DME", 4)}, fill=0.9)
    gen = torch.Generator().manual_seed(1)
    hits = rows = 0
    for _ in range(400):
        x, _ = sample_mixture(
            [Source("big", big, 0.97), Source("small", small, 0.03)],
            8,
            (32, 24),
            "random_grading",
            gen,
        )
        means = x.mean(dim=(1, 2, 3))
        hits += int((means > 0.5).sum())
        rows += len(means)
    assert 0.015 < hits / rows < 0.05  # about 3 %, never 0


def test_replay_groups_keep_an_exact_share_per_batch_with_several_new_parts() -> None:
    new_a = split({"N1": ("DME", 4)}, fill=0.9)
    new_b = split({"N2": ("DME", 4)}, fill=0.8)
    replay = split({"R1": ("AMD", 4)}, fill=0.1)
    gen = torch.Generator().manual_seed(2)
    for _ in range(20):
        x, _ = sample_mixture(
            [
                Source("a", new_a, 0.45, "new"),
                Source("b", new_b, 0.05, "new"),
                Source("replay", replay, 0.5, "replay"),
            ],
            8,
            (32, 24),
            "random_grading",
            gen,
        )
        assert int((x.mean(dim=(1, 2, 3)) < 0.5).sum()) == 4  # exactly half replay


def test_undefined_image_scores_cannot_hide_a_regression() -> None:
    gate = rows({f"v{i}": [0.9] * 3 for i in range(4)})
    cand = rows({f"v{i}": [0.9] * 3 for i in range(4)})
    cand[0] = ImageScores(cand[0].image_id, cand[0].volume_id, "AMD", cand[0].dice, 0.4, 0.05)
    cand[1] = ImageScores(
        cand[1].image_id, cand[1].volume_id, "AMD", cand[1].dice, float("nan"), 0.05
    )
    g = {x.key: x for x in decide(POLICY, [1, 2, 3, 4], result(gate), result(cand), None, None, [])}
    assert not g["per_image"].passed
    assert (
        g["per_image"].stats["n_over_limit"] == 1 and g["per_image"].stats["n_not_comparable"] == 1
    )


def test_calibration_gate_needs_two_volumes() -> None:
    one = rows({"v0": [0.9, 0.9, 0.9]})
    g = {x.key: x for x in decide(POLICY, [1, 2, 3, 4], result(one), result(one), None, None, [])}
    assert not g["calibration"].evaluable and not g["calibration"].passed


def test_study_state_detects_changed_weights_and_locks_training_after_test_use(
    tmp_path: Path,
) -> None:
    from retinaseg.continual_learning.study import State, StudyError

    run_dir = tmp_path / "r"
    run_dir.mkdir()
    (run_dir / "best.pt").write_bytes(b"weights-v1")
    import hashlib

    digest = "sha256:" + hashlib.sha256(b"weights-v1").hexdigest()
    (run_dir / "best.json").write_text(
        json.dumps({"weights_file": "best.pt", "weights_sha256": digest}), encoding="utf-8"
    )
    state = State(tmp_path / "state.json")
    state.put("1/base/0", {"manifest": str(run_dir / "best.json"), "weights_sha256": digest})
    assert state.run("1/base/0") is not None and not state.test_accessed
    (run_dir / "best.pt").write_bytes(b"weights-v2")
    with pytest.raises(StudyError, match="weights changed"):
        state.run("1/base/0")
    state.data["test_access_started_at"] = "2026-11-21T00:00:00+00:00"
    assert State(tmp_path / "state.json").test_accessed is False  # not saved yet
    state.save()
    assert State(tmp_path / "state.json").test_accessed is True
