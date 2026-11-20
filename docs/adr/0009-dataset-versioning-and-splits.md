# ADR-0009: Dataset versioning via content-addressed manifests; subject-level splits

- **Status:** Accepted
- **Approved:** 2026-11-20 — approved by the project owner (recorded from chat approval; formal sign-off by named approvers still required under document control)
- **Date:** 2026-11-20
- **Deciders:** TBD (ML Lead, QA/RA)
- **Related:** FR-HIL-002, FR-MOD-001, NFR-REP-002; Risks P-15, H-02

## Context

Every model must be traceable to the exact data it was trained and evaluated on. Datasets evolve as corrections are approved. B-scans from the same subject/eye are highly correlated. Splitting at B-scan level leaks information and inflates metrics.

## Decision

1. A **dataset version** is defined by a **manifest**: a canonical JSON list of entries `{bscan/series ID, image blob hash, annotation version ID, mask blob hash, subject pseudonym, split, ontology version, licence/consent basis}`, plus dataset metadata. The **dataset version ID = SHA-256 of the canonical manifest**.
2. Manifests are immutable. They are stored as blobs, registered in the DB (Phase 2+), and logged as MLflow run artefacts.
3. **Splits are assigned at subject level** (never B-scan level), stratified where metadata allows (device, pathology), with a recorded seed. A **locked test set** is defined once per evaluation programme and only ever extended through a new, documented test-set version.
4. Phase 1 (no DB yet): manifests are generated as files under `data/manifests/` and logged to MLflow. The same format is migrated to the DB in Phase 2.
5. Licence/consent basis is carried per entry, so a dataset version can be filtered to "commercial-use permitted" entries.

## Alternatives considered

| Option | Pros | Cons | Why not chosen |
|---|---|---|---|
| DVC | Mature data versioning with git integration | Duplicates what DB + content-addressed store provide; annotations live in DB, not files | May be reconsidered for raw-dataset snapshots |
| lakeFS / Delta | Strong data lake features | Heavy for current scale | Overkill |
| Folder naming conventions (`v1/`, `v2/`) | Simple | No integrity; easy to mutate | Not acceptable |

## Consequences

- Positive: exact, verifiable lineage; leak-free evaluation; licence-aware datasets.
- Negative: in-house manifest tooling to maintain.
- Follow-up: manifest JSON schema (Phase 1); migration to DB (Phase 2).

## Regulatory / safety impact

Supports GMLP independence of training/test data and dataset documentation. Subject-level splitting prevents over-stated performance claims.
