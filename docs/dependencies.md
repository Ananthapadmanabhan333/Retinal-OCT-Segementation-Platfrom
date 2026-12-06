# Dependency Documentation (SOUP Register v0)

| Field | Value |
|---|---|
| Document ID | RLS-DEP-001 |
| Version | 0.1 (Draft) |
| Status | Draft — awaiting review |
| Date | 2026-11-21 |
| Prepared by | AI-assisted draft (Claude Code) — requires human review |
| Owner | TBD (Technical Lead) |

Third-party software is **SOUP** (Software of Unknown Provenance) under IEC 62304. This document records what we use, why, which exact version, under what licence, and how versions are chosen. It is the starting point of the SOUP register. Known-anomaly review per package is still **to do** (§6).

## 1. Sources of truth

| Artefact | Role |
|---|---|
| `pyproject.toml` | Declared dependencies and bounds. Exact pins for safety-relevant SOUP |
| `uv.lock` | **Source of truth**: exact versions and hashes of all ~160 packages, for every platform |
| `requirements-torch.txt` | **Generated.** torch + torchvision only, hash-locked, with the PyTorch CUDA index as its **only** index. Installed `--no-deps` |
| `requirements.txt` / `requirements-dev.txt` | **Generated** from `uv.lock` by `scripts/export_requirements.py`: fully pinned, hash-locked, **PyPI only**. A test fails if any file drifts from the lock |
| `reports/environment_audit.md` | Measured state of a concrete machine (generated) |

Install paths. Both were verified on 2026-11-21 to produce **identical** 138-package environments in fresh venvs, with all GPU checks and tests passing in each:

```bash
uv sync --locked
```

or, pip-compatible, in this order:

```bash
pip install --require-hashes --no-deps -r requirements-torch.txt
```

```bash
pip install --require-hashes -r requirements.txt -r requirements-dev.txt
```

```bash
pip install --no-deps -e .
```

**Why three files:** a single file with `--extra-index-url` lets an installer take *any* package from the PyTorch index. That index mirrors common packages at different versions, which is a dependency-confusion risk. Index-safe installers reject such a file outright, as observed in testing. Separate files reproduce the lockfile's `explicit = true` routing. `requirements.txt` still pins the CUDA torch build. If step 1 is skipped, step 2 **fails** rather than substituting a CPU-only torch (verified).

The pip route was exercised with `uv pip` (pip-compatible interface). It was not repeated with the `pip` executable itself, to avoid a second multi-GB download.

## 2. Version-selection policy

1. **Inspect, don't assume.** The CUDA variant is chosen from the installed NVIDIA driver's maximum supported CUDA version (see §3).
2. **Safety-relevant SOUP is pinned exactly** (`torch`, `torchvision`, `monai`). Changing them requires a change record, re-running the GPU/compatibility tests, and regenerating the audit.
3. **Settling period.** `[tool.uv] exclude-newer` makes the resolver ignore releases newer than the configured date (currently 2026-11-07, about 14 days before locking). Brand-new releases are not adopted until they have had time to surface regressions. Exceptions (e.g. security fixes) go through a change record. This setting also makes re-locking deterministic.
4. **Licences:** permissive licences are pre-approved. Copyleft or non-commercial licences need legal review (docs/03 §1). The audit screens all installed distributions.

## 3. CUDA / PyTorch selection (measured 2026-11-21)

| Fact | Value | How measured |
|---|---|---|
| GPU | NVIDIA GeForce RTX 4060 Laptop GPU, 8 GB, compute capability 8.9 | `nvidia-smi --query-gpu` |
| Driver | 592.82 | `nvidia-smi` |
| Driver max CUDA | 13.1 | `nvidia-smi` header |
| PyTorch CUDA variants for cp311/win_amd64 | 2.14.1: cu126, cu130, cu132; 2.15.0: cu132, cu134 | PyTorch wheel index listing |
| **Selected** | **torch 2.14.1+cu130, torchvision 0.29.1+cu130** | Newest variant ≤ driver max CUDA 13.1. torch 2.15 needs cu132+, beyond this driver |
| Kernel compatibility | Build ships sm_75…sm_120 but **not sm_89**. Runs via sm_86 SASS binary compatibility | `torch.cuda.get_arch_list()`. Verified by numerical GPU checks |
| MONAI | **1.6.1** (2026-09-27), requires `torch>=2.8` | PyPI metadata. 1.6.2 (2026-11-18) not adopted under the settling policy |

**Implication:** upgrading to torch ≥ 2.15 requires an NVIDIA driver supporting CUDA ≥ 13.2.

## 4. Direct dependencies

Versions are those locked on 2026-11-21. Licences are read from installed package metadata. They are a screen, not a legal determination.

