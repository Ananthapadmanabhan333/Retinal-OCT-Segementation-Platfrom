"""Validation gates: champion vs challenger on the same images (ADR-0020 §4).

``decide`` works on evaluation results, so the platform's gate runs and the research study
apply exactly the same rules. A gate that cannot be evaluated (too little data) **fails**:
the absence of evidence is never treated as a pass. A passing report is a precondition for a
human approval, not an approval.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import torch

from retinaseg.continual_learning.evaluation import EvalResult, ImageScores, evaluate, paired
from retinaseg.continual_learning.protocol import GatePolicy
from retinaseg.models.checkpoint import CheckpointManifest, load_checkpoint
from retinaseg.provenance.hashing import IntegrityError
from retinaseg.training.data import SplitTensors


@dataclass(frozen=True)
class Gate:
    key: str
    title: str
    passed: bool
    evaluable: bool
    detail: str
    stats: dict[str, Any]

    def as_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "title": self.title,
            "passed": self.passed,
            "evaluable": self.evaluable,
            "detail": self.detail,
            "stats": self.stats,
        }


def _ni(
    key: str,
    title: str,
    champ: list[ImageScores],
    cand: list[ImageScores],
    metric: str,
    margin: float,
    policy: GatePolicy,
    min_volumes: int = 2,
    min_images: int = 1,
) -> Gate:
    """Non-inferiority: lower CI bound of (challenger - champion) above -margin."""
    s = paired(
        champ, cand, metric, policy.bootstrap_samples, policy.confidence, policy.bootstrap_seed
    )
    if s["n_volumes"] < min_volumes or s.get("n_images", 0) < min_images:
        return Gate(
            key,
            title,
            False,
            False,
            f"not evaluable: {int(s['n_volumes'])} volumes / {int(s.get('n_images', 0))} images "
            f"(minimum {min_volumes} / {min_images})",
            s,
        )
    ok = s["ci_low"] > -margin
    return Gate(
        key,
        title,
        bool(ok),
        True,
        f"{metric} difference {s['mean_diff']:+.4f} "
        f"({policy.confidence:.0%} CI {s['ci_low']:+.4f} to {s['ci_high']:+.4f}); "
        f"lower bound must be above -{margin}",
        s,
    )


def functional_checks(
    champion: tuple[torch.nn.Module, CheckpointManifest],
    candidate: tuple[torch.nn.Module, CheckpointManifest],
    probe: SplitTensors,
    device: torch.device,
) -> list[dict[str, Any]]:
    """Regression tests that do not depend on accuracy."""
    (_, man0), (m1, man1) = champion, candidate
    checks: list[dict[str, Any]] = [
        {"check": "weights hash verified on load", "passed": True},
        {
            "check": "label mapping and ontology match the champion",
            "passed": man0.label_mapping == man1.label_mapping
            and man0.ontology_version == man1.ontology_version,
        },
        {
            "check": "same number of output classes",
            "passed": man0.model.out_channels == man1.model.out_channels,
        },
    ]
    m1.eval()
    n = min(2, len(probe))
    x = probe.images[:n].float().unsqueeze(1).to(device)
    pad = man1.model.downsample_factor
    h, w = x.shape[-2:]
    x = torch.nn.functional.pad(x, (0, (-w) % pad, 0, (-h) % pad))
    with torch.no_grad():
        a = m1(x)
        b = m1(x)
    checks += [
        {
            "check": "output shape (N, classes, H, W)",
            "passed": tuple(a.shape) == (n, man1.model.out_channels, *x.shape[-2:]),
        },
        {"check": "finite outputs", "passed": bool(torch.isfinite(a).all())},
        {
            "check": "deterministic prediction",
            "passed": bool(torch.equal(a.argmax(1), b.argmax(1))),
        },
    ]
    return checks


def decide(
    policy: GatePolicy,
    foreground: list[int],
    champ_gate: EvalResult,
    cand_gate: EvalResult,
    champ_hold: EvalResult | None,
    cand_hold: EvalResult | None,
    functional: list[dict[str, Any]],
    time_ratio: float | None = None,
) -> list[Gate]:
    gates: list[Gate] = []
    gates.append(
        _ni(
            "forgetting",
            "No forgetting on the original data (gate set)",
            champ_gate.rows,
            cand_gate.rows,
            "dice_fg",
            policy.forgetting_margin,
            policy,
        )
    )
    for c in foreground:
        gates.append(
            _ni(
                f"layer_{c}",
                f"Layer {c} non-inferior (gate set)",
                champ_gate.rows,
                cand_gate.rows,
                f"dice_{c}",
                policy.per_layer_margin,
                policy,
            )
        )
    champ_groups, cand_groups = champ_gate.by_group(), cand_gate.by_group()
    for g in sorted(champ_groups):
        gates.append(
            _ni(
                f"subgroup_{g}",
                f"Subgroup {g} non-inferior (gate set)",
                champ_groups[g],
                cand_groups.get(g, []),
                "dice_fg",
                policy.subgroup_margin,
                policy,
            )
        )
    if champ_hold is not None and cand_hold is not None:
        gates.append(
            _ni(
                "new_samples",
                "New samples (correction holdout) non-inferior or better",
                champ_hold.rows,
                cand_hold.rows,
                "dice_fg",
                policy.non_inferiority_margin,
                policy,
                min_volumes=policy.min_holdout_volumes,
                min_images=policy.min_holdout_images,
            )
        )
    else:
        gates.append(
            Gate(
                "new_samples",
                "New samples (correction holdout) non-inferior or better",
                False,
                False,
                "not evaluable: no holdout of new samples",
                {},
            )
        )
    pooled_champ = champ_gate.rows + (champ_hold.rows if champ_hold else [])
    pooled_cand = cand_gate.rows + (cand_hold.rows if cand_hold else [])
    gates.append(
        _ni(
            "overall",
            "Overall non-inferiority (gate set and holdout)",
            pooled_champ,
            pooled_cand,
            "dice_fg",
            policy.non_inferiority_margin,
            policy,
        )
    )
    cal = paired(
        champ_gate.rows,
        cand_gate.rows,
        "ece",
        policy.bootstrap_samples,
        policy.confidence,
        policy.bootstrap_seed,
    )
    cal_evaluable = bool(np.isfinite(cal["ci_high"]) and cal["n_volumes"] >= 2)
    cal_ok = cal_evaluable and cal["ci_high"] < policy.calibration_margin
    gates.append(
        Gate(
            "calibration",
            "Calibration not worse (expected calibration error, gate set)",
            cal_ok,
            cal_evaluable,
            f"ECE difference {cal['mean_diff']:+.4f} (upper bound {cal['ci_high']:+.4f}) must be "
            f"below {policy.calibration_margin}; dataset ECE champion {champ_gate.ece:.4f}, "
            f"challenger {cand_gate.ece:.4f}",
            {**cal, "ece_champion": champ_gate.ece, "ece_challenger": cand_gate.ece},
        )
    )
    a = {r.image_id: r.dice_fg for r in pooled_champ}
    paired_drops = [(a[r.image_id] - r.dice_fg, r.image_id) for r in pooled_cand if r.image_id in a]
    # NaN (no foreground in reference or prediction) must not hide a regression: such images
    # are counted and make the gate fail, because the challenger's output cannot be compared.
    finite = [(d, i) for d, i in paired_drops if np.isfinite(d)]
    n_undefined = len(paired_drops) - len(finite)
    n_over = sum(1 for d, _ in finite if d > policy.max_image_drop)
    worst = max(finite) if finite else (float("nan"), "")
    gates.append(
        Gate(
            "per_image",
            "No single image regresses beyond the limit",
            bool(finite) and n_over == 0 and n_undefined == 0,
            bool(finite),
            f"largest per-image Dice loss {worst[0]:.4f} ({worst[1]}); limit "
            f"{policy.max_image_drop}; {n_over} over the limit, {n_undefined} not comparable",
            {
                "largest_drop": worst[0],
                "image": worst[1],
                "n_over_limit": n_over,
                "n_not_comparable": n_undefined,
            },
        )
    )
    if time_ratio is None:
        t0 = champ_gate.seconds / max(len(champ_gate.rows), 1)
        t1 = cand_gate.seconds / max(len(cand_gate.rows), 1)
        ratio = t1 / t0 if t0 > 0 else float("nan")
    else:
        ratio = time_ratio
    functional = [
        *functional,
        {
            "check": f"inference time within {policy.max_inference_time_ratio}x of the champion",
            "passed": bool(np.isfinite(ratio) and ratio <= policy.max_inference_time_ratio),
            "ratio": ratio,
        },
    ]
    failed = [f["check"] for f in functional if not f["passed"]]
    gates.append(
        Gate(
            "regression_tests",
            "Functional regression tests",
            not failed,
            True,
            "all passed" if not failed else "failed: " + "; ".join(failed),
            {"checks": functional},
        )
    )
    return gates


def _eval_all(
    model: torch.nn.Module,
    parts: list[SplitTensors],
    manifest: CheckpointManifest,
    foreground: list[int],
    device: torch.device,
    bins: int,
) -> EvalResult:
    out = EvalResult()
    for data in parts:
        r = evaluate(
            model,
            data,
            manifest.model.out_channels,
            foreground,
            device,
            manifest.model.downsample_factor,
            bins,
        )
        out.rows += r.rows
        out.seconds += r.seconds
        for name in ("bins_conf", "bins_acc", "bins_n"):
            cur, add = getattr(out, name), getattr(r, name)
            setattr(out, name, add.copy() if cur is None else cur + add)
    return out


def run_gates(
    *,
    champion_path: Path,
    candidate_path: Path,
    policy: GatePolicy,
    gate_set: list[SplitTensors],
    holdout: list[SplitTensors],
    foreground: list[int],
    device: torch.device,
    out_dir: Path,
    gate_runs: int,
    context: dict[str, Any],
) -> tuple[Path, dict[str, Any]]:
    """Evaluate both models, decide every gate, and write ``gate_report.json`` + ``.md``."""
    try:
        m0, man0 = load_checkpoint(champion_path, map_location=device)
        m1, man1 = load_checkpoint(candidate_path, map_location=device)
    except IntegrityError as exc:
        raise SystemExit(f"weights failed verification: {exc}") from exc
    m0, m1 = m0.to(device), m1.to(device)
    started = time.perf_counter()
    bins = policy.calibration_bins
    e0 = _eval_all(m0, gate_set, man0, foreground, device, bins)
    e1 = _eval_all(m1, gate_set, man1, foreground, device, bins)
    h0 = _eval_all(m0, holdout, man0, foreground, device, bins) if holdout else None
    h1 = _eval_all(m1, holdout, man1, foreground, device, bins) if holdout else None
    functional = functional_checks((m0, man0), (m1, man1), gate_set[0], device)
    from retinaseg.evaluation.segmentation import benchmark_inference

    shape = (int(gate_set[0].images.shape[1]), int(gate_set[0].images.shape[2]))
    b0 = benchmark_inference(m0, shape, device, device.type == "cuda", (1,), warmup=3, iters=10)
    b1 = benchmark_inference(m1, shape, device, device.type == "cuda", (1,), warmup=3, iters=10)
    ratio = b1["latency_ms_median_b1"] / b0["latency_ms_median_b1"]
    gates = decide(policy, foreground, e0, e1, h0, h1, functional, time_ratio=ratio)
    passed = all(g.passed for g in gates)
    report: dict[str, Any] = {
        "kind": "rls-gate-report",
        "created_utc": datetime.now(UTC).replace(microsecond=0).isoformat(),
        "passed": passed,
        "decision_note": (
            "All gates passed. This makes the challenger eligible for a human approval; "
            "it does not approve or activate it."
            if passed
            else "At least one gate failed or could not be evaluated. The challenger cannot be "
            "approved against this champion."
        ),
        "policy": {
            "version": policy.version,
            "status": policy.status,
            "status_note": policy.status_note,
            "hash": policy.policy_hash,
            "values": policy.model_dump(mode="json"),
        },
        "champion": {"manifest": str(champion_path), "weights_sha256": man0.weights_sha256},
        "challenger": {"manifest": str(candidate_path), "weights_sha256": man1.weights_sha256},
        "gate_set_uses": gate_runs,
        "gates": [g.as_dict() for g in gates],
        "summary": {
            "gate_set": {"champion": e0.summary(foreground), "challenger": e1.summary(foreground)},
            "holdout": (
                {"champion": h0.summary(foreground), "challenger": h1.summary(foreground)}
                if h0 and h1
                else None
            ),
        },
        "seconds": round(time.perf_counter() - started, 1),
        **context,
    }
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    target = out_dir / f"gates-{stamp}"
    target.mkdir(parents=True, exist_ok=False)
    path = target / "gate_report.json"
    path.write_text(json.dumps(report, indent=1, default=_json_default), encoding="utf-8")
    (target / "gate_report.md").write_text(gate_markdown(report), encoding="utf-8")
    return path, report


def _json_default(value: Any) -> Any:
    if isinstance(value, np.generic):
        return value.item()
    raise TypeError(type(value))


def _fmt(v: Any) -> str:
    return f"{v:.4f}" if isinstance(v, float) and np.isfinite(v) else "n/a"


def gate_markdown(report: dict[str, Any]) -> str:
    pol = report["policy"]
    lines = [
        "# Validation gate report",
        "",
        "Research use only. Model confidence and calibration describe the model's "
        "probabilities, not clinical certainty.",
        "",
        f"- **Result:** {'all gates passed' if report['passed'] else 'NOT passed'}. "
        + report["decision_note"],
        f"- **Gate policy:** {pol['version']} ({pol['status']}). {pol['status_note']}".rstrip(),
        f"- **Champion:** `{report['champion']['weights_sha256']}`",
        f"- **Challenger:** `{report['challenger']['weights_sha256']}`",
        f"- **Gate-set uses so far:** {report['gate_set_uses']} (each use erodes its independence)",
        "",
        "| Gate | Result | Detail |",
        "|---|---|---|",
    ]
    for g in report["gates"]:
        res = "pass" if g["passed"] else ("not evaluable" if not g["evaluable"] else "FAIL")
        lines.append(f"| {g['title']} | {res} | {g['detail']} |")
    s = report["summary"]
    lines += ["", "## Summary metrics", "", "| Set | Model | Images | Foreground Dice | ECE |"]
    lines.append("|---|---|---|---|---|")
    for name in ("gate_set", "holdout"):
        if s.get(name):
            for who in ("champion", "challenger"):
                m = s[name][who]
                lines.append(
                    f"| {name.replace('_', ' ')} | {who} | {int(m.get('n_images', 0))} | "
                    f"{_fmt(m.get('dice_fg'))} | {_fmt(m.get('ece'))} |"
                )
    return "\n".join(lines) + "\n"
