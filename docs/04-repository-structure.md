# Repository Structure

| Field | Value |
|---|---|
| Document ID | RLS-REPO-001 |
| Version | 0.2 (Draft) |
| Status | Draft — layout per **ADR-0015** (supersedes the v0.1 `engine/` + `apps/` layout of ADR-0002) |
| Date | 2026-11-21 |
| Prepared by | AI-assisted draft (Claude Code) — requires human review |
| Owner | TBD (Technical Lead) |

## 1. Principles

1. **Monorepo.** Engine, clients, infra and documentation are versioned together, so one commit SHA identifies a consistent system state (traceability / Design History File).
2. **One-way dependencies:** `interfaces → (HTTP API) → services → retinaseg engine`. The engine imports nothing from services or interfaces (ADR-0003).
3. **No data, secrets, or model weights in git.** `data/**` and `checkpoints/**` contents, `.env`, and medical/model file types are git-ignored. A pre-commit guard blocks them as well.
4. **Docs as code.** Controlled documents live in `docs/`.
5. **Import safety.** Engine modules live under the `retinaseg` package (`src/retinaseg/…`), never as bare top-level `data`/`models` packages.

## 2. Layout

Legend: ✓ exists now · *planned (phase)*.

```text
<repo-root>/
├── README.md                     ✓ overview, quick start, RUO notice
├── pyproject.toml                ✓ the `retinaseg` package + tool config (ruff, mypy, pytest)
├── uv.lock                       ✓ SOURCE OF TRUTH for all dependency versions + hashes
├── requirements.txt              ✓ generated from uv.lock (hash-locked, CUDA index URL)
├── requirements-dev.txt          ✓ generated from uv.lock (dev tools)
├── .python-version               ✓ 3.11
├── .env.example                  ✓ environment configuration template (no secrets)
├── .gitignore / .gitattributes / .editorconfig / .pre-commit-config.yaml / .secrets.baseline  ✓
│
├── configs/                      ✓ versioned experiment configs (YAML, validated, hashed)
├── data/                         ✓ contents git-ignored (README + .gitkeep tracked)
│   ├── raw/                      ✓ datasets as obtained — never modified
│   ├── processed/                ✓ derived canonical volumes (content-addressed)
│   └── splits/                   ✓ dataset-version manifests with subject-level splits
│
├── src/retinaseg/                ✓ SI-1 AI engine (import as `retinaseg.*`)
│   ├── cli.py                    ✓ `retinaseg` CLI
│   ├── config/                   ✓ config schemas, loader, config hash
│   ├── provenance/               ✓ hashing, canonical JSON, environment + git capture
│   ├── ontology/                 ✓ canonical layer ontology (draft) + dataset mappings
│   ├── diagnostics/              ✓ GPU verification, import/structure checks, environment audit
│   ├── data/                     ✓ placeholder — readers, transforms, manifests, splits (WP1.5–1.7)
│   ├── models/                   ✓ placeholder — Attention U-Net factory (WP1.8)
│   ├── training/                 ✓ placeholder — training loop + MLflow (WP1.9)
│   ├── evaluation/               ✓ placeholder — metrics + reports (WP1.11)
│   ├── uncertainty/              ✓ placeholder — MC dropout (WP1.10)
│   ├── inference/                ✓ placeholder — predictors, topology post-processing (WP1.10)
│   ├── active_learning/          ✓ placeholder — uncertainty-ranked annotation selection (Phase 5)
│   └── continual_learning/       ✓ placeholder — governed fine-tuning (Phase 6, ADR-0007)
│
├── interfaces/
│   ├── slicer_extension/         ✓ placeholder README — SI-5, 3D Slicer thin client (Phase 4)
│   └── web_app/                  ✓ placeholder README — SI-4, React/TS/Tailwind (Phase 3)
│
├── services/                     *planned (Phase 2)* — API + workers as uv workspace members
├── experiments/                  ✓ experiment definitions/notes (outputs go to MLflow)
├── checkpoints/                  ✓ local model checkpoints — contents git-ignored
├── reports/                      ✓ generated reports (environment audit, verification)
├── scripts/                      ✓ verify_gpu.py, environment_audit.py, export_requirements.py,
│                                   check_large_files.py
├── tests/                        ✓
│   ├── unit/                     ✓ pure-logic tests
│   ├── integration/              ✓ ML-stack / import tests
│   ├── gpu/                      ✓ @pytest.mark.gpu (auto-skipped and reported without CUDA)
│   └── tooling/                  ✓ repository structure, requirements sync, git-ignore, guards
│
└── docs/                         ✓ controlled documents, ADRs, dependency documentation
```

## 3. Naming conventions

| Item | Convention | Example |
|---|---|---|
| Python package | `retinaseg` (subpackages `snake_case`) | `retinaseg.uncertainty` |
| Requirement IDs | `FR-<AREA>-NNN`, `NFR-<CAT>-NNN` | `FR-SEG-003` |
| Risk IDs | `H-NN` safety, `S-NN` security/privacy, `P-NN` project | `H-03` |
| ADRs | `NNNN-kebab-title.md` | `0015-repository-layout-revision.md` |
| Model versions | `rls-<arch>-<semver>` + UUID | `rls-attunet-0.1.0` |
| Dataset versions | `<dataset-slug>@<short-sha256>` | `duke-dme@3f9a1c2e` |
| Branches | `feat/…`, `fix/…`, `docs/…`, `chore/…` | `feat/mc-dropout` |
| Commits | Conventional Commits, citing requirement/risk IDs where relevant | `feat(engine): MC-dropout predictor (FR-UNC-001)` |

## 4. Test fixtures policy

- Unit tests use **programmatically generated synthetic data** (e.g. layered phantoms, random tensors) created in test code.
- Synthetic data is **clearly labelled**, **never registered as a dataset version**, **never mixed with real data**, and **never supports a performance claim**.
- Real-data tests are marked `@pytest.mark.realdata`. They skip when data is absent and never download data.
- No real patient images in the repository, including in tests.

## 5. Structure verification

`retinaseg.diagnostics.structure` defines the required directories and files. `tests/tooling/test_repository_structure.py` and the environment audit fail if any are missing.
