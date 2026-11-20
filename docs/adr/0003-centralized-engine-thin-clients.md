# ADR-0003: Centralised AI engine behind an API; web and Slicer are thin clients

- **Status:** Accepted
- **Approved:** 2026-11-20 — approved by the project owner (recorded from chat approval; formal sign-off by named approvers still required under document control)
- **Date:** 2026-11-20
- **Deciders:** TBD (Technical Lead, Clinical Lead, QA/RA)
- **Related:** FR-SLC-004, FR-MOD-004/005, FR-AUD-001; Risks H-10, P-06

## Context

The product requirement is **one centralised AI engine** shared by a 3D Slicer extension and a web application. Model governance (approved versions only, hash verification, audit) must apply equally to both. 3D Slicer bundles its own Python. Installing PyTorch/CUDA/MONAI there is heavy, version-fragile, and would let users run unapproved models outside governance.

## Decision

- The engine (`retinaseg`) is a Python library imported **only** by server-side services (API, inference worker, training worker).
- Both clients reach the engine **only through the versioned HTTP API** (`/api/v1`), with the same authentication, authorisation, model-version pinning, and audit logging.
- The Slicer extension is a scripted module that uses only Slicer APIs and an HTTP client. It does not contain PyTorch or model weights.
- A future "offline/local engine" mode would require a new ADR and governance review.

## Alternatives considered

| Option | Pros | Cons | Why not chosen |
|---|---|---|---|
| Engine embedded in Slicer (local inference) + separate server for web | Works offline; uses workstation GPU | Two deployment paths; governance bypass; heavy Slicer env; version drift | Violates single-engine and governance requirements |
| Slicer talks to MONAI Label server | Existing plugin | Separate server stack with its own governance gaps (see ADR-0006) | Governance/audit integration |
| gRPC instead of REST | Efficient binary transport | Harder in browser; extra tooling | REST + OpenAPI is enough; binary data via dedicated endpoints |

## Consequences

- Positive: one governed inference path; consistent results across clients; simple Slicer extension.
- Negative: Slicer use needs network access to the server; large volume transfers need efficient endpoints (compression, chunking).
- Follow-up: define binary transfer endpoints (Phase 2); measure volume transfer times (Phase 4).

## Regulatory / safety impact

Strong risk control for H-10 (wrong model version) and for governance bypass. Software-item boundaries become clear (SAD §11). Clients are lower-risk items, apart from display-related use-error risks.
