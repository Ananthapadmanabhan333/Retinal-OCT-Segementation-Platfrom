# DICNN — Dynamic Interactive CNN

**AI-Powered Retinal Layer Segmentation Platform for Optical Coherence Tomography (OCT)**

[![React](https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=white)](https://react.dev/)
[![TypeScript](https://img.shields.io/badge/TypeScript-5.x-3178C6?logo=typescript&logoColor=white)](https://www.typescriptlang.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-Backend-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![PyTorch](https://img.shields.io/badge/PyTorch-MONAI-EE4C2C?logo=pytorch&logoColor=white)](https://pytorch.org/)
[![Vercel](https://img.shields.io/badge/Live%20Demo-Vercel-7028E8?logo=vercel&logoColor=white)](https://retinal-oct-segmentation-platform.vercel.app)

> **RESEARCH USE ONLY — NOT FOR CLINICAL USE.**
> This software has no regulatory clearance, registration, or certification. It must not be used for diagnosis or treatment decisions. Uncertainty maps quantify model prediction disagreement (Monte Carlo Dropout), not clinical certainty. See [docs/07-regulatory-considerations.md](docs/07-regulatory-considerations.md).

---

## Live Deployment

- **Live Web Application (Vercel)**: https://retinal-oct-segmentation-platform.vercel.app
- **Source Repository**: https://github.com/Ananthapadmanabhan333/Retinal-OCT-Segementation-Platfrom
- **Demo Preview Login**:
  - **Email / Username**: `demo@dicnn.ai` (or `demo`)
  - **Password**: `DICNN-Demo-2026`

> **Note on Hosted Frontend**: The Vercel deployment serves the full 12-screen React + TypeScript DICNN frontend (`interfaces/web_app`) with an isolated, explicitly labelled **Demo Preview Mode** for instant walkthroughs. To connect the hosted UI to a deployed FastAPI instance, configure `VITE_API_URL` in Vercel Project Environment Variables pointing to your FastAPI server (defaults to same-origin `/api/v1` for local Vite dev proxy and Docker Compose).

---

## Platform Overview

DICNN is an end-to-end research platform for **automated retinal layer segmentation in OCT B-scan volumes**, combining deep learning segmentation, epistemic uncertainty quantification, human-in-the-loop expert annotation, controlled continual learning, and enterprise governance.

### Core Capabilities

| Layer | Directory | Highlights |
|---|---|---|
| **Web Application (12-Screen UI)** | [`interfaces/web_app`](interfaces/web_app/README.md) | React 19, TypeScript, Vite, Tailwind CSS v4, Framer Motion, Recharts, TanStack Query, Zustand, React Hook Form + Zod, HTML5 Canvas bit-exact OCT viewer. |
| **AI & Continual Learning Engine** | [`src/retinaseg`](src/retinaseg) | MONAI U-Net baseline (`0.9313` foreground validation Dice on research split), in-house U-Net & Attention U-Net (ADR-0016), MC-Dropout uncertainty, experience replay & validation gates (ADR-0020). |
| **FastAPI Platform Backend** | [`services/api`](services/api/README.md) | FastAPI + PostgreSQL, cookie/CSRF sessions, TOTP MFA, RBAC, append-only hash-chained audit logs, AES-GCM encryption at rest, signed backups, HITL annotation review, learning queue, champion–challenger model lifecycle, Prometheus metrics. |
| **3D Slicer Extension** | [`interfaces/slicer_extension`](interfaces/slicer_extension/README.md) | Desktop 3D Slicer 5.12.4 client authenticated via personal access tokens. |
| **Container & Observability Stack** | [`deploy`](deploy/README.md) | Dockerfiles, Nginx TLS reverse proxy with strict CSP/security headers, PostgreSQL TLS roles, Prometheus alerts, and Grafana dashboards. |

---

## 12-Screen Web Interface Architecture

The DICNN web interface (`interfaces/web_app`) implements a cohesive enterprise medical AI workspace across 12 dedicated workflows:

1. **Login & Onboarding (`/login`)** — Deep-navy retinal-wave hero, React Hook Form + Zod authentication, show/hide password, remember me, TOTP MFA verification, QR MFA enrollment, mandatory temporary-password replacement, and SSO status dialog.
2. **Dashboard (`/`)** — Real-time KPI cards (`Total OCT Scans`, `Segmented (24h)`, `Approved Annotations`, `Model Versions`), Recharts validation Dice/IoU trajectories from live experiments, active champion radial gauge, audited recent activity feed, live B-scan thumbnails, and GPU/worker status.
3. **OCT Workspace — Segmentation (`/workspace`, `/images/:imageId`)** — Centerpiece HTML5 Canvas viewer with cursor-centered zoom, pan, contrast/brightness controls, calibrated/pixel scale bar, interactive B-scan uncertainty spine, dynamic layer toggles driven by the model's `label_mapping`, and validation performance readout.
4. **Uncertainty Visualization (`/images/:imageId/uncertainty`)** — Perceptually uniform Magma/Viridis MC-Dropout uncertainty heatmaps (`Predictive Entropy` and `Mutual Information`), vertical High–Low color legend, adjustable threshold slider with live high-uncertainty pixel coverage, clickable anatomical & top-uncertainty review regions with auto-zoom, and retinal entropy histogram.
5. **Annotation Editor (`/images/:imageId/annotate`)** — Interactive pixel-exact editing suite: `Boundary Edit` (drag between adjacent layers), `Add Point` / `Delete Point` (control-point polyline curve fitting), `Smooth Selected Boundary`, `Paint Layer`, `Erase`, `Undo` / `Redo` (`Ctrl+Z` / `Ctrl+Shift+Z`), `Reset`, draft versioning, automated QC warnings, two-person review submission, and revision history.
6. **Comparison — Before & After (`/images/:imageId?tab=comparison`)** — Synchronized side-by-side `AI Prediction` vs `Expert Corrected` OCT viewers, full-width `Difference (XOR)` map, per-B-scan Dice & IoU agreement, changed pixel volume counts, layer-wise Dice table, and per-boundary mean/max pixel displacement.
7. **Dataset Management (`/datasets`, `/upload`)** — Overview KPI cards, searchable dataset registry, resumable SHA-256-verified OCT volume upload (`NRRD`, `NIfTI`, `MHA`, `TIFF`, `PNG`), patient-level split breakdown, diagnosis groups, licensing metadata, and index hash integrity verification.
8. **Model Management (`/models`)** — Champion, Candidate, and Archived registry cards with validation Dice/IoU, validation gate reports, Champion–Challenger comparison tables, training lineage, and strict manual two-person Approve / Reject / Activate / Rollback / Retire governance (candidates never auto-deploy).
9. **Training & Experiments (`/training`, `/experiments`)** — Unified Experiments, Training Jobs, and Reports workspace with Recharts Validation Dice/IoU & Train/Val Loss curves, GPU utilization telemetry, job queue cancellation, validated config launcher, and live terminal training log stream.
10. **Incremental Learning Pipeline (`/learning-queue`, `/pipeline`)** — 8-stage visual workflow stepper (Annotation Collection → Validation → Dataset Curation → Candidate Training → Evaluation → Champion–Challenger Comparison → Human Approval → Controlled Deployment), replay buffer telemetry, catastrophic-forgetting gate status, manifest export, and queue withdrawal.
11. **Audit Logs & User Management (`/audit`, `/users`)** — Filterable append-only audit trail with cryptographic `Verify Hash Chain`, CSV export, and JSON payload inspector; RBAC user directory (`Administrator`, `Clinician`, `Annotator`, `Researcher / ML`, `Auditor`, `Viewer`) with invite/provisioning, role editing, MFA/password reset, session revocation, and non-destructive deactivation.
12. **Settings & System Configuration (`/settings`, `/operations`)** — 3-column configuration hub (`General`, `Security & Access`, `Data & Storage`, `Model Governance`, `Integrations & Tokens`, `System Health`) paired with a live System Health rail monitoring Inference, Training Worker, Database, Storage Encryption, and GPU Compute.

---

## Repository Structure

```text
.
├── configs/                # Validated YAML experiment, continual-learning, and governance configs
├── data/                   # Local OCT datasets and splits (git-ignored)
├── deploy/                 # Docker Compose, Nginx TLS/CSP, Postgres TLS, Prometheus & Grafana
├── docs/                   # Architecture, ADRs (0001–0021), security, threat model, regulatory docs
├── interfaces/
│   ├── web_app/            # DICNN React 19 + TypeScript + Vite + Tailwind v4 frontend (Vercel)
│   └── slicer_extension/   # 3D Slicer 5.12.4 OCT segmentation extension
├── reports/                # Environment audit and experiment reports
├── scripts/                # GPU verification, environment audit, lockfile requirement exports
├── services/
│   └── api/                # FastAPI research platform backend, Alembic migrations, GPU worker
├── src/
│   └── retinaseg/          # PyTorch/MONAI AI engine, uncertainty & continual-learning modules
└── tests/                  # Unit, integration, GPU, security, and deployment tests
```

---

## Quickstart

### 1. Frontend Development (`interfaces/web_app`)

Requires **Node.js 20+** and **pnpm 10+**.

```bash
cd interfaces/web_app
pnpm install
pnpm dev
```

The Vite dev server runs at `http://127.0.0.1:5173` and proxies `/api/*` to `http://127.0.0.1:8765` (override via `RLS_API_URL`).

```bash
# Typecheck, unit tests, and production bundle
pnpm typecheck
pnpm test
pnpm build
```

### 2. Python AI Engine & FastAPI Backend

Requires **Python 3.11**, **[uv](https://docs.astral.sh/uv/)**, and an **NVIDIA CUDA GPU** (compute capability ≥ 7.5) for training/GPU inference.

```bash
# Install locked Python environment
uv sync --locked

# Copy local environment template
cp .env.example .env

# Verify GPU & test suite
uv run python scripts/verify_gpu.py
uv run pytest
```

Alternatively, install via `pip` with hash verification (PyTorch CUDA index first):

```bash
pip install --require-hashes --no-deps -r requirements-torch.txt
pip install --require-hashes -r requirements.txt -r requirements-dev.txt
pip install --no-deps -e .
```

See [services/api/README.md](services/api/README.md) and [deploy/README.md](deploy/README.md) for PostgreSQL setup, Alembic migrations, starting the FastAPI server + GPU worker, and full Docker Compose deployment.

---

## Authentication & Login Credentials

### Live Demo Preview (Vercel)

To interactively explore all 12 DICNN screens on the hosted Vercel preview (https://retinal-oct-segmentation-platform.vercel.app/login) without running a local PostgreSQL/FastAPI server, sign in with the explicitly labelled **Demo Preview** credentials (uses isolated synthetic OCT B-scans and illustrative sample data; never used when connected to a real backend):

| Field | Value |
|---|---|
| **Email / Username** | `demo@dicnn.ai` (or `demo`) |
| **Password** | `DICNN-Demo-2026` |
| **Roles Enabled** | Administrator, Clinician, Annotator, Researcher / ML, Auditor |

---

### Production & Local FastAPI Backend Accounts

By security design, **no hardcoded or default passwords exist in the FastAPI backend**. Passwords are hashed with Argon2id (minimum 12 characters, lockout after 5 failed attempts), and new accounts must replace their temporary password on first sign-in (with mandatory TOTP MFA enrollment for administrators).

### Option A — Seed Local Development Accounts (All 5 Roles)

After running database migrations (`uv run --frozen rls-api migrate`), run the development seeder on an empty database:

```bash
uv run --frozen python services/api/scripts/seed_dev_users.py
```

This creates one account per role and writes their randomly generated temporary passwords to the git-ignored file `data/api/dev-credentials.txt`:

| Username | Display Name | Role | Primary Permissions |
|---|---|---|---|
| `admin.dev` | Admin (dev) | `admin` | Full system settings, user & role management, audit logs (MFA required on first sign-in) |
| `annotator.dev` | Annette Annotator (dev) | `annotator` | Upload OCT volumes, run segmentation, edit boundaries, save/submit draft annotations |
| `reviewer.dev` | Dr Rhea Reviewer (dev) | `reviewer` | Second-person review & approval of expert corrections and challenger models |
| `mleng.dev` | Mo ML Engineer (dev) | `ml_engineer` | Register datasets & models, launch training/gate/learning jobs, activate or roll back champions |
| `auditor.dev` | Aud Itor (dev) | `auditor` | Read-only access to the cryptographic audit trail, hash-chain verification, and CSV export |

### Option B — Provision an Administrator Manually

```bash
uv run --frozen rls-api migrate
uv run --frozen rls-api create-admin --username admin --display-name "Administrator"
```

Enter a temporary password (≥ 12 characters) when prompted. On first login at `/login`:
1. Sign in with `admin` and your temporary password.
2. Choose a permanent password.
3. Scan the TOTP QR code with an authenticator app and enter the 6-digit verification code.

Once signed in, administrators can invite additional users and issue temporary credentials directly from **User Management (`/users`)**.

> **Vercel Hosted Preview Note**: The live deployment at https://retinal-oct-segmentation-platform.vercel.app hosts the static React/Vite frontend only. To authenticate on the Vercel deployment, deploy the FastAPI backend (`services/api`) and set `VITE_API_URL` in the Vercel project environment variables to your backend URL.

---

## Governance, Security & Data Policy

- **No Automatic Model Deployment**: Candidate models produced by training or incremental learning can only become active after passing non-regression validation gates, receiving second-person human approval, and explicit champion activation. Rollback to any previously approved champion is supported.
- **No Fabricated Clinical Metrics**: All dashboard and workspace metrics are populated strictly from FastAPI responses. Missing metrics or unavailable endpoints render explicit unavailable states.
- **Cryptographic Audit Trail**: Every authentication, upload, segmentation, annotation decision, and policy update is written to an append-only hash-chained audit table verifiable from the UI (`/audit`).
- **Repository Hygiene**: No patient data, OCT volumes, model checkpoints, or secrets are committed to Git (enforced by `.gitignore` and `.pre-commit-config.yaml`).

---

## Licence

Proprietary. Licence terms to be set by the project owner. See [docs/dependencies.md](docs/dependencies.md) for third-party dependency licences.
