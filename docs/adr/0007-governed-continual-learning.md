# ADR-0007: Human-in-the-loop continual learning is offline, gated, and human-approved; clinical models are locked

- **Status:** Accepted
- **Approved:** 2026-11-20 — approved by the project owner (recorded from chat approval; formal sign-off by named approvers still required under document control)
- **Date:** 2026-11-20
- **Deciders:** TBD (Technical Lead, ML Lead, Clinical Lead, QA/RA)
- **Related:** FR-HIL-001…008, FR-MOD-002/003; Risks H-03, S-05, P-07

## Context

The product must learn from expert corrections (human-in-the-loop, incremental fine-tuning, continual learning). Uncontrolled learning risks catastrophic forgetting, learning from wrong or malicious corrections, and running an unvalidated model in patient care. Regulators expect model changes in a medical device to be controlled, and some changes are notifiable.

## Decision

1. **Clinical (non-research) deployments run locked, approved model versions only.** No weight changes happen inside a deployment at runtime.
2. **Learning cycle:**
   1. Corrections are saved as annotation versions (never overwrite).
   2. Review/adjudication. Only *Approved-for-training* annotations are eligible.
   3. A new immutable dataset version is created (ADR-0009).
   4. Fine-tune from the current released model, with **replay** of earlier data (stratified sample of previous dataset versions) and optionally regularisation (e.g. EWC/LwF). The method is chosen by experiment.
   5. The result is a **Candidate** model version.
3. **Automated gates** (thresholds set per release by Clinical + ML leads and recorded):
   - performance on the **locked test set** non-inferior to the champion (per layer);
   - **forgetting** check on earlier test sets within limit;
   - calibration within limit;
   - no regression in subgroup metrics beyond limit.
4. **Human approval** by named roles (clinical + QA/RA) moves Validated → Approved. A two-person rule is proposed.
5. Sites **pin** an approved version. Rollback re-pins the previous approved version. Every step is audited.
6. "Research mode" deployments may run candidate models, clearly marked RUO.

## Alternatives considered

| Option | Pros | Cons | Why not chosen |
|---|---|---|---|
| Fully automatic online learning | Fastest improvement | Unsafe; unvalidated changes; regulatory exposure; poisoning | Rejected |
| Automatic retrain + auto-deploy if gates pass | Fast | No accountable human decision; gates can't capture everything | Rejected for clinical deployments |
| Retrain from scratch each release | Avoids forgetting dynamics | Costly; slower | Allowed as an option. Gates apply equally |

## Consequences

- Positive: improvement loop with accountability; change history supports regulatory change management.
- Negative: slower release cadence; needs reviewer capacity.
- Follow-up: RA to confirm change-notification implications and whether a pre-agreed change protocol is possible with HSA (RLS-REG-001 §13 Q3).

## Regulatory / safety impact

Primary risk control for H-03 and S-05. Defines the boundary between inference-time interaction (ADR-0006) and learning. Gate thresholds are safety-relevant configuration and need change control.
