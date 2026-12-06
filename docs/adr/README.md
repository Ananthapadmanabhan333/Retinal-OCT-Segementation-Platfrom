# Architecture Decision Records

Architecture decisions are recorded using a lightweight [MADR](https://adr.github.io/madr/)-style format ([template.md](template.md)). See ADR-0001.

**Status values:** `Proposed` → `Accepted` | `Rejected`. Later: `Deprecated` or `Superseded by ADR-NNNN`. An accepted ADR is never edited to change its decision. A new ADR supersedes it instead.

> All ADRs below were **Accepted** on 2026-11-20 by the project owner (chat approval). Formal sign-off by named approvers is still required once document control is in place.

| ADR | Title | Status | Approval priority |
|---|---|---|---|
| [0001](0001-record-architecture-decisions.md) | Record architecture decisions | Accepted | Low (process) |
| [0002](0002-monorepo-and-tooling.md) | Monorepo with uv (Python) and pnpm (JS) workspaces | Accepted (layout superseded by 0015) | Medium |
| [0003](0003-centralized-engine-thin-clients.md) | Centralised AI engine behind an API; web and Slicer are thin clients | Accepted | **High** |
| [0004](0004-attention-unet-baseline.md) | 2D Attention U-Net (MONAI) baseline with canonical layer ontology | Accepted | **High** |
| [0005](0005-uncertainty-mc-dropout.md) | Uncertainty via Monte-Carlo dropout (+ optional TTA); ensembles deferred | Accepted | Medium |
| [0006](0006-interactive-guidance-channels.md) | Interactive refinement via click-guidance channels; MONAI Label not used as backbone | Accepted | **High** |
| [0007](0007-governed-continual-learning.md) | Human-in-the-loop continual learning is offline, gated, and human-approved; clinical models are locked | Accepted | **High** |
| [0008](0008-data-storage.md) | PostgreSQL metadata + content-addressed immutable blob storage; NIfTI canonical volumes | Accepted | **High** |
| [0009](0009-dataset-versioning-and-splits.md) | Dataset versioning via content-addressed manifests; subject-level splits | Accepted | Medium |
| [0010](0010-model-registry-mlflow-plus-governance.md) | MLflow for experiments; application DB as governance source of truth | Accepted | Medium |
| [0011](0011-postgres-job-queue-redis-deferred.md) | PostgreSQL-backed job queue; Redis deferred until justified | Accepted | Medium |
| [0012](0012-auth-rbac-audit.md) | OIDC + RBAC; append-only hash-chained audit log | Accepted | Medium |
| [0013](0013-web-frontend.md) | React + TypeScript + Vite + Tailwind with in-house canvas B-scan viewer | Accepted | Medium |
| [0014](0014-deployment-topology.md) | Containerised deployment; on-premises first, Singapore-region cloud option; Linux production | Accepted | Medium |
| [0015](0015-repository-layout-revision.md) | Repository layout revision: single-package root with src/retinaseg; interfaces/ for clients | Accepted | Medium |
| [0016](0016-modular-inhouse-architectures.md) | Modular in-house U-Net / Attention U-Net from shared blocks (controlled attention comparison) | Accepted | Medium |
| [0017](0017-development-backend-slice.md) | Development backend slice (SQLite, local blobs, API key, localhost) for the Slicer extension | Accepted (partly superseded by 0018) | **High** |
| [0018](0018-web-platform-backend.md) | Web platform: PostgreSQL, local accounts + RBAC (IdP-ready), GPU job runner, React web app | Accepted | **High** |
| [0019](0019-human-in-the-loop-annotation.md) | Human-in-the-loop annotation: ground truth = latest approved version, review regions, quality checks, learning queue | Accepted | **High** |
| [0020](0020-controlled-continual-learning.md) | Controlled continual learning: champion–challenger lifecycle, gates, approval, rollback, pre-registered study | Accepted | **High** |
| [0021](0021-mlops-deployment-architecture.md) | MLOps and deployment: containers, GPU inference service, monitoring, error tracking, backup, rollback | Accepted | **High** |
