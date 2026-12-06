# Phase 1 Implementation Plan — AI Engine Baseline

| Field | Value |
|---|---|
| Document ID | RLS-P1-001 |
| Version | 0.1 (Draft) |
| Status | Draft — **in progress** (ADRs accepted 2026-11-20; scaffolding WP1.1, WP1.3, WP1.4 started) |
| Date | 2026-11-20 |
| Prepared by | AI-assisted draft (Claude Code) — requires human review |
| Owner | TBD (Technical Lead / ML Lead) |
| Related | RLS-RDM-001 §3 Phase 1; ADR-0002, 0004, 0005, 0008, 0009, 0010 |

## 1. Goal

Deliver a **reproducible, tested AI engine** (`retinaseg`) that ingests one licensed OCT layer-segmentation dataset, creates a versioned dataset with subject-level splits, trains a 2D Attention U-Net with MLflow tracking, produces MC-dropout uncertainty, enforces layer topology, and generates an evaluation report. All of it runs from a CLI.

**Phase 1 does not include:** API service, database, web app, Slicer extension, authentication, interactive refinement, continual learning, clinical data or PHI.

## 2. Preconditions (decisions needed before starting)

| ID | Decision | Default proposal | Blocking? |
|---|---|---|---|
| D-1 | Approve ADRs 0001–0014 | **Resolved 2026-11-20: all accepted** | — |
| D-2 | **First dataset**, with licence verified for our intended use (see §6) | None chosen. Needs Product/Legal | **Yes for training WPs (1.5–1.11 on real data)**. Not for scaffolding |
| D-3 | Git hosting and CI platform (GitHub / GitLab / Azure DevOps / other) | TBD | Yes for CI (WP1.13) |
| D-4 | Repository location: keep `D:\Chandu chettan Project` or clone to a space-free path | Space-free path, e.g. `D:\dev\retinaseg` | No (recommended) |
| D-5 | Package/code name (`retinaseg` placeholder) | `retinaseg` | No |
| D-6 | Permission to download CUDA PyTorch + MONAI (several GB) into a project venv | — | Yes for WP1.2 |
| D-7 | Docker Desktop licence position (or alternative runtime) for MLflow container | — | No (MLflow can run locally with a file/SQLite backend in Phase 1) |

## 2a. Progress log

