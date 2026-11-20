# ADR-0015: Repository layout revision (single-package root with src/retinaseg)

- **Status:** Accepted
- **Approved:** 2026-11-21 — layout chosen by the project owner (chat), option "your layout, safe imports"
- **Date:** 2026-11-21
- **Deciders:** Project owner
- **Supersedes:** the *repository layout* parts of ADR-0002 and RLS-REPO-001 v0.1 (`engine/`, `apps/`). Tooling decisions in ADR-0002 (uv, pnpm, lockfiles) are unchanged.
- **Related:** RLS-REPO-001 v0.2, Phase 1 environment specification

## Context

The Phase 1 environment specification requested a top-level layout with `configs/`, `data/{raw,processed,splits}/`, `src/{data,models,training,evaluation,uncertainty,active_learning,continual_learning,inference}/`, `interfaces/{slicer_extension,web_app}/`, `experiments/`, `checkpoints/`, `reports/`, `tests/`. ADR-0002 had placed the engine at `engine/src/retinaseg/` and clients under `apps/`.

Top-level Python packages named `data`, `models`, etc. would collide with other libraries and break packaging and the type checker. Using `src` itself as an import name (`from src.data import …`) is a known anti-pattern.

## Decision

1. The repository root **is** the `retinaseg` Python package project (`pyproject.toml` at root).
2. Engine modules live at `src/retinaseg/<module>/`, matching the requested module list one level deeper for import safety. Imports are `retinaseg.data`, `retinaseg.models`, etc.
3. Clients live in `interfaces/slicer_extension/` and `interfaces/web_app/` (were `apps/…`).
4. `configs/`, `data/{raw,processed,splits}/`, `experiments/`, `checkpoints/`, `reports/`, `tests/` are top-level. `data/**` and `checkpoints/**` contents are git-ignored. Only README/`.gitkeep` markers are tracked.
5. Future server components (API, workers) will be added as uv workspace members under a `services/` directory when Phase 2 starts (a new ADR may refine this).

## Alternatives considered

| Option | Why not chosen |
|---|---|
| Literal `src/data/` with `src` as package | Anti-pattern; packaging/type-checking breakage |
| Keep ADR-0002 layout | Did not match the owner's requested structure |

## Consequences

- Positive: matches the requested structure; standard src-layout; import-safe.
- Negative: docs written against the old layout need updating (done in RLS-REPO-001 v0.2).

## Regulatory / safety impact

None on behaviour. Software-item boundaries (SAD §11) are unchanged: SI-1 = `src/retinaseg`, SI-4 = `interfaces/web_app`, SI-5 = `interfaces/slicer_extension`.
