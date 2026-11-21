"""Uncertainty evaluation report: aggregate plots (no patient images) + Markdown."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

import matplotlib as mpl

mpl.use("Agg")
import matplotlib.pyplot as plt

from retinaseg import RUO_NOTICE
from retinaseg.training.loop_support import format_float as ff

if TYPE_CHECKING:
    from retinaseg.uncertainty.evaluate import UncertaintyRun

SCORE_LABELS = {
    "entropy": "predictive entropy",
    "mutual_information": "mutual information",
    "variance": "predictive variance (pred. class)",
    "one_minus_confidence": "1 - max mean probability",
}


def _plots(s: dict[str, Any], out: Path) -> list[Path]:
    paths = []
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.5))
    for ax, pop in zip(axes, ("all", "roi"), strict=True):
        for kind, style in (("mc", "-o"), ("deterministic", "--s")):
            b = s["calibration"][f"{kind}_{pop}"]["bins"]
            conf = [c for c, n in zip(b["confidence"], b["count"], strict=True) if n > 0]
            acc = [a for a, n in zip(b["accuracy"], b["count"], strict=True) if n > 0]
            ax.plot(
                conf,
                acc,
                style,
                ms=3,
                label=f"{kind} (ECE {s['calibration'][f'{kind}_{pop}']['ece']:.4f})",
            )
        ax.plot([0, 1], [0, 1], "k:", lw=1, label="perfect calibration")
        ax.set(
            title=f"Reliability diagram - {pop} pixels",
            xlabel="confidence (max mean prob.)",
            ylabel="accuracy",
            xlim=(0, 1),
            ylim=(0, 1),
        )
        ax.legend(fontsize=8)
    fig.tight_layout()
    paths.append(out / "reliability.png")
    fig.savefig(paths[-1], dpi=110)
    plt.close(fig)

    fig, axes = plt.subplots(1, 3, figsize=(16, 4.5))
    for score, label in SCORE_LABELS.items():
        r = s["error_detection"][f"{score}_roi"]
        if "risk_coverage" in r:
            axes[0].plot(
                r["risk_coverage"]["coverage"],
                r["risk_coverage"]["risk"],
                label=f"{label} (AURC {r['aurc']:.4f})",
            )
            axes[1].plot(
                r["roc"]["fpr"], r["roc"]["tpr"], label=f"{label} (AUROC {r['auroc']:.3f})"
            )
    axes[0].set(
        title="Pixel risk-coverage (ROI)",
        xlabel="coverage (least uncertain kept)",
        ylabel="error rate of kept pixels",
    )
    axes[1].plot([0, 1], [0, 1], "k:", lw=1)
    axes[1].set(
        title="Error detection ROC (ROI)", xlabel="false-positive rate", ylabel="true-positive rate"
    )
    rc = s["image_level_risk_coverage"]
    axes[2].plot(rc["coverage"], rc["risk"], label="ranked by retina mean entropy")
    axes[2].plot(rc["coverage"], rc["oracle_risk"], "k:", label="oracle (ranked by true error)")
    axes[2].set(
        title="Image risk-coverage",
        xlabel="fraction of B-scans accepted",
        ylabel="mean (1 - Dice fg) of accepted",
    )
    for ax in axes:
        ax.legend(fontsize=7)
    fig.tight_layout()
    paths.append(out / "risk_coverage_roc.png")
    fig.savefig(paths[-1], dpi=110)
    plt.close(fig)

    conv = s["convergence"]
    if conv:
        fig, ax = plt.subplots(figsize=(6, 4))
        n = [c["n_samples"] for c in conv]
        ax.plot(n, [c["auroc_entropy_roi"] for c in conv], "-o", label="AUROC (entropy, ROI)")
        ax.plot(n, [c["ece_roi"] for c in conv], "-s", label="ECE (ROI)")
        ax.plot(
            n,
            [c["prediction_change_vs_max_samples"] for c in conv],
            "-^",
            label="pixels changed vs max T",
        )
        ax.set(title="Sensitivity to number of MC samples T", xlabel="T")
        ax.legend(fontsize=8)
        fig.tight_layout()
        paths.append(out / "convergence.png")
        fig.savefig(paths[-1], dpi=110)
        plt.close(fig)
    return paths


def _corr_line(name: str, c: dict[str, float]) -> str:
    ci = f"95% CI {ff(c['ci_low'], 3)} to {ff(c['ci_high'], 3)}"
    verdict = (
        "interval includes 0 (no reliable association)"
        if not (c["ci_low"] > 0 or c["ci_high"] < 0)
        else ("positive association" if c["ci_low"] > 0 else "negative association")
    )
    return f"| {name} | {ff(c['rho'], 3)} | {ci} | {int(c['n_images'])} / {int(c.get('n_volumes', 0))} | {verdict} |"


def write_uncertainty_report(
    run: UncertaintyRun, rows: list[dict[str, Any]], figures: list[Path], repo_root: Path
) -> Path:
    s = run.summary
    plots = _plots(s, run.report_dir)
    cal = s["calibration"]
    det = s["error_detection"]
    lines = [
        f"# Uncertainty Evaluation: {run.report_dir.name}",
        "",
        f"> {RUO_NOTICE}",
        f"> Research-only data. Split: **{s['split']}** ({s['n_images']} B-scans, {s['n_volumes']} volumes); the test split stays locked.",
        "> All numbers are measured by this evaluation; no threshold in this report is approved for use.",
        "",
        "## 1. Model confidence is not clinical certainty",
        "",
        "- MC-dropout uncertainty measures how much **this model's** predictions vary when dropout is re-sampled. It reflects model (epistemic) variability and ambiguity it has learned from training labels.",
        "- It is **not** the probability that a layer boundary, a measurement, or any diagnosis is correct. A low-uncertainty region can still be wrong, especially on images unlike the training data (other devices, pathologies, artefacts).",
        "- It does not capture all sources of error (label noise, calibration of the reference standard, acquisition problems) and has not been validated clinically.",
        "- Any use for flagging must go through validation on independent data and clinical governance (ADR-0007). This report only characterises behaviour on validation data.",
        "",
        "## 2. Setup",
        "",
        "| Item | Value |",
        "|---|---|",
        f"| Checkpoint | `{s['checkpoint']}` (`{s['weights_sha256']}`) |",
        f"| Model | {s['architecture']}, dropout p={s['dropout']} (dropout layers sampled; normalisation layers frozen in eval mode) |",
        f"| Data | `{s['dataset_version']}` / split `{s['split_id']}` / `{s['split']}` |",
        f"| MC samples T | {s['n_samples']} (seed {s['seed']}); see §7 for sensitivity to T |",
        f"| Pixel populations | `all` = every labelled pixel; `roi` = reference or prediction in classes {s['foreground_classes']} (retinal bands) |",
        "| Reference | each usable grading counted separately (pixel x grading observations) |",
        "| Scores (normalised to [0,1]) | entropy / ln C; mutual information / ln C; 4 x variance of predicted-class probability; (1 - max prob)/(1 - 1/C) |",
        "",
        "## 3. Calibration",
        "",
        "| Probabilities | Population | ECE | MCE | Brier | NLL | Accuracy | Mean confidence |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for kind in ("mc", "deterministic"):
        for pop in ("all", "roi"):
            c = cal[f"{kind}_{pop}"]
            lines.append(
                f"| {'MC mean' if kind == 'mc' else 'single deterministic pass'} | {pop} | {ff(c['ece'])} | {ff(c['mce'])} | "
                f"{ff(c['brier'])} | {ff(c['nll'])} | {ff(c['accuracy'])} | {ff(c['mean_confidence'])} |"
            )
    lines += [
        "",
        f"ECE uses {len(cal['mc_all']['bins']['count'])} equal-width confidence bins. `all`-pixel figures are dominated by easy background and look better than the `roi` figures.",
        "",
        "![reliability](reliability.png)",
        "",
        "## 4. Error detection (does uncertainty point at wrong pixels?)",
        "",
        "| Score | Population | AUROC | Average precision | Error rate | AURC | Oracle AURC | E-AURC |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for score, label in SCORE_LABELS.items():
        for pop in ("all", "roi"):
            r = det[f"{score}_{pop}"]
            lines.append(
                f"| {label} | {pop} | {ff(r.get('auroc'), 3)} | {ff(r.get('average_precision'), 3)} | {ff(r.get('error_rate'))} | "
                f"{ff(r.get('aurc'), 5)} | {ff(r.get('aurc_oracle'), 5)} | {ff(r.get('e_aurc'), 5)} |"
            )
    lines += [
        "",
        "AUROC 0.5 = no better than chance; average precision should be compared with the error rate (its chance level). "
        "AURC = area under the risk-coverage curve (lower is better); E-AURC = excess over an oracle that ranks every error last. "
        "Histogram-based with 1,000 score bins.",
        "",
        "![risk coverage](risk_coverage_roc.png)",
        "",
        "### Does model uncertainty coincide with where human graders disagree?",
        "",
        "| Score | AUROC for inter-grader disagreement pixels (ROI) | Average precision | Disagreement rate |",
        "|---|---|---|---|",
    ]
    for score, label in SCORE_LABELS.items():
        r = s["inter_grader_disagreement_detection"][score]
        lines.append(
            f"| {label} | {ff(r.get('auroc'), 3)} | {ff(r.get('average_precision'), 3)} | {ff(r.get('error_rate'))} |"
        )
    lines += [
        "",
        "## 5. Image-level uncertainty vs segmentation error",
        "",
        "Spearman correlation across B-scans; 95% CI from a volume-cluster bootstrap (B-scans of one volume are not independent).",
        "",
        "| Uncertainty score vs error | rho | CI | images / volumes | Interpretation |",
        "|---|---|---|---|---|",
        *[
            _corr_line(k.replace("_vs_", " vs "), v)
            for k, v in s["image_level_correlation"].items()
        ],
        "",
        "## 6. Threshold validation (selection half -> held-out half of volumes)",
        "",
        "Thresholds are **chosen on one half of the validation volumes and measured on the other half**. They illustrate the trade-off; "
        "none is adopted. An operating point must be chosen by clinical governance on independent data.",
        "",
        "| Target coverage (selection) | Threshold (norm. entropy) | Selection: coverage / risk | Hold-out: coverage / risk kept / error rate flagged | Hold-out baseline risk |",
        "|---|---|---|---|---|",
    ]
    for t in s["threshold_validation_pixel"]:
        lines.append(
            f"| {t['target_coverage']:.2f} | {t['threshold_normalised_entropy']:.3f} | {ff(t['selection']['coverage'], 3)} / {ff(t['selection']['risk'])} | "
            f"{ff(t['holdout']['coverage'], 3)} / {ff(t['holdout']['risk'])} / {ff(t['holdout']['flagged_error_rate'])} | {ff(t['holdout_baseline_risk'])} |"
        )
    lines += [
        "",
        "| Target review fraction (images) | Threshold (retina mean entropy) | Hold-out flagged fraction | Hold-out mean (1-Dice fg): flagged / kept |",
        "|---|---|---|---|",
        *[
            f"| {r['target_review_fraction']:.2f} | {r['threshold_retina_mean_entropy']:.4f} | {ff(r['holdout_flagged_fraction'], 3)} | "
            f"{ff(r['holdout_mean_error_flagged'])} / {ff(r['holdout_mean_error_kept'])} |"
            for r in s["threshold_validation_image_review"]
        ],
        "",
        "## 7. Sensitivity to the number of MC samples",
        "",
        "| T | AUROC (entropy, ROI) | ECE (ROI) | Pixels whose prediction differs from max T |",
        "|---|---|---|---|",
        *[
            f"| {int(c['n_samples'])} | {ff(c['auroc_entropy_roi'], 3)} | {ff(c['ece_roi'])} | {ff(c['prediction_change_vs_max_samples'], 5)} |"
            for c in s["convergence"]
        ],
        "",
        *([f"![convergence]({plots[2].name})"] if len(plots) > 2 else []),
        "",
        "## 8. Outputs",
        "",
        f"- Pixel maps (prediction, mean probabilities, entropy, mutual information, variance; float16 NPZ, research-only, git-ignored): "
        f"`{(run.out_dir / 'maps').relative_to(repo_root).as_posix()}/`"
        if s["maps_saved"]
        else "- Pixel maps: not saved.",
        f"- Region-level scores per B-scan (per predicted band, retina, boundary zone, per-A-scan profile): `{(run.out_dir / 'per_image.json').relative_to(repo_root).as_posix()}`",
        f"- Visualisations ({len(figures)}; original / prediction / heatmap / overlay / side-by-side / profile; git-ignored): `{(run.out_dir / 'figures').relative_to(repo_root).as_posix()}/`",
        "- Machine-readable summary: `uncertainty_summary.json` (this folder).",
        "",
        "## 9. Limitations",
        "",
        f"- One model, one split ({s['n_volumes']} volumes); threshold transfer is measured across only two halves of these volumes.",
        "- The validation set was also used to select the checkpoint epoch.",
        "- MC dropout with a model trained at p="
        f"{s['dropout']}"
        " is one approximation of epistemic uncertainty; deep ensembles or test-time augmentation may behave differently.",
        "- Pixel observations within an image are highly correlated; pixel-level AUROC/ECE have no meaningful pixel-count-based CI.",
        "- Not evaluated: out-of-distribution data (other devices/pathologies), which is where uncertainty matters most.",
        "",
    ]
    path = run.report_dir / "report.md"
    with path.open("x", encoding="utf-8", newline="\n") as handle:
        handle.write("\n".join(lines))
    return path