| Date | WP | Status | Evidence / notes |
|---|---|---|---|
| 2026-11-20 | WP1.1 | **Done (local)** | git repo (`main`, no commits yet), workspace config, local pre-commit hooks (ruff, ruff-format, mypy strict, detect-secrets, large/medical-file guard). Verified: fake AWS-format key blocked by detect-secrets (exit 1); `.dcm` file blocked by guard (exit 1); all hooks pass on all project files. **Deviation:** generic end-of-file/whitespace fixers not added (would need a remote hook repo). Ruff format covers Python and `.editorconfig` covers editors |
| 2026-11-20 | WP1.3 | **Done** | `retinaseg.config` (frozen, extra-forbid schemas; YAML loader; config hash) and `retinaseg.provenance` (SHA-256, canonical JSON, PII-free environment capture, git revision + dirty flag). Tests incl. known-answer hash vector, key-order independence, default-resolution equivalence, PII leak check |
| 2026-11-20 | WP1.4 | **Done (content draft)** | `retinaseg.ontology`: ordered classes, contiguous groups, total and non-overlapping dataset mappings. Canonical layer set v0.1.0-draft still awaits Clinical Lead confirmation (PRD Q-3) |
| 2026-11-20 | WP1.12 | Partial | CLI: `version`, `env [--require-cuda]`, `config validate/hash`, `ontology show` |
| 2026-11-20 | — | Test run | 66 passed. ruff + mypy strict clean. Line+branch coverage 93% (`provenance/environment.py` torch branch uncovered until WP1.2 installs PyTorch) |
| 2026-11-21 | Layout | **Changed** | Repository restructured per owner's Phase 1 environment specification → ADR-0015 (`src/retinaseg/…`, `interfaces/…`, `data/{raw,processed,splits}`, `experiments/`, `checkpoints/`, `reports/`). Placeholder subpackages: data, models, training, evaluation, uncertainty, inference, active_learning, continual_learning. **No CNN code** |
| 2026-11-21 | WP1.2 | **Done** | D-6 approved. Driver 592.82 → max CUDA 13.1 → selected torch 2.14.1+cu130, torchvision 0.29.1+cu130, MONAI 1.6.1, plus image-processing (scikit-image, Pillow, tifffile, OpenCV headless, SimpleITK, nibabel, pydicom) and MLflow 3.18.0. Settling policy via `exclude-newer` (2026-11-07). Details: docs/dependencies.md |
| 2026-11-21 | Env verification | **Done** | `scripts/verify_gpu.py`: 8/8 checks pass (FP32 matmul and cuDNN conv vs float64 CPU reference, FP16 AMP, 1 GiB round-trip). Note: no native sm_89 kernels; runs via sm_86 binary compatibility |
| 2026-11-21 | Reproducibility | **Done** | Two **fresh** venvs: (A) `uv sync --locked` → 146/146 tests pass; (B) `requirements-torch.txt` → `requirements.txt` + dev → 146 tests pass. A and B have **identical** 138-package sets. Found and fixed a requirements export defect (single file with `--extra-index-url` failed in an index-safe installer and allowed cross-index substitution). Split into three files |
| 2026-11-21 | Audit | **Done** | `reports/environment_audit.md`: 42 passed, 0 failed, 0 warnings. Licence screen: 139 distributions, 0 flagged |
| 2026-11-21 | WP1.4–1.6 (data) | **Done (research-only data)** | OCT5k dataset engineering: acquisition with checksum/never-overwrite, modular loaders, metadata schema, geometry conversion back to native 512×496, image-quality + annotation validation (found 4 placeholder gradings → excluded), configurable preprocessing, content-linkage leakage screen, group-level stratified splits, aggregate audit + visual report. Dataset `oct5k@333023d671fd`, split `1452ba0402a2`. Datasheet: docs/datasets/oct5k.md. **D-2 partially resolved: images are research-only (no licence)** |
| 2026-11-21 | WP1.7–1.9, 1.11 (partial) | **Done (baseline)** | Baseline 2D U-Net (MONAI UNet; ADR-0004 lists plain U-Net as the reference baseline for the Attention U-Net): configurable channels/classes/norm/dropout, AMP, patch training with GPU augmentation, Dice+CE with ignore label, AdamW + warm-up/cosine or plateau, validation against every usable grading + inter-grader reference, early stopping, hash-verified checkpoints, MLflow tracking (incl. nvidia-smi GPU utilisation), curves, visualisations, experiment report. Config `configs/oct5k_unet_baseline.yaml`. Known limitation: CUDA cross-entropy has no deterministic kernel |
| 2026-11-21 | Attention U-Net (ADR-0016) | **Done** | In-house modular blocks (encoder/decoder stages, bottleneck, additive attention gates), architecture registry, `rls_unet` vs `rls_attention_unet` differing only in gates; evaluation adds boundary MAE/bias, HD95 (MONAI), inference latency/throughput/memory; controlled comparison runner (identical configs enforced, multi-seed, volume-level paired bootstrap, auto-generated findings). Results: `reports/experiments/comparisons/` |
| 2026-11-21 | WP1.10 (uncertainty) | **Done (code)** | MC dropout (dropout-only sampling, frozen norm layers, seeded, streaming stats): mean probabilities, predictive entropy, expected entropy, mutual information, predictive variance; region scores (per band, retina, boundary zone, per-A-scan); visualisations; evaluation: calibration (ECE/MCE/Brier/NLL, MC vs deterministic), error detection (AUROC/AP), risk-coverage (exact discrete AURC/E-AURC), inter-grader-disagreement detection, image-level Spearman with volume bootstrap, threshold transfer selection→hold-out halves, T-sensitivity study. `review_uncertainty_threshold` default removed (was an unvalidated 0.5) |
| 2026-11-21 | Test run | **Done** | 149 passed, 0 skipped (GPU tests ran on RTX 4060). ruff + mypy strict clean on 45 files. All pre-commit hooks pass |
| 2026-11-21 | 3D Slicer extension (ADR-0017) | **Done (dev slice)** | Development API `services/api` (`rls_api`: FastAPI, SQLite with append-only triggers, content-addressed blobs, hash-chained audit, API key + self-declared user, localhost only, chunked resumable SHA-256 uploads, NRRD exchange with exact geometry, immutable annotation versions, draft → submitted → approved with two-person rule). Slicer module `interfaces/slicer_extension/RetinaLayerSeg` (stdlib-only client; load OCT / synthetic phantom, upload, inference, layer toggles, fill/outline, entropy/MI overlay, zoom/fit/B-scan navigation, ROI statistics, Segment Editor correction, local save, draft/submit/approve, model and prediction metadata). Tested in **Slicer 5.12.4**: 5/5 functional tests pass (synthetic phantom, untrained test model). Approvals are not governance-grade (identity self-declared) |
| 2026-11-21 | Test run | **Done** | 291 passed (full suite incl. live-server API tests). ruff + ruff-format + mypy strict clean (src, tests, scripts, services/api/src) |
| 2026-11-21 | Web platform (ADR-0018) | **Done (research platform, localhost)** | PostgreSQL 17.11 (winget, localhost only, non-superuser role); `services/api` evolved into the platform backend (SQLAlchemy 2 + Alembic, append-only triggers, hash-chained audit, Argon2id local accounts, server-side sessions with CSRF, TOTP MFA mandatory for admins, RBAC by permission, API tokens for Slicer, model registry with verified hashes and one active model, dataset registry, GPU job worker, experiment and report browsing, server-rendered B-scan / label / uncertainty PNGs, browser edits composed into immutable annotation versions). React + TypeScript + Vite + Tailwind web app with 14 page areas and a design system. Slicer extension switched to tokens (5/5 in Slicer 5.12.4). Tested: platform API 12, Slicer client 5, frontend 18; manual browser run with the trained baseline model on an OCT5k validation volume |
| 2026-11-21 | Human-in-the-loop annotation (ADR-0019) | **Done (backend, web, Slicer); browser walk-through pending** | Migration 0002 (0001 frozen as the original schema). Every correction is an immutable revision linked to its original prediction and model version; stored quality checks (blocking vs acknowledged warnings); comparison (changed pixels, Dice per layer, boundary shift); boundary editing between adjacent layers; review regions = rule-based findings plus an uncertainty ranking (no threshold); ground truth = latest approved version only; append-only patient-pseudonym assignments; append-only learning queue (`learning-v1` criteria, supersession, withdrawal, manifest), no automatic training. New permissions `subject:assign`, `learning:read`, `learning:manage`. Tested: QC unit 8, HITL integration 9, full Python suite 314, frontend 21, Slicer 5/5 |
| 2026-11-21 | Controlled continual learning (ADR-0020) | **Built; study running** | Engine `retinaseg.continual_learning`: correction-set ingestion (content-addressed, tamper-evident), training-data validation (approval, pseudonym, layer order, empty B-scans, exact and mirrored near-duplicate leakage into validation/test), subject-level holdout, full retraining / incremental fine-tuning / fine-tuning with stratified experience replay through one learning step, candidate checkpoints with lineage, validation gates (non-inferiority, forgetting, per layer, per diagnosis group, holdout, calibration, per-image regression, functional tests; volume-cluster bootstrap), gate policy gp-0.1 **provisional**. Platform: migration 0003 (append-only model events and gate reports), champion-challenger lifecycle, approval by a second person with `model:approve`, activation only of approved models, rollback, `learn`/`gates` worker jobs, Models and Learning-queue pages. Pre-registered diagnosis-incremental study (simulation with OCT5k gradings) started on the GPU; **no results yet**. Attention comparison crashed (CUDA out of memory) and is queued to rerun after the study; evaluation now runs one B-scan at a time. Tested: continual-learning unit 15, governance integration 7, full Python suite 336 (CPU), frontend 21, Slicer 5/5 |

