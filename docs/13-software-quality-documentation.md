# Software Quality Documentation (IEC 62304-oriented)

| Field | Value |
|---|---|
| Document ID | RLS-SQD-001 |
| Version | 0.1 (Draft) |
| Status | Draft — to become the Software Development Plan, SOUP register and verification summary once a QMS exists |
| Date | 2026-11-21 |
| Prepared by | AI-assisted draft (Claude Code) |
| Related | RLS-REG-001 §7, RLS-RCA-001 §3.3, RLS-SAD-001, RLS-SEC-001 |

> This document records how the software is built and verified today. It does not claim
> conformity with IEC 62304; it lists what exists and what is missing.

## 1. Software system and items

| Item | Path | Function | Provisional class |
|---|---|---|---|
| SI-1 AI engine | `src/retinaseg` | Data pipeline, training, uncertainty, continual learning, gates | B **[RA]** |
| SI-2 Platform backend | `services/api` | Accounts, RBAC, storage, inference, review, governance, audit, operations | B **[RA]** |
| SI-3 3D Slicer extension | `interfaces/slicer_extension` | Expert correction client | B **[RA]** |
| SI-4 Web application | `interfaces/web_app` | Viewer, correction, review, administration | B **[RA]** |
| SI-5 Database schema | `services/api/.../migrations` | Records, append-only triggers | B **[RA]** |

## 2. Development process (as practised)

- **Planning and decisions:** phase plan (RLS-P1-001), ADRs for every significant decision;
  major architectural changes are made only after the owner's approval (ADR-0018…0020 and the
  encryption-at-rest decision of 2026-11-21 were approved in this way).
- **Requirements:** PRD FR/NFR identifiers; ADRs state the rules implemented.
- **Coding standards:** Python 3.11, `ruff` (lint + format, security rules `S`), `mypy --strict`
  for the engine and backend; TypeScript strict mode; no shell in subprocesses; ORM-only SQL.
- **Verification:** automated tests on every change (§5); integration tests against a dedicated
  PostgreSQL **test** database; 3D Slicer functional tests in the real application.
- **Data in testing:** synthetic phantoms and untrained models for software tests; public
  de-identified OCT5k data for model research; **no identifiable patient data**.
- **Secrets:** `detect-secrets` pre-commit hook; git-ignored `.env` and data.
- **Reproducibility:** `uv` and `pnpm` lockfiles; dataset, split, model and correction-set
  versions are content hashes; checkpoints carry config hash, git commit and lineage.

## 3. Configuration management

| Item | How it is identified |
|---|---|
| Source | git (branch `feat/unet-baseline`; 5 commits; **substantial uncommitted work** — commit at the next review point) |
| Dependencies | `uv.lock`, `interfaces/web_app/pnpm-lock.yaml` (minimum release age 14 days) |
| Database schema | Alembic revisions 0001 (frozen original) → 0002 → 0003 |
| Datasets / splits | `oct5k@333023d671fd`, split `1452ba0402a2` |
| Models | SHA-256 of weights; registry with lifecycle events |
| Configs and policies | YAML files, hashed into run records (protocol hash, gate-policy hash) |

## 4. SOUP register (main components)

Versions from the lockfiles on 2026-11-21. "Risk notes" are what the integration must
guard against. Each entry still needs a documented anomaly-list review **[gap]**.

