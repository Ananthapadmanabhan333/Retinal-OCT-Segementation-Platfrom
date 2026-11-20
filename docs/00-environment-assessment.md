# Development Environment Assessment

| Field | Value |
|---|---|
| Document ID | RLS-ENV-001 |
| Version | 0.1 (Draft) |
| Status | Draft — awaiting review |
| Date | 2026-11-20 |
| Prepared by | AI-assisted draft (Claude Code) — requires human review |
| Owner | TBD (Technical Lead) |

## 1. Purpose

Record the state of the development workstation and repository at project start, so that environment-related decisions (ADRs, Phase 1 plan) rest on observed facts rather than assumptions.

## 2. Repository state

| Item | Observed |
|---|---|
| Project folder | `D:\Chandu chettan Project` |
| Contents before this work | **Empty** (0 files) |
| Version control | **Not a git repository** |
| Existing code, data, models | None |
| Existing datasets / annotations | None |

**Implication:** This is a greenfield project. There is no prior code to preserve or migrate, and **no dataset is available yet**. Phase 1 model training is blocked until a dataset with appropriate licence/consent is selected (see Risk P-01 in [06-risk-register.md](06-risk-register.md)).

**Note on folder path:** The path contains spaces (`Chandu chettan Project`). Some toolchains used later (CMake-based 3D Slicer extension builds, some shell scripts) handle spaces poorly. Recommendation: keep documents here for now, and consider cloning the repository to a space-free path (e.g. `D:\dev\retinaseg`) once git is initialised. No files have been moved.

## 3. Hardware

| Component | Observed | Assessment |
|---|---|---|
| CPU | AMD Ryzen 7 7840HS (8 cores) | Adequate for development and data preprocessing |
| RAM | ~16 GB | Adequate for 2D B-scan work; tight for large in-memory datasets plus Docker services running at the same time |
| GPU | NVIDIA GeForce RTX 4060 Laptop GPU, **8 GB VRAM** | Adequate for 2D Attention U-Net prototyping with mixed precision and moderate batch sizes. **Not sufficient for production-scale training, ensembles, or hyper-parameter sweeps**; plan for a dedicated GPU server or cloud GPUs from Phase 2 onward |
| NVIDIA driver | 592.82 (reports CUDA 13.1 support) | Recent; supports current CUDA 12.x / 13.x PyTorch wheels |
| Integrated GPU | AMD Radeon 780M | Not used for compute |
| Free disk | C: ~110 GB, D: ~129 GB, E: ~145 GB | Adequate to start; OCT datasets and model checkpoints will grow, so monitor usage |

## 4. Software toolchain

| Tool | Observed | Assessment / action |
|---|---|---|
| OS | Windows 11 Home 10.0.26200 | Development only. Production target is Linux (see ADR-0014). |
| Python | 3.11.9 (also 3.10 installed) | Matches the 3.11 requirement |
| uv | 0.11.21 | Present. Proposed as the Python env/lockfile manager (ADR-0002) |
| PyTorch (global site-packages) | **2.12.1+cpu, CUDA not available** | **The global install is CPU-only.** Do not use the global interpreter for the project. Install a CUDA-enabled PyTorch build into an isolated project environment |
| torchvision (global) | 0.27.1 | Same as above |
| MONAI | **Not installed** | Install into project environment, pinned to a release that supports the chosen PyTorch version |
| MLflow (global) | 2.7.1 | Outdated, and emits protobuf deprecation warnings on start. Do not rely on it; pin a current MLflow in the project environment / server container |
| FastAPI (global) | 0.138.1 | Will be pinned in project lockfile instead |
| Pydantic (global) | 2.13.4 | — |
| SQLAlchemy (global) | 2.0.21 | — |
| NVIDIA CUDA toolkit (`nvcc`) | Not installed | Not needed: PyTorch wheels bundle the CUDA runtime |
| Node.js | 24.19.0 | OK for React/TypeScript frontend |
| npm / pnpm | 11.17.0 / 12.15.0 | pnpm proposed for the frontend workspace |
| Git | 2.55.0, global `user.name` set | OK |
| Docker | 29.7.2 CLI installed; **daemon not running** | Start Docker Desktop before running PostgreSQL/MLflow containers. **Docker Desktop requires a paid subscription for commercial use in larger organisations** (Risk P-13) |
| WSL2 | Ubuntu (stopped), docker-desktop (stopped) | Available for Linux-parity testing and GPU containers |
| PostgreSQL (`psql`) | Not installed | Run via Docker container in development |
| Redis | Not installed | Not needed in Phase 1 (ADR-0011) |
| 3D Slicer | **Not found** in standard install locations | Install a current stable 3D Slicer release before Phase 4 (Slicer extension) |

## 5. Global-environment hygiene

The global Python site-packages contain many unrelated packages (ML, web, and data libraries at various versions). Installing project dependencies there would cause version conflicts and make builds non-reproducible.

**Decision proposed (ADR-0002):** all project Python code runs from a uv-managed virtual environment with a committed lockfile. Nothing is installed into the global interpreter.

## 6. Actions required before Phase 1 coding

| # | Action | Needs user approval? |
|---|---|---|
| E-1 | `git init` the repository (consider a space-free clone path) | Yes, choice of git hosting/CI |
| E-2 | Create uv project environment; install **CUDA-enabled** PyTorch and MONAI (multi-GB download) | Yes (download) |
| E-3 | Verify `torch.cuda.is_available()` is `True` inside the project env on the RTX 4060 | No |
| E-4 | Start Docker Desktop and confirm licence position (Risk P-13) | Yes |
| E-5 | Select and licence-check the first training dataset | **Yes, blocking** |
| E-6 | Install 3D Slicer (deferred to Phase 4) | Later |