## 3. Work packages

Each WP lists its deliverables, acceptance criteria (AC), and traced requirements. "Synthetic" means programmatically generated test fixtures under `tests/fixtures/` (policy: RLS-REPO-001 §4). Synthetic data is never used as a dataset version or for any performance claim.

### WP1.1 — Repository and quality tooling *(no dataset needed)*

- `git init`; `.gitignore`, `.gitattributes` (LF normalisation; mark binary types), `.editorconfig`.
- Root `pyproject.toml` as uv workspace; `.python-version` = 3.11.
- `pre-commit`: ruff (lint + format), mypy (engine strict), secret scanning (gitleaks or detect-secrets), large-file guard, end-of-file/whitespace fixers.
- `.env.example` with dummy values; `README.md` with RUO notice and quick start.
- **AC:** `pre-commit run --all-files` passes on a clean tree. A test commit containing a fake secret pattern is blocked by the hook.

### WP1.2 — Python environment with CUDA PyTorch *(no dataset needed)*

- `pyproject.toml` (root, ADR-0015) with dependencies: torch, torchvision (CUDA index), monai, numpy, scipy, scikit-image, nibabel, pydicom, pydantic, typer, pyyaml, mlflow. Dev: pytest, pytest-cov, hypothesis, mypy, ruff.
- uv index configuration for PyTorch CUDA wheels, e.g.:
  ```toml
  [[tool.uv.index]]
  name = "pytorch-cuda"
  url = "https://download.pytorch.org/whl/<cuda-variant>"   # chosen to match pinned torch + driver (≤ CUDA 13.1)
  explicit = true

  [tool.uv.sources]
  torch = { index = "pytorch-cuda" }
  torchvision = { index = "pytorch-cuda" }
  ```
