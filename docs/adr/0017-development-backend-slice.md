# ADR-0017: Development backend slice for the 3D Slicer extension

- **Status:** Accepted
- **Approved:** 2026-11-21 — chosen by the project owner ("Minimal backend slice")
- **Date:** 2026-11-21
- **Deciders:** Project owner
- **Related:** ADR-0003 (thin clients), ADR-0007, ADR-0008, ADR-0011, ADR-0012; FR-SLC-001…004, FR-ANN-006…008, FR-AUD-001

## Context

The 3D Slicer extension must talk to the centralised FastAPI backend (ADR-0003). The full Phase 2 backend (PostgreSQL, S3-compatible object store, job queue, OIDC login, audit) does not exist yet. The owner chose to build a minimal backend slice now, so the extension can be developed and tested end to end.

## Decision

1. Package `rls_api` in `services/api/` (software item SI-2). FastAPI, versioned under `/api/v1`. It imports the `retinaseg` engine; clients never do.
2. The **API contract follows the ADRs** so Phase 2 can replace the internals without changing clients:
   - chunked, resumable, SHA-256-verified uploads;
   - images are stored content-addressed and create-only;
   - predictions carry model version, weights hash and metadata;
   - annotations are immutable versions with a parent link;
   - review states are recorded as events (draft → submitted → approved). Approval requires a different person from the author;
   - append-only, hash-chained audit log.
3. **Development-only substitutions** (each must be replaced before any non-local use):

   | ADR target | Dev slice | Risk accepted for dev |
   |---|---|---|
   | PostgreSQL (ADR-0008) | SQLite (stdlib), WAL mode, update/delete-blocking triggers on audit | Single process, single machine |
   | Object store (ADR-0008) | Local content-addressed files under `data/api/` (git-ignored) | Local disk only |
   | Job queue (ADR-0011) | Synchronous inference inside the request | Long requests; one at a time |
   | OIDC + RBAC (ADR-0012) | Static API key from the environment; user name **self-declared** in a header | **No real authentication of persons**; approval identity is not verified |
   | Network exposure | Binds to `127.0.0.1` only; refuses other hosts unless explicitly overridden | Localhost only |

4. Slicer exchanges volumes as **NRRD** (geometry preserved: spacing, origin, direction). Outputs are written with the uploaded image's exact geometry. Slicer labelmaps use **value = band + 1, 0 = unlabelled**, so erasing in Slicer never silently becomes "vitreous" (band 0).

## Consequences

- Positive: an end-to-end workflow (load → upload → infer → inspect → correct → submit → approve) exists and is tested now; the API is stable for Phase 2.
- Negative: approval identity is not authenticated, so approvals in the dev slice are **not** governance-grade records (ADR-0007). The UI and API responses say so.

## Regulatory / safety impact

Research-only. The dev slice must not process identifiable patient data outside the researcher's own machine. It does not meet ADR-0012 security requirements. It does preserve data integrity (hashes), never-overwrite and audit semantics.

## Implementation notes (2026-11-21)

Recorded after implementation. They refine the decision and do not change it.

- **Upload format is declared by the client** (`format` in `POST /uploads`: `nrrd`, `nii`, `nii.gz`, `mha`, `tif`, `tiff`, `png`). The server gives the stored blob that extension when reading it, instead of guessing from magic bytes. An unreadable file is rejected with 422.
- **Device switch** `RLS_API_DEVICE` (`auto`/`cpu`/`cuda`), so tests and demos can run on CPU while the GPU trains.
- **Untrained test model** for software testing: `rls_api.devtools.make_untrained_checkpoint` (random weights; manifest `dataset_version = "none@untrained-test-model"`; the Slicer module flags it). It is never used for any performance statement.
- The client library in Slicer is **stdlib + numpy only**. The Slicer Python (3.12.10 in Slicer 5.12.4) is separate from the backend environment (Python 3.11).
- Verified: `tests/integration/test_api_slice.py` (live server; later replaced by `tests/integration/test_platform_api.py` when the slice grew into the platform API, and the modules `db.py`, `store.py`, `inference.py`, `volumes.py` moved into the `db/` and `services/` packages) and the Slicer functional tests (`interfaces/slicer_extension/scripts/run_slicer_tests.py`, 5/5 pass in Slicer 5.12.4 on 2026-11-21).
