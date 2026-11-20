# Technical Stack Document

| Field | Value |
|---|---|
| Document ID | RLS-TSD-001 |
| Version | 0.1 (Draft) |
| Status | Draft — awaiting review |
| Date | 2026-11-20 |
| Prepared by | AI-assisted draft (Claude Code) — requires human review |
| Owner | TBD (Technical Lead) |

## 1. Version policy

- **Exact versions are pinned in lockfiles** (`uv.lock`, `pnpm-lock.yaml`) when Phase 1 starts, not in this document. This document gives the selection, purpose, and constraints.
- Choose the **current stable release** of each component at the time of locking, then verify compatibility (especially PyTorch ↔ MONAI ↔ CUDA).
- Each third-party component is **SOUP** under IEC 62304 and goes into the SOUP register (`docs/quality/soup-register.md`, created in Phase 1) with version, licence, purpose, and known-anomaly review.
- Upgrades happen deliberately, through a change record, never implicitly.
- **Licence policy:** permissive licences (MIT, BSD, Apache-2.0, PSF, MPL-2.0 for unmodified use) are pre-approved. **Copyleft (GPL/AGPL/LGPL in some contexts) and non-commercial licences need explicit legal review** before adoption. This applies to datasets and pretrained weights too.

## 2. Stack overview

### 2.1 AI engine and ML

| Component | Purpose | Notes / constraints |
|---|---|---|
| **Python 3.11** | Language runtime | Required. 3.11.9 present on dev machine |
| **uv** | Env management, dependency resolution, lockfile, workspace | 0.11.21 present. Fast, reproducible lockfile; supports a custom PyTorch CUDA index (ADR-0002) |
| **PyTorch** (CUDA build) | DL framework | Global install is CPU-only and must not be used. Install the CUDA wheel variant matching the pinned release. Driver 592.82 supports CUDA ≤ 13.1 |
| **MONAI** | Medical imaging DL: `AttentionUnet`, transforms, losses, metrics, inferers | Pin a release that officially supports the pinned PyTorch. Apache-2.0 |
| **NumPy / SciPy** | Numerics | — |
| **scikit-image** | Image utilities, morphology | BSD |
| **nibabel** | NIfTI read/write (canonical volumes) | MIT |
| **pydicom** | DICOM read + de-identification support | MIT |
| **highdicom** (evaluate) | DICOM SEG creation for interoperability (later) | MIT |
| **SimpleITK** (optional) | Resampling, I/O utilities | Apache-2.0. Add only if needed |
| **oct-converter** (evaluate) | Reading some vendor OCT formats | MIT. **Legal review needed** before use of reverse-engineered vendor readers in a commercial product |
| **MLflow** | Experiment tracking, run artefacts | Pin a current release in project env / server container. Global 2.7.1 is outdated. Internal network only (Risk P-11) |
| **Pydantic v2** | Config and data schemas | Shared by engine and API |
| **Typer** | Engine CLI | — |
| **PyYAML / ruamel.yaml** | Config files | — |

### 2.2 Backend services

| Component | Purpose | Notes |
|---|---|---|
| **FastAPI** | HTTP API, OpenAPI generation | MIT |
| **Uvicorn** (+ Gunicorn in prod) | ASGI server | — |
| **SQLAlchemy 2.x** | ORM / SQL toolkit | Typed 2.0-style API |
| **Alembic** | DB migrations | Every schema change is a reviewed migration |
| **psycopg 3** | PostgreSQL driver | — |
| **PostgreSQL** (current supported major) | System of record, job queue, audit log | Docker image in dev. PostgreSQL licence (permissive) |
| **Job queue: PostgreSQL `SKIP LOCKED`** | Async inference/training jobs | No extra infrastructure in Phases 1–4 (ADR-0011). Library choice (in-house thin layer vs an existing Postgres-queue library) decided in Phase 2 |
| **Redis** | *Deferred.* Low-latency interactive channel / pub-sub / distributed rate limiting | Introduced only when an ADR-0011 trigger is met. Check Redis licence terms at adoption time (licensing changed in recent years) |
| **Object storage abstraction** | Blob storage, content-addressed | Local filesystem backend (dev). S3-compatible backend (prod). **MinIO is AGPL-3.0**, so avoid embedding/distributing it without legal review. Alternatives: cloud S3, Ceph RGW, others |
| **OIDC/JWT validation library** (e.g. Authlib; TBD) | OIDC token validation | Pick an actively maintained library in Phase 3 |
| **Keycloak** (dev/test IdP) | OIDC provider for local development | Apache-2.0. Production uses the hospital IdP where available |

### 2.3 Web application

