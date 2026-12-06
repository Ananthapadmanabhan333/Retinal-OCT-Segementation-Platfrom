# ADR-0018: Web platform: PostgreSQL backend, local accounts with RBAC, GPU job runner, React web application

- **Status:** Accepted
- **Approved:** 2026-11-21. The project owner chose: native PostgreSQL (winget), "Local accounts, IdP-ready", "Real job runner", and "Evolve services/api".
- **Date:** 2026-11-21
- **Deciders:** Project owner
- **Supersedes:** the SQLite / static-API-key / self-declared-user parts of ADR-0017
- **Related:** ADR-0003 (thin clients), ADR-0007 (governance), ADR-0008 (storage), ADR-0011 (jobs), ADR-0012 (security), ADR-0017

## Context

The owner asked for a standalone enterprise web application covering authentication, OCT upload and workspace, segmentation, uncertainty, annotation, dataset, model, training, experiment, user, audit and settings management. It must have a FastAPI backend and PostgreSQL. The ADR-0017 slice (SQLite, one shared API key, self-declared users) cannot support user management, authorisation or governance-grade review.

## Decision

1. **One backend:** `services/api` (`rls_api`) becomes the platform backend. The `/api/v1` contract of ADR-0017 is kept (uploads, images, predictions, annotations, review, audit) and extended. The Slicer extension keeps working and authenticates with **per-user API tokens**.
2. **PostgreSQL 17** (native Windows service on the reference machine, `listen_addresses = localhost`, SCRAM auth, application role `rls_app` without superuser or create rights). Access goes through SQLAlchemy 2 (psycopg 3), and the schema through Alembic migrations. Database triggers make the records below append-only: audit log, images, predictions, annotations, annotation events. The audit log stays hash-chained. The SQLite mode is retired.
3. **Authentication (local, IdP-ready):**
   - Argon2id password hashes, password policy (≥ 12 characters, not the user name, not a common password), and lockout after repeated failures.
   - Server-side sessions: a random token in an `HttpOnly; SameSite=Strict` cookie, stored only as a SHA-256 hash, with idle and absolute timeouts. Each session has a CSRF token, which mutating requests must send in a header.
   - TOTP MFA, which is mandatory for administrators. The TOTP secret is encrypted at rest.
   - Per-user API tokens (hash stored, shown once) for the Slicer extension.
   - An authentication interface, so OIDC (ADR-0012) can replace local passwords later without changing authorisation.
4. **Authorisation (RBAC)** by permissions, never by role names in endpoints. Roles: `admin`, `reviewer` (clinical reviewer: approves corrections), `annotator`, `ml_engineer`, `auditor`, `viewer`. Approval still needs a person different from the author (two-person rule), now with authenticated identities.
5. **Jobs:** training, comparison and uncertainty evaluation run as **jobs** stored in PostgreSQL. A separate worker process (`rls-api worker`) claims jobs (`FOR UPDATE SKIP LOCKED`) and runs the existing `retinaseg` CLI as a subprocess, one at a time. It waits while another process uses the GPU, records logs and progress, and supports cancellation. Only configuration files inside `configs/` that pass schema validation can be submitted. Inference stays synchronous in the API (single model lock) for now.
6. **Model registry:** checkpoints are registered after verifying their weight hash. Exactly one model is *active for research inference*. Activation and retirement are audited. Every prediction records model id, version and weights hash.
7. **Images in the browser:** the server renders B-scans to PNG on request (8-bit, percentile window, per-B-scan). It also renders label maps (raw band values) and uncertainty maps (8-bit quantised 0..1) as PNG. The browser colours them. Corrections made in the browser are sent per edited B-scan. The server composes them with the parent label volume into a new, geometry-preserving annotation version. DICOM uploads are refused until a de-identification pipeline exists. Original file names are not stored (they may contain identifiers).
8. **Web application** `interfaces/web_app`: React + TypeScript + Vite + Tailwind CSS, served same-origin behind the API in development (Vite proxy). API responses are validated with zod. npm packages follow the dependency settling policy (`minimumReleaseAge` 14 days).

## Consequences

- Positive: authenticated, role-based, audited workflows. Approvals are attributable to authenticated users. Training is reproducible from validated configs, through a single code path.
- Negative: local password accounts are an interim step before OIDC. Synchronous inference blocks one API worker thread per request. The job runner is single-node and single-GPU.
- The development database and secrets are machine-local (`.env`, `%APPDATA%\postgresql\pgpass.conf`), never committed.

## Regulatory / safety impact

Research use only. This does **not** claim conformity with ADR-0012, PDPA or any medical-device standard. Identifiable patient data must not be uploaded. The UI and API state that uncertainty is model uncertainty, not clinical certainty. No uncertainty threshold is enforced or recommended.

## Implementation notes (2026-11-21)

Recorded after implementation. They refine the decision and do not change it.

- The schema is created by Alembic revision `0001`, which also installs the append-only
  triggers (`UPDATE`, `DELETE`, `TRUNCATE`). A test fails if models and migrated schema drift.
  Later changes must be explicit migrations.
- The audit hash is computed over UTC timestamps. PostgreSQL returns timestamps in the server's
  time zone (IST on the reference machine). Hashing the returned value as-is would break
  verification. A test covers it.
- MFA setup is idempotent: a repeated setup call returns the same pending secret, so the key a
  user scans is always the one that is verified.
- B-scans with no predicted retina report `null` uncertainty statistics. NaN is not valid JSON
  and is rejected by PostgreSQL JSONB.
- CPU inference leaves two cores free for request handling.
- Physical units are shown only for a verified calibration. OCT5k files carry no pixel
  spacing, so the interface reports pixels.
- The Slicer extension now authenticates with personal API tokens. The identity comes from
  `GET /auth/me`, not from the client.
- Verified on 2026-11-21:
  - 12 platform API tests and 5 Slicer-client tests against PostgreSQL.
  - 5 of 5 Slicer functional tests in 3D Slicer 5.12.4.
  - 18 frontend unit and component tests.
  - A manual browser walk-through with the trained baseline model on an OCT5k validation
    volume.