- `scripts/verify_gpu.py`: CUDA build, driver compatibility, kernel-arch compatibility, and numerical GPU checks against a CPU float64 reference. Exits non-zero on any failure.
- **AC:** `uv sync` from a clean clone succeeds. `uv run python scripts/verify_gpu.py` passes and the RTX 4060 detected. `uv.lock` committed. MONAI's documented torch compatibility is checked and recorded.

### WP1.3 — Config system and provenance primitives *(no dataset needed)*

- `config/`: Pydantic schemas for data, model, training, inference, evaluation. YAML loader. **Config hash** = SHA-256 of canonicalised resolved config.
- `provenance/`: file/array hashing (SHA-256), environment capture (packages from lockfile, CUDA, GPU, driver, OS), git SHA + dirty flag.
- **AC:** unit tests: identical configs give identical hashes; key-order changes do not change the hash; any value change does. Environment capture contains no user names, paths with personal data, or secrets.
- **Traces:** NFR-REP-001/002, FR-SEG-007.

### WP1.4 — Canonical layer ontology *(no dataset needed; content needs Clinical Lead)*

- `ontology/`: versioned canonical ontology (draft from SAD §4.2), hierarchy (merged classes), dataset mapping schema, validation (mappings must be total and order-preserving).
- **AC:** unit tests for mapping fine→merged, rejection of invalid/partial mappings, layer order preserved.
- **Traces:** FR-SEG-002. Confirmation of layer set: PRD Q-3.

### WP1.5 — Dataset reader and canonical volume *(needs D-2)*

- `data/canonical.py`: `OCTVolume` (array `(n_bscans, H, W)`, spacing µm, laterality, device, axis-convention version, source hash).
- `data/readers/<dataset>.py` for the chosen dataset. Converts to canonical axis convention and maps labels through the ontology.
- Write canonical NIfTI + JSON sidecar into the content-addressed local store (`data/blobs/`, create-only).
- **Dataset datasheet** `docs/datasets/<dataset>.md`: source URL, citation, licence text/summary, consent/ethics basis as stated by the provider, label definitions, known limitations. **Nothing invented.** Unknowns are stated as unknown.
- **AC:** round-trip tests (read → canonical → NIfTI → read) preserve pixels, labels, spacing, orientation. Synthetic tests for axis convention. Real-data test (`@realdata`) verifies counts against the dataset's published description.
- **Traces:** FR-ING-002/004/005; Risks H-07, H-08.

### WP1.6 — Dataset manifest and subject-level splits *(needs D-2 for real use)*

- `data/manifest.py`: canonical manifest JSON (ADR-0009). Dataset version ID = SHA-256 of manifest.
- `data/splits.py`: subject-level split with seed and optional stratification. Persisted in manifest.
- **AC:** tests prove no subject appears in more than one split. Manifest hash stable across runs and platforms (Windows/Linux line endings, float formatting). Changing any entry changes the ID.
- **Traces:** FR-HIL-002 (precursor), NFR-REP-002.

### WP1.7 — Transforms and data loading *(no dataset needed for implementation)*