| Component | Purpose | Notes |
|---|---|---|
| **React** | UI framework | Current stable major |
| **TypeScript** (strict mode) | Type safety | — |
| **Vite** | Build tool / dev server | — |
| **Tailwind CSS** | Styling | — |
| **TanStack Query** | Server-state fetching/caching | — |
| **React Router** | Routing | — |
| **openapi-typescript** (+ fetch client) | Generated, typed API client from OpenAPI | Keeps client and API contract in sync |
| **Canvas 2D / WebGL viewer** (in-house) | B-scan viewer with mask + uncertainty overlays and editing tools | ADR-0013. Cornerstone3D evaluated later for DICOM-heavy workflows |
| **Vitest + Testing Library** | Unit/component tests | — |
| **Playwright** | End-to-end tests | — |
| **ESLint + Prettier** | Lint/format | — |
| **pnpm** | Package manager / workspace | 12.15.0 present |

### 2.4 3D Slicer extension

| Component | Purpose | Notes |
|---|---|---|
| **3D Slicer** (current stable) | Host application | Not installed yet. Install before Phase 4 |
| **Scripted loadable module** (Python) | Extension implementation | Uses Slicer's bundled Python. **No PyTorch/MONAI inside Slicer** (ADR-0003) |
| **Extension Wizard / CMake** | Extension packaging | Build path should not contain spaces |
| **requests / urllib** | HTTP client to API | Prefer what Slicer bundles. Avoid extra pip installs into Slicer |

### 2.5 Quality, security, and DevOps tooling

| Tool | Purpose |
|---|---|
| **pytest**, pytest-cov, (hypothesis for property tests) | Python testing |
| **ruff** | Python lint + format |
| **mypy** (strict for `src/retinaseg`) | Static typing |
| **pre-commit** | Local hooks: format, lint, secret scan, large-file guard |
| **gitleaks** or **detect-secrets** | Secret scanning |
| **pip-audit** / **osv-scanner** | Dependency vulnerability scanning |
| **CycloneDX** generators (Python + JS) | SBOM per release |
| **Licence checker** (e.g. pip-licenses, license-checker for npm) | Enforce licence policy |
| **Trivy** (or equivalent) | Container image scanning |
| **Docker / Docker Compose** | Local services and production packaging. **Docker Desktop needs a paid subscription for larger companies** (Risk P-13). Alternatives: Docker Engine in WSL2, Podman, Rancher Desktop |
| **NVIDIA Container Toolkit** | GPU in containers (Linux / WSL2) |
| **CI platform** (TBD: GitHub Actions / GitLab CI / Azure DevOps) | Lint, type-check, test, SBOM, scans. GPU tests on a self-hosted GPU runner |
| **Conventional Commits** + changelog | Change traceability |

## 3. Explicitly rejected or deferred choices

| Option | Status | Reason |
|---|---|---|
| Using the global Python interpreter | Rejected | CPU-only PyTorch, conflicting packages, not reproducible |
| conda | Not chosen | uv already installed, faster, lockfile-based. conda not installed |
| MONAI Label server as the platform backbone | Not chosen (ADR-0006) | Governance, audit, and API control requirements; we reuse MONAI core and borrow DeepEdit-style click simulation instead |
| Celery + Redis from day one | Deferred (ADR-0011) | Extra moving parts and attack surface without a current need |
| MinIO bundled in product | Needs legal review | AGPL-3.0 |
| Deep ensembles for uncertainty | Deferred (ADR-0005) | 5×+ training and inference cost. Revisit with server GPUs |
| PyTorch inside 3D Slicer | Rejected (ADR-0003) | Breaks the single-engine principle; Slicer Python env conflicts; governance bypass |

## 4. Reference hardware

| Environment | Hardware | Suitability |
|---|---|---|
| Dev workstation (current) | RTX 4060 Laptop 8 GB VRAM, 16 GB RAM | Prototyping, unit/integration tests, small training runs with AMP |
| Training server (needed by Phase 2) | ≥ 1 data-centre GPU with ≥ 24 GB VRAM *(provisional sizing)* | Full training, sweeps, MC-dropout evaluation at scale |
| Inference server (production) | GPU with ≥ 16 GB VRAM *(provisional)*. CPU fallback for low-volume sites to be evaluated | Inference worker + interactive model hot in memory |

## 5. Environment setup (Phase 1, summary)

Full steps are in [08-phase-1-implementation-plan.md](08-phase-1-implementation-plan.md).

1. Create uv workspace with Python 3.11 pinned (`.python-version`).
2. Configure the PyTorch CUDA wheel index in `pyproject.toml` (uv `[[tool.uv.index]]`) so `uv sync` installs the GPU build reproducibly.
3. `uv sync --locked` → `uv run python scripts/verify_gpu.py` must pass all GPU checks (see docs/dependencies.md).
4. `docker compose -f infra/compose/dev.yml up -d` for PostgreSQL + MLflow (Phase 1 uses MLflow only. PostgreSQL arrives with the API in Phase 2).