| SOUP | Version | Use | Risk notes / controls |
|---|---|---|---|
| Python | 3.11.9 | Runtime | Security patches |
| PyTorch (CUDA 13.0 build) | 2.14.1 | Training, inference | Non-determinism controlled by seeds/deterministic flags; `weights_only=True` loading |
| MONAI | 1.6.1 | Medical imaging utilities | — |
| NumPy / SciPy | 2.4.6 / 1.17.1 | Numerics | — |
| SimpleITK | 2.5.7 | Image file parsing (NRRD, NIfTI) | Untrusted input: header-first size budget; pixel-type allow-list |
| Pillow | 13.0.0 | PNG decoding of label edits | Size checked before decoding; decompression-bomb error handled |
| OpenCV (headless) | 5.0.0.93 | Preprocessing, duplicate detection | — |
| FastAPI / Starlette / Uvicorn | 0.162.0 / 1.10.0 / 0.54.0 | HTTP API, TLS listener | Security headers; no server header |
| Pydantic | 2.14.3 | Validation | `extra="forbid"` models |
| SQLAlchemy / Alembic / psycopg | 2.1.8 / 1.20.1 / 3.3.8 | Database access, migrations | Bound parameters only |
| PostgreSQL | 17.11 | Database | Localhost; SCRAM; append-only triggers |
| cryptography | 50.0.2 | AES-GCM, Fernet | Standard primitives only |
| argon2-cffi | 25.1.0 | Password hashing | Library defaults (Argon2id) |
| pyotp | 2.10.0 | TOTP | Replay protection added on top |
| MLflow | 3.18.0 | Experiment tracking (local) | History of CVEs: local only, never exposed |
| PyYAML | 6.0.3 | Config files | `safe_load` only |
| React / React Router / TanStack Query | 19.3 / 8.5 / 5.107 | Web UI | Escaping by default |
| zod | 4.6 | Response validation | — |
| marked + DOMPurify | 18.1 / 3.4 | Report rendering | Output sanitised |
| Vite / TypeScript / Tailwind | 8.3 / 7.0 / 4.3 | Build tooling | Not shipped at runtime |
| 3D Slicer | 5.12.4 | Host application for SI-3 | Client uses stdlib + numpy only |

## 5. Verification summary (2026-11-21)

| Suite | Tests | Result |
|---|---|---|
| Python (unit + integration, run with the GPU hidden) | 360 | pass |
| Web app (vitest) | 21 | pass |
| 3D Slicer functional tests (Slicer 5.12.4) | 5 | pass |
| Static analysis | ruff, ruff format, mypy (strict), TypeScript `tsc -b` | clean |
| Secret scanning | detect-secrets on all changed files | clean |
| Dependency audit | `pnpm audit --prod`: no known vulnerabilities; Python: **not run** (tool missing) | partial |

### Security requirements → verification

| Control | Verified by |
|---|---|
| Encryption at rest, tamper detection, key rotation | `tests/unit/test_security_controls.py` |
| Unsafe configuration refused (no key, remote without TLS, remote DB without verify-full) | `test_security_controls.py` |
| Stored files encrypted, downloads exact | `tests/integration/test_operations_security.py` |
| Backup signed, tamper-evident; verified restore | `test_operations_security.py` + restore drill (RLS-OPS-001 §3.4) |
| Retention: report only, transient purge | `test_operations_security.py` |
| MFA brute force, session rotation, rate limiting, token scope and revocation, CSRF/denial audit, decode budgets, job environment | `tests/integration/test_auth_hardening.py` |
| RBAC, CSRF, cookie flags, lockout, path traversal, append-only triggers, audit chain | `tests/integration/test_platform_api.py` |
| Two-person rules, ground truth, history preservation | `test_hitl_annotation.py`, `test_model_governance.py` |
| Slicer client transport rules | `tests/unit/test_slicer_lib.py` |

## 6. Gaps to close before design verification can be claimed

1. Controlled Software Development Plan, software requirements specification, traceability
   matrix (requirements ↔ risks ↔ tests).
2. Code coverage measurement and a coverage target per item class.
3. SOUP anomaly reviews; SBOM generation (CycloneDX or SPDX) per release.
4. Release procedure: tagged baselines, release notes, known-anomaly list.
5. Problem-resolution and maintenance procedures with a tracker.
6. Independent code review (human) for each change; the AI-assisted review in RLS-SRR-001 does
   not replace it.
7. Continuous integration on a clean Linux runner reproducing the Windows results.