- MONAI transform pipelines: load, intensity normalisation, resize/pad with recorded scale, augmentation (lateral flip, small intensity/contrast changes, speckle-like noise, small translations). **No vertical flips or rotations that break layer order.**
- **AC:** tests on synthetic phantoms: layer order preserved after every augmentation. Inverse geometric mapping returns boundary positions to native coordinates within tolerance.

### WP1.8 — Model factory and checkpointing *(no dataset needed)*

- `models/`: `AttentionUnet` factory from config (dropout configurable). Checkpoint save/load with **manifest** (architecture config, ontology version, input spec, SHA-256 of weights). Load verifies hash.
- **AC:** forward pass shape tests (CPU + `@gpu`). Tampered checkpoint is rejected. Parameter count logged.
- **Traces:** FR-MOD-001/004.

### WP1.9 — Training pipeline with MLflow *(implementation without dataset; real runs need D-2)*

- Training loop: Dice + CE loss, AdamW, LR schedule, AMP, gradient accumulation, early stopping on validation metric, deterministic seeding, checkpoint best/last.
- MLflow logging per ADR-0010: params, metrics, resolved config + hash, dataset version ID, git SHA, lockfile hash, environment, seeds. Artefacts: checkpoint + manifest, dataset manifest, evaluation report.
- MLflow backend in Phase 1: local file/SQLite store (or Docker PostgreSQL if D-7 resolved). Bound to localhost only.
- **AC:** "overfit one batch" smoke test on a synthetic phantom reaches near-perfect training Dice (this only verifies the code learns, nothing more). A run with identical seed/config/data reproduces metrics within a documented tolerance on the same hardware.

### WP1.10 — Inference, topology post-processing, uncertainty

- `inference/`: deterministic predictor and MC-dropout predictor (N samples, batched, seeded).
- `postprocessing/`: per-A-scan topology enforcement → ordered boundaries. Flag corrected columns. Thickness in µm when spacing exists, disabled otherwise.
- `uncertainty/`: predictive entropy, mutual information, per-layer and per-B-scan aggregates, review flag.
- **AC:** synthetic tests with known boundaries (exact recovery on clean phantoms; ordering enforced on deliberately corrupted probability maps; thickness correct for known spacing; thickness unavailable when spacing absent). MC-dropout with fixed seed is reproducible. Dropout disabled → zero mutual information.
- **Traces:** FR-SEG-003/004/005, FR-UNC-001/002/003; Risks H-07, H-09.

### WP1.11 — Evaluation and reporting

- Metrics: per-layer Dice; per-boundary MAE (px and µm); HD95; topology-violation rate (before post-processing); ECE + reliability-diagram data; AUROC of uncertainty for error detection.
- Report generator: JSON (machine-readable) + Markdown (human-readable), produced **only** from computed results, with dataset version, model version, config hash, and the RUO notice. A model card draft is generated from the same data.
- **AC:** metric implementations are verified against hand-computed values on tiny synthetic arrays and cross-checked against MONAI metric implementations where equivalent. The report contains no hard-coded numbers.
- **Traces:** FR-EVA-001/002/005, FR-UNC-004, FR-MOD-006.

### WP1.12 — CLI

- `retinaseg` (Typer): `env check`, `dataset import`, `dataset build-version`, `train`, `evaluate`, `predict` (writes NIfTI mask + uncertainty + JSON lineage), `report`.
- **AC:** CLI integration tests on synthetic fixtures for every command. `--help` documented.

### WP1.13 — Continuous integration *(needs D-3)*

- Jobs: ruff, mypy, pytest (CPU, excluding `gpu`/`realdata`), coverage threshold, `pip-audit`/osv scan, licence check against policy, CycloneDX SBOM artefact, secret scan.
- GPU and real-data tests run locally or on a future self-hosted GPU runner. Results are recorded in verification notes.
- **AC:** CI green on main branch; failing lint/test/secret blocks merge.

### WP1.14 — Quality documentation

- `docs/quality/software-development-plan.md` v0 (IEC 62304 §5.1 skeleton: processes, deliverables, tools, configuration management, problem resolution).
- `docs/quality/soup-register.md` v0, generated partly from the lockfile, with purpose/licence/anomaly-review columns.
- `docs/quality/traceability-matrix.md` skeleton: FR/NFR → module → tests.
- Phase 1 verification report: what was tested, results, open anomalies.
- **AC:** documents exist, reviewed, and consistent with the code at the release tag.

