# ADR-0010: MLflow for experiments; application DB as governance source of truth

- **Status:** Accepted
- **Approved:** 2026-11-20 — approved by the project owner (recorded from chat approval; formal sign-off by named approvers still required under document control)
- **Date:** 2026-11-20
- **Deciders:** TBD (Technical Lead, ML Lead, QA/RA)
- **Related:** FR-MOD-001…006; Risks P-11, S-04, H-10

## Context

MLflow is part of the required stack and is good at experiment tracking (params, metrics, artefacts). Its OSS model registry has limited access control and approval semantics, and MLflow has had a history of security vulnerabilities. Model release in a medical device needs role-checked approvals, an audit trail, and per-site deployment pinning.

## Decision

1. **MLflow** (self-hosted, internal network only, PostgreSQL backend, blob-store artefacts) is used for **experiment tracking** and as a working artefact store for runs.
2. The **application database `model_versions` table is the governance source of truth**: lifecycle state, approvals, lineage, artefact hash, evaluation report, site pinning. It references the MLflow run ID.
3. On registration, the model artefact is copied into the content-addressed blob store and hashed. Serving loads only from the blob store, by hash. **MLflow is never on the serving path.**
4. Every MLflow run records: git SHA (and dirty flag), resolved config + hash, dataset version ID, lockfile hash, engine version, hardware/driver/CUDA, seeds.
5. Phase 1 (no app DB yet): MLflow run + local model manifest JSON. Migrated to the governance tables in Phase 2.

## Alternatives considered

| Option | Pros | Cons | Why not chosen |
|---|---|---|---|
| MLflow Model Registry as the governance record | Built-in | Weak RBAC/approvals; ties governance to MLflow version/security | Insufficient for regulated release control |
| Commercial MLOps platform | Features | Cost; data-residency; vendor lock-in | Not needed now |
| No MLflow | Fewer components | Required by stack; loses experiment tracking | Required |

## Consequences

- Positive: experiment ergonomics + controlled release; MLflow compromise cannot change released models.
- Negative: some duplication between MLflow and app DB.
- Follow-up: pin a current MLflow (the global 2.7.1 on the dev machine is outdated).

## Regulatory / safety impact

Risk control for H-10 and S-03 (hash-verified serving). Approval records support design-change control.
