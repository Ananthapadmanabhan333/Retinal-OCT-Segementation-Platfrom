# ADR-0002: Monorepo with uv (Python) and pnpm (JS) workspaces

- **Status:** Accepted — repository-layout parts superseded by ADR-0015 (2026-11-21); tooling decisions unchanged
- **Approved:** 2026-11-20 — approved by the project owner (recorded from chat approval; formal sign-off by named approvers still required under document control)
- **Date:** 2026-11-20
- **Deciders:** TBD (Technical Lead)
- **Related:** NFR-REP-002, NFR-MNT-001; RLS-REPO-001; Risks P-09, P-12

## Context

The system has a Python engine, Python services, a TypeScript web app, and a Python 3D Slicer extension. They must evolve consistently. A release must be identifiable by one version. The dev machine's global Python holds a CPU-only PyTorch and many unrelated packages, which makes reproducibility impossible without isolation.

## Decision

1. **Single monorepo** with the layout in RLS-REPO-001.
2. **Python:** a `uv` workspace (root `pyproject.toml`, members `engine`, `services/api`, `services/worker`), Python **3.11** pinned via `.python-version`, one committed `uv.lock`. PyTorch CUDA wheels come from the official PyTorch index, configured as an explicit uv index, so `uv sync` is reproducible.
3. **JavaScript:** a `pnpm` workspace (`apps/web`, generated API client) with committed `pnpm-lock.yaml`.
4. The **Slicer extension** is not part of the uv workspace. It runs in Slicer's own Python and has minimal dependencies (ADR-0003).
5. Never install project dependencies into the global interpreter.

## Alternatives considered

| Option | Pros | Cons | Why not chosen |
|---|---|---|---|
| Polyrepo (engine, api, web, slicer separate) | Independent release cycles | Version skew; harder traceability; cross-repo changes | Early-stage team benefits more from atomic changes |
| conda / mamba | Good CUDA handling | Not installed; slower; weaker lockfile story | uv present and sufficient since PyTorch wheels bundle CUDA |
| Poetry | Mature | Slower; workspace support weaker; not installed | uv covers needs |
| pip + requirements.txt | Simple | No proper lock/workspace | Reproducibility |

## Consequences

- Positive: one commit = one system state; reproducible environments; fast installs.
- Negative: CI must be path-aware to avoid running everything on every change.
- Follow-up: CI path filters; `scripts/check_env.py` to verify CUDA build.

## Regulatory / safety impact

Supports configuration management (IEC 62304 §8) and SOUP version control. The lockfile is the authoritative SOUP version list for Python.