## 4. Sequencing

```mermaid
flowchart LR
    W1[WP1.1 Repo & tooling] --> W2[WP1.2 Env + CUDA]
    W2 --> W3[WP1.3 Config & provenance]
    W3 --> W4[WP1.4 Ontology]
    W3 --> W8[WP1.8 Model factory]
    W4 --> W7[WP1.7 Transforms]
    W4 --> W5[WP1.5 Dataset reader]
    D2{{D-2 Dataset chosen}} --> W5
    W5 --> W6[WP1.6 Manifest & splits]
    W6 --> W9[WP1.9 Training + MLflow]
    W7 --> W9
    W8 --> W9
    W8 --> W10[WP1.10 Inference/topology/uncertainty]
    W9 --> W11[WP1.11 Evaluation & report]
    W10 --> W11
    W11 --> W12[WP1.12 CLI]
    W1 --> W13[WP1.13 CI]
    W12 --> W14[WP1.14 Quality docs & verification]
```

**Without a dataset decision**, WP1.1–1.4, 1.7, 1.8, 1.10, 1.12 (on synthetic fixtures), 1.13 and most of 1.14 can proceed. All code is tested, but **no model performance can be reported**.

## 5. Phase 1 Definition of Done

1. Clean clone → `uv sync` → `retinaseg train --config <cfg>` reproduces a training run on the chosen dataset version.
2. MLflow run contains dataset version ID, git SHA, config hash, lockfile hash, environment, seeds.
3. Evaluation report on the held-out, **subject-level** test split, generated by code and stored with the run.
4. All unit/integration tests pass. GPU and real-data tests pass locally with results recorded. Coverage target met (NFR-MNT-002, provisional ≥ 80% for non-training engine code).
5. SOUP register, SDP v0, traceability skeleton, dataset datasheet, and Phase 1 verification report reviewed.
6. Results reported honestly, including failures and limitations. **No comparison with published numbers unless protocol, split, and label set match (Risk P-15).**
7. Phase gate review held and recorded.

## 6. Candidate datasets for D-2 (licences NOT yet verified)

Public datasets with retinal layer annotations that the team could evaluate. **Every licence and terms-of-use must be read and approved by Legal before use.** Several public OCT datasets are distributed for research or non-commercial use only (Risk P-02). Details below come from the datasets' publications as recalled and must be checked against the original sources.

| Dataset (as published) | Content (verify) | Notes |
|---|---|---|
| Duke DME dataset (Chiu et al., Biomed. Opt. Express, 2015) | Spectralis B-scans from DME patients, manual layer boundaries by two graders | Small; two graders allow inter-grader comparison |
| HCMS dataset (He et al., Data in Brief, 2019) | Spectralis macular scans of healthy controls and MS patients, multiple boundaries | Healthy + MS. Check pixel spacing availability |
| AROI (Melinščak et al., 2021) | nAMD B-scans with layer and fluid annotations | Pathological retinas. Check licence terms |
| GOALS challenge (MICCAI 2022) | Glaucoma OCT with RNFL/GCIPL/choroid labels | Challenge data. Check terms |
| Company / partner clinical data | — | Needs data-sharing agreement, IRB, PDPA DPIA. Best long-term option for commercial use |

**Recommendation:** pick one dataset for engineering bring-up, chosen by licence suitability first and clinical relevance second, while starting the clinical data partnership process in parallel.

## 7. Proposed first commands (to run after approval — not executed)

```bash
git init
```

```bash
uv sync
```

```bash
uv run python scripts/verify_gpu.py
```

```bash
uv run pytest
```

## 8. Risks specific to Phase 1

| Risk | Mitigation |
|---|---|
| P-01/P-02 dataset unavailable or unlicensed | Build everything testable on synthetic fixtures; escalate D-2 |
| P-09 torch/MONAI/CUDA mismatch on Windows | WP1.2 verifies first. Fall back to WSL2 if Windows-specific issues block |
| P-05 VRAM limits | AMP, input size ≤ ~512×512, batch accumulation |
| Scope creep into API/UI | Out of scope. Changes require phase-plan update |
