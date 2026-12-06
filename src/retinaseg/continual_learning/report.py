"""Incremental-learning research report (ADR-0020 §6).

Every number is read from the study's own runs and its single evaluation. Sentences that
interpret a difference are generated from the confidence interval, never written by hand.
No patient images are included.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import matplotlib as mpl

mpl.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from retinaseg import RUO_NOTICE
from retinaseg.continual_learning.protocol import METHOD_LABEL

if TYPE_CHECKING:
    from retinaseg.continual_learning.protocol import GatePolicy, StudyProtocol
    from retinaseg.continual_learning.study import StudyData
    from retinaseg.provenance.git import GitInfo

ORDER = ("base", "full", "finetune", "replay")
LABEL = {"base": "Base model", **METHOD_LABEL}
COLOUR = {"base": "#555555", "full": "#0072B2", "finetune": "#D55E00", "replay": "#009E73"}


def _f(v: float, d: int = 4) -> str:
    return f"{v:.{d}f}" if isinstance(v, int | float) and np.isfinite(v) else "n/a"


def _ms(values: list[float], d: int = 4) -> str:
    arr = np.asarray([v for v in values if np.isfinite(v)], dtype=np.float64)
    if arr.size == 0:
        return "n/a"
    if arr.size == 1:
        return f"{arr[0]:.{d}f}"
    return f"{arr.mean():.{d}f} ± {arr.std(ddof=1):.{d}f}"


def _cells(table: list[dict[str, Any]], method: str, rnd: int, key: str) -> list[float]:
    return [float(e[key]) for e in table if e["method"] == method and e["round"] == rnd]


def _series(
    table: list[dict[str, Any]], method: str, key: str, rounds: int
) -> tuple[list[int], list[float], list[float]]:
    xs: list[int] = []
    ms: list[float] = []
    sds: list[float] = []
    for rnd in range(rounds + 1):
        src = "base" if rnd == 0 else method
        vals = [v for v in _cells(table, src, rnd, key) if np.isfinite(v)]
        if not vals:
            continue
        xs.append(rnd)
        ms.append(float(np.mean(vals)))
        sds.append(float(np.std(vals, ddof=1)) if len(vals) > 1 else 0.0)
    return xs, ms, sds


def vols(d: Any) -> int:
    return len({i.rsplit("/", 1)[0] for i in d.image_ids})


def _figures(analysis: dict[str, Any], protocol: StudyProtocol, out: Path) -> dict[str, Path]:
    table, rounds = analysis["table"], protocol.rounds
    paths: dict[str, Path] = {}
    fig, axes = plt.subplots(1, 3, figsize=(15, 4.2))
    for ax, key, title in zip(
        axes,
        ("new_dice", "old_dice", "forgetting"),
        (
            "New samples (DME test): foreground Dice",
            "Old samples (Normal + AMD test): foreground Dice",
            "Forgetting: base old-sample Dice minus model's",
        ),
        strict=True,
    ):
        for m in protocol.methods:
            xs, ms, sds = _series(table, m, key, rounds)
            ax.errorbar(xs, ms, yerr=sds, marker="o", capsize=3, label=LABEL[m], color=COLOUR[m])
        ax.set_xlabel("Learning round (0 = base model)")
        ax.set_xticks(range(rounds + 1))
        ax.set_title(title, fontsize=10)
        ax.grid(alpha=0.3)
    axes[2].axhline(0, color="black", lw=0.8)
    axes[0].legend(fontsize=8)
    fig.tight_layout()
    paths["rounds"] = out / "rounds.png"
    fig.savefig(paths["rounds"], dpi=130)
    plt.close(fig)

    fig, axes = plt.subplots(1, 2, figsize=(11, 4.2))
    for m in protocol.methods:
        pts = sorted(
            {
                (e["new_bscans"], e["round"])
                for e in table
                if e["method"] in (m, "base") and (e["method"] == m or e["round"] == 0)
            }
        )
        xs, ms, sds = [], [], []
        for n, rnd in pts:
            vals = _cells(table, "base" if rnd == 0 else m, rnd, "new_dice")
            xs.append(n)
            ms.append(float(np.mean(vals)))
            sds.append(float(np.std(vals, ddof=1)) if len(vals) > 1 else 0.0)
        axes[0].errorbar(xs, ms, yerr=sds, marker="o", capsize=3, label=LABEL[m], color=COLOUR[m])
        xs2, ms2, sds2 = _series(table, m, "cum_minutes", rounds)
        axes[1].errorbar(
            xs2, ms2, yerr=sds2, marker="o", capsize=3, label=LABEL[m], color=COLOUR[m]
        )
    axes[0].set_xlabel("Cumulative new annotated B-scans")
    axes[0].set_title("Annotation efficiency: new-sample Dice", fontsize=10)
    axes[1].set_xlabel("Learning round (0 = base model)")
    axes[1].set_title("Cumulative training time (minutes, wall clock)", fontsize=10)
    axes[1].set_xticks(range(rounds + 1))
    for ax in axes:
        ax.grid(alpha=0.3)
        ax.legend(fontsize=8)
    fig.tight_layout()
    paths["efficiency"] = out / "efficiency.png"
    fig.savefig(paths["efficiency"], dpi=130)
    plt.close(fig)
    return paths


def _finding(c: dict[str, Any]) -> str:
    a, b = LABEL[c["a"]], LABEL[c["b"]]
    if not np.isfinite(c["mean_diff"]):
        return f"- {b} - {a}, {c['subset']} samples: not estimable."
    ci = (
        f"{c['mean_diff']:+.4f} (95% CI {c['ci_low']:+.4f} to {c['ci_high']:+.4f}, "
        f"{int(c['n_volumes'])} volumes)"
    )
    if c["ci_low"] <= 0 <= c["ci_high"]:
        verdict = "the interval includes 0: no reliable difference at this sample size"
    else:
        verdict = f"the interval excludes 0: favours **{b if c['mean_diff'] > 0 else a}**"
    return f"- {b} - {a}, {c['subset']} samples: {ci}; {verdict}."


def write_study_report(
    *,
    repo_root: Path,
    protocol: StudyProtocol,
    protocol_path: Path,
    policy: GatePolicy,
    state: dict[str, Any],
    data: StudyData,
    analysis: dict[str, Any],
    gates: list[dict[str, Any]],
    reference: dict[str, dict[str, float]],
    evaluation_path: Path,
    smoke: bool,
    env: dict[str, Any],
    git: GitInfo | None,
    protocol_file_sha256: str,
    foreground: list[int],
) -> Path:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    name = protocol.name + ("-smoke" if smoke else "")
    out = repo_root / "reports" / "continual_learning" / f"{name}-{stamp}"
    out.mkdir(parents=True, exist_ok=False)
    figs = _figures(analysis, protocol, out)
    table, rounds = analysis["table"], protocol.rounds
    seeds_done = sorted({e["seed"] for e in table})
    split_word = "validation" if data.eval_split == "val" else "test"
    lines: list[str] = []
    w = lines.append
    w(f"# Incremental-learning research report: {protocol.name}")
    w("")
    w(f"> {RUO_NOTICE}")
    if smoke:
        w("> **SMOKE RUN.** Two-epoch models on a few volumes, evaluated on the validation split.")
        w("> It checks that the pipeline works. **These numbers are not results.**")
    w("> **Simulation.** No expert corrections from the platform exist yet. Existing OCT5k manual")
    w(
        "> gradings of a held-back diagnosis group stand in for corrections. They are complete manual"
    )
    w("> gradings, not edits of model output. Research-only data, not for commercial use.")
    if not smoke:
        uses = len(state.get("test_evaluations") or [1])
        w(
            "> Evaluated once on the locked test split after all training finished."
            if uses <= 1
            else f"> **Protocol deviation:** the test split was evaluated {uses} times (see §1)."
        )
    w("> Dice and calibration describe agreement with graders and the model's own probabilities.")
    w("> They are not clinical certainty and support no clinical claim.")
    w("")
    w("## 1. Question and protocol")
    w("")
    w(
        "How do three ways of learning from newly annotated samples compare: full retraining, "
        "incremental fine-tuning, and fine-tuning with experience replay? Measures: performance "
        "on new and old samples, forgetting, generalisation, annotation efficiency, and "
        "improvement across rounds."
    )
    w("")
    w("| Item | Value |")
    w("|---|---|")
    w(
        f"| Protocol file | `{protocol_path.relative_to(repo_root).as_posix()}` (`{protocol_file_sha256}`) |"
    )
    w(f"| Protocol hash | `{protocol.protocol_hash}` (ADR-0020 §6) |")
    w(f"| Dataset / split | `{protocol.dataset_version}` / `{protocol.split_id}` |")
    w(
        f"| Old domain / new domain | {', '.join(protocol.old_groups)} / {', '.join(protocol.new_groups)} |"
    )
    w(f"| Rounds | {rounds} (volume-level arrival, round seed {protocol.round_seed}) |")
    w(f"| Base and full-retraining recipe | {protocol.base.model_dump()} |")
    w(f"| Fine-tuning recipe | {protocol.finetune.model_dump()} |")
    w(
        f"| Replay | buffer {protocol.replay.buffer_size} B-scans, {protocol.replay.ratio:.0%} of each batch |"
    )
    w(
        "| Model selection | mean foreground Dice over old and new validation images (base: old only) |"
    )
    w(f"| Seeds | planned {list(protocol.seeds)}; completed {seeds_done} |")
    w(
        f"| Started / evaluated | {state.get('started_at')} / {state.get('test_evaluated_at', 'smoke: validation split')} |"
    )
    devs = state.get("deviations") or []
    w(f"| Protocol deviations | {'; '.join(devs) if devs else 'none recorded'} |")
    w("")
    w("### Data")
    w("")
    w("| Set | Volumes | B-scans |")
    w("|---|---|---|")
    w(f"| Old-domain training | {vols(data.old_train)} | {len(data.old_train)} |")
    for k, r in enumerate(data.rounds, 1):
        w(f"| New-domain round {k} | {vols(r)} | {len(r)} |")
    w(
        f"| Old / new validation | {vols(data.old_val)} / {vols(data.new_val)} | {len(data.old_val)} / {len(data.new_val)} |"
    )
    counts: dict[str, list[int]] = {}
    for d in data.eval_set.diagnosis:
        counts.setdefault(d, [0, 0])[1] += 1
    for d in counts:
        counts[d][0] = len(
            {
                i.rsplit("/", 1)[0]
                for i, g in zip(data.eval_set.image_ids, data.eval_set.diagnosis, strict=True)
                if g == d
            }
        )
    for d, (nv, nb) in sorted(counts.items()):
        w(f"| Evaluation ({split_word}), {d} | {nv} | {nb} |")
    w("")
    w("## 2. Results by round")
    w("")
    w(
        f"Mean ± SD over {len(seeds_done)} seed(s). Foreground Dice = mean over retinal layers {foreground}."
    )
    w("Forgetting = base model's old-sample Dice minus this model's (positive = forgot).")
    w("Backward transfer = change in old-sample Dice since the same method's previous round.")
    w("")
    w(
        "| Method | Round | New B-scans | New-sample Dice | Old-sample Dice | All test Dice | Forgetting | Backward transfer | ECE | Cumulative minutes |"
    )
    w("|---|---|---|---|---|---|---|---|---|---|")
    for m in ORDER:
        for rnd in range(rounds + 1):
            if (m == "base") != (rnd == 0) or (m != "base" and m not in protocol.methods):
                continue
            n_new = _cells(table, m, rnd, "new_bscans")
            w(
                f"| {LABEL[m]} | {rnd} | {int(n_new[0]) if n_new else 0} | {_ms(_cells(table, m, rnd, 'new_dice'))} | {_ms(_cells(table, m, rnd, 'old_dice'))} | "
                f"{_ms(_cells(table, m, rnd, 'all_dice'))} | {_ms(_cells(table, m, rnd, 'forgetting'))} | {_ms(_cells(table, m, rnd, 'bwt_old'))} | {_ms(_cells(table, m, rnd, 'ece'))} | "
                f"{_ms(_cells(table, m, rnd, 'cum_minutes'), 1)} |"
            )
    w("")
    w(f"![Rounds]({figs['rounds'].name})")
    w("")
    w("## 3. Method comparisons at the last round")
    w("")
    w(
        "Paired per-image differences, averaged over seeds per image, then over volumes; "
        "95 % percentile bootstrap over volumes. Descriptive only: no hypothesis test was "
        "pre-specified, and several comparisons are shown."
    )
    w("")
    for c in analysis["comparisons"]:
        w(_finding(c))
    w("")
    w("### Per layer (last round, mean over seeds)")
    w("")
    w(
        "| Method | "
        + " | ".join(f"New L{c}" for c in foreground)
        + " | "
        + " | ".join(f"Old L{c}" for c in foreground)
        + " |"
    )
    w("|---|" + "---|" * (2 * len(foreground)))
    for m in ORDER:
        rnd = 0 if m == "base" else rounds
        if m != "base" and m not in protocol.methods:
            continue
        new_cells = [_ms(_cells(table, m, rnd, f"new_dice_{c}")) for c in foreground]
        old_cells = [_ms(_cells(table, m, rnd, f"old_dice_{c}")) for c in foreground]
        w(f"| {LABEL[m]} | " + " | ".join(new_cells + old_cells) + " |")
    w("")
    w("## 4. Generalisation")
    w("")
    w(
        f"All {split_word} subjects are unseen in training. Spread across diagnosis groups and "
        "the validation-to-test gap indicate how well performance carries over. With one device "
        "and one site, **out-of-distribution generalisation cannot be measured here.**"
    )
    w("")
    groups = (*protocol.old_groups, *protocol.new_groups)
    w(
        "| Method (last round) | "
        + " | ".join(groups)
        + " | Validation Dice | Test Dice | Gap (val - test) |"
    )
    w("|---|" + "---|" * (len(groups) + 3))
    for m in ORDER:
        rnd = 0 if m == "base" else rounds
        if m != "base" and m not in protocol.methods:
            continue
        gcells = [_ms(_cells(table, m, rnd, f"dice_{g}")) for g in groups]
        val = _cells(table, m, rnd, "val_dice")
        tst = _cells(table, m, rnd, "all_dice")
        gap = [v - t for v, t in zip(val, tst, strict=True)]
        w(f"| {LABEL[m]} | " + " | ".join(gcells) + f" | {_ms(val)} | {_ms(tst)} | {_ms(gap)} |")
    w("")
    w("## 5. Annotation efficiency")
    w("")
    w(
        "New-sample Dice gained over the base model per 100 newly annotated B-scans. Annotation "
        "effort is approximated by the B-scan count; real correction effort (editing model "
        "output) is likely lower per B-scan and is not measured by this simulation."
    )
    w("")
    w("| Method | " + " | ".join(f"Round {r}" for r in range(1, rounds + 1)) + " |")
    w("|---|" + "---|" * rounds)
    for m in protocol.methods:
        cells = []
        for rnd in range(1, rounds + 1):
            gains = []
            for e in table:
                if e["method"] == m and e["round"] == rnd and e["new_bscans"]:
                    base = next(b for b in table if b["seed"] == e["seed"] and b["round"] == 0)
                    gains.append((e["new_dice"] - base["new_dice"]) / e["new_bscans"] * 100)
            cells.append(_ms(gains))
        w(f"| {LABEL[m]} | " + " | ".join(cells) + " |")
    w("")
    w(f"![Efficiency]({figs['efficiency'].name})")
    w("")
    w("## 6. Would the gates have accepted these models?")
    w("")
    w(
        f"Illustration with gate policy **{policy.version} ({policy.status})**: each last-round model "
        "is the challenger and the seed's base model the champion. Gate set = old-domain images, "
        "holdout = new-domain images, both from the single evaluation above (no further access to "
        "the test split). Calibration and functional checks are not part of this illustration. "
        + (policy.status_note.strip() if policy.status == "provisional" else "")
    )
    w("")
    w("| Seed | Method | All illustrated gates passed | Failed gates |")
    w("|---|---|---|---|")
    for g in gates:
        w(
            f"| {g['seed']} | {LABEL[g['method']]} | {'yes' if g['passed'] else 'no'} | {'; '.join(g['failed']) or '—'} |"
        )
    w("")
    w("## 7. Context: agreement between human graders")
    w("")
    w(
        "Foreground Dice between pairs of OCT5k gradings of the same evaluation images. This is "
        "context for the scale of differences, not a target."
    )
    w("")
    for subset_name, ref in reference.items():
        w(
            f"- {subset_name} samples: {_f(ref.get('ref_intergrader_dice_fg', float('nan')))} "
            f"({int(ref.get('ref_intergrader_pairs', 0))} grading pairs)"
        )
    w("")
    w("## 8. Limitations")
    w("")
    for item in (
        "Simulation with complete manual gradings, not expert corrections of model output.",
        "One dataset, one device type, one site; diagnosis groups as the only shift.",
        f"{len(seeds_done)} seed(s); differences smaller than the seed spread are not interpretable.",
        "Few volumes per group in the evaluation split, so confidence intervals are wide.",
        "Wall-clock training times depend on other GPU load at the time (see the run logs).",
        "Recipes (learning rate, epochs, replay ratio and buffer size) were fixed in advance, "
        "not tuned; another setting could change the ranking.",
        "Gate margins are provisional placeholders, not clinically agreed limits.",
    ):
        w(f"- {item}")
    w("")
    w("## 9. Provenance")
    w("")
    w(f"- Git commit `{git.commit if git else 'none'}` (dirty: {git.dirty if git else 'unknown'})")
    w(f"- Evaluation file `{evaluation_path.relative_to(repo_root).as_posix()}`")
    acc = env.get("accelerator", {})
    w(
        f"- Device: {acc.get('device_name', acc.get('cuda_device_name', 'n/a'))}; torch {env.get('packages', {}).get('torch')}"
    )
    w("")
    w("| Seed | Method | Round | Epochs | Weights SHA-256 |")
    w("|---|---|---|---|---|")
    for _, run in sorted(
        state["runs"].items(),
        key=lambda kv: (kv[1]["seed"], ORDER.index(kv[1]["method"]), kv[1]["round"]),
    ):
        w(
            f"| {run['seed']} | {run['method']} | {run['round']} | {run['epochs_run']} | `{run['weights_sha256']}` |"
        )
    (out / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (out / "results.json").write_text(
        json.dumps(
            {
                "protocol_hash": protocol.protocol_hash,
                "smoke": smoke,
                "table": table,
                "comparisons": analysis["comparisons"],
                "gate_illustration": gates,
                "reference": reference,
            },
            indent=1,
            default=float,
        ),
        encoding="utf-8",
    )
    return out / "report.md"