| Package | Locked version | Purpose | Licence (metadata) | Pin |
|---|---|---|---|---|
| torch | 2.14.1+cu130 | Deep learning, CUDA | Apache-2.0 / BSD-style (multiple) | exact |
| torchvision | 0.29.1+cu130 | Vision ops/transforms | BSD | exact |
| monai | 1.6.1 | Medical imaging DL (Attention U-Net, transforms, metrics) | Apache-2.0 | exact |
| numpy | 2.4.6 | Numerics | BSD-3-Clause (+ bundled permissive) | `>=1.26,<3` |
| scipy | 1.17.1 | Numerics, morphology | BSD | `>=1.11` |
| scikit-image | 0.26.0 | Image processing | BSD | `>=0.22` |
| pillow | 13.0.0 | Image I/O | MIT-CMU | `>=10.0` |
| tifffile | 2026.3.3 | TIFF B-scan I/O | BSD-3-Clause | `>=2024.1.0` |
| opencv-python-headless | 5.0.0.93 | Image processing (no GUI) | Apache-2.0 | `>=4.9` |
| SimpleITK | 2.5.7 | Medical image I/O, resampling, NRRD for Slicer interop | Apache-2.0 | `>=2.3` |
| nibabel | 5.4.2 | NIfTI canonical volumes (ADR-0008) | MIT | `>=5.2` |
| pydicom | 3.0.2 | DICOM OCT import | MIT | `>=2.4` |
| mlflow | 3.18.0 | Experiment tracking (ADR-0010) | Apache-2.0 | `>=3.0` |
| pydantic | 2.14.3 | Config schemas | MIT | `>=2.7` |
| pyyaml | 6.0.3 | Config files | MIT | `>=6.0` |
| typer | 0.28.0 | CLI | MIT | `>=0.12` |

Development-only (`dev` group): pytest, pytest-cov, hypothesis, mypy, ruff, types-PyYAML, pre-commit, detect-secrets.

### 4a. Platform backend (`services/api`, ADR-0018)

Locked 2026-11-21 under the same `exclude-newer` settling date.

| Package | Locked version | Purpose | Pin |
|---|---|---|---|
| fastapi | 0.162.0 | HTTP API | `>=0.110` |
| uvicorn | 0.54.0 | ASGI server | `>=0.29` |
| sqlalchemy | 2.1.8 | ORM / SQL toolkit | `>=2.0,<3` |
| alembic | 1.20.1 | Schema migrations | `>=1.13` |
| psycopg (+binary) | 3.3.8 | PostgreSQL driver | `>=3.2,<4` |
| argon2-cffi | 25.1.0 | Argon2id password hashing | `>=23.1` |
| pyotp | 2.10.0 | TOTP (RFC 6238) | `>=2.9` |
| cryptography | 50.0.2 | Fernet encryption of TOTP secrets | `>=42` |
| python-multipart | 0.0.33 | Form parsing (FastAPI) | `>=0.0.9` |
| httpx | 0.28.1 | Test client only (dev group) | `>=0.27` |

### 4b. Web application (`interfaces/web_app`)

Installed with pnpm 12 under `minimumReleaseAge: 20160` (14 days), recorded in
`pnpm-lock.yaml`. Runtime: react / react-dom 19.3.1, react-router 8.5.1,
@tanstack/react-query 5.107.1, zod 4.6.7, hash-wasm 4.12.0 (streaming SHA-256), qrcode 1.5.4,
marked 18.1.3 + dompurify 3.4.17 (report rendering, sanitised), lucide-react 1.70.0,
@fontsource IBM Plex Sans / Mono 5.3.0 (self-hosted fonts, no third-party font requests).
Build and test: vite 8.3.6, typescript 7.0.2, tailwindcss 4.3.5, vitest 5.1.0,
@testing-library/react 16.3.3, jsdom 31.0.0.

### 4c. System services

| Component | Version | Notes |
|---|---|---|
| PostgreSQL | 17.11-5 (winget `PostgreSQL.PostgreSQL.17`, installer SHA-256 verified by winget, released 2026-10-01) | 17.12 was newer but under 14 days old; upgrade once it has settled. `listen_addresses = localhost`, SCRAM-SHA-256, application role without superuser rights |
| Node.js / pnpm | 24.19.0 / 12.15.0 | Web application build only |

## 5. Known caveats

| Item | Note |
|---|---|
| MLflow | Large transitive tree. History of security advisories. Run internal-only (Risk P-11, S-04). Never on the serving path (ADR-0010) |
| OpenCV 5.x | Recent major version. Only basic, stable APIs should be used. Pin to 4.x if issues arise |
| Global interpreter | Has CPU-only torch 2.12.1 and MLflow 2.7.1. **Never use it for this project** |
| sm_89 | No native kernels in the torch build (see §3). Re-verify after any torch upgrade |

## 5a. External tools (data acquisition only, not part of the product)

| Tool | Version | Purpose | Notes |
|---|---|---|---|
| 7-Zip | 26.06 (winget `7zip.7zip`, installer hash verified by winget) | Extract RAR/ZIP dataset archives | Invoked by `retinaseg.data.acquisition`; archive member paths checked before extraction; extracted content treated as untrusted data |

## 6. Open SOUP-register work

- [ ] Known-anomaly review (release notes / issue trackers / CVEs) for each exact-pinned package.
- [ ] Functional and performance requirements per SOUP item (IEC 62304 §5.3.3).
- [ ] Automated vulnerability scan (pip-audit / osv-scanner) in CI once the CI platform is chosen (D-3).
- [ ] SBOM generation (CycloneDX) per release.
