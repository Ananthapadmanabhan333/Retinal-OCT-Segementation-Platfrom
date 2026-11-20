# ADR-0005: Uncertainty via Monte-Carlo dropout (+ optional TTA); ensembles deferred

- **Status:** Accepted
- **Approved:** 2026-11-20 — approved by the project owner (recorded from chat approval; formal sign-off by named approvers still required under document control)
- **Date:** 2026-11-20
- **Deciders:** TBD (ML Lead, Clinical Lead)
- **Related:** FR-UNC-001…005; Risk H-06; NFR-PERF-001

## Context

Users need to know where the model is unreliable so review effort goes to the right regions. Uncertainty must be computed within inference latency budgets, and its quality must be measured, not assumed.

## Decision

1. **Primary method:** MC dropout (Gal & Ghahramani, 2016). *N* stochastic forward passes with dropout active (N configurable, default ~10–20, tuned for latency vs stability). Seeds recorded for reproducibility.
2. **Optional:** test-time augmentation with lateral flip, combined with MC samples.
3. **Outputs:** mean softmax → segmentation; predictive entropy and mutual information (epistemic proxy) maps; per-layer/per-B-scan aggregates; "needs review" flag against a configurable threshold.
4. **Validation (mandatory per model version):** expected calibration error, reliability diagrams, and AUROC of pixel uncertainty for detecting segmentation errors on held-out data.
5. Uncertainty values are labelled as **relative indicators**, not probabilities of correctness, unless validated as such (FR-UNC-005).

## Alternatives considered

| Option | Pros | Cons | Why not chosen |
|---|---|---|---|
| Deep ensembles | Often better calibrated/OOD-sensitive | ×M training and inference cost; 8 GB dev GPU | Deferred; revisit with server GPUs as a benchmark |
| Softmax entropy only (single pass) | Free | Known to be over-confident | Kept as a baseline for comparison |
| Evidential / Bayesian layers | Single-pass uncertainty | Less mature; tuning-sensitive | Possible research later |
| Conformal prediction | Statistical coverage guarantees | Needs calibration set design per site | Candidate addition at P6–P7 |

## Consequences

- Positive: cheap to add to Attention U-Net; standard and explainable.
- Negative: N× inference cost (mitigated by batching MC samples); MC dropout can under-estimate uncertainty out of distribution.
- Follow-up: measure latency for N ∈ {5, 10, 20} on reference hardware.

## Regulatory / safety impact

Uncertainty flags are a risk control for H-01/H-05. Miscalibration is itself a hazard (H-06), so validation is mandatory per release. Claims about uncertainty must be supported by evaluation evidence.
