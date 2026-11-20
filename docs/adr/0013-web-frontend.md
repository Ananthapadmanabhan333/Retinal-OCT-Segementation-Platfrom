# ADR-0013: React + TypeScript + Vite + Tailwind with in-house canvas B-scan viewer

- **Status:** Accepted
- **Approved:** 2026-11-20 — approved by the project owner (recorded from chat approval; formal sign-off by named approvers still required under document control)
- **Date:** 2026-11-20
- **Deciders:** TBD (Technical Lead, Frontend Lead)
- **Related:** FR-WEB-001…003, FR-ANN-001…005; Risk H-11

## Context

The stack specifies React, TypeScript, and Tailwind. The core UI need is 2D B-scan viewing with high-performance mask/uncertainty overlays and pixel/boundary editing. General DICOM viewers (e.g. Cornerstone3D/OHIF) are strong for radiology series but add weight and complexity that 2D OCT B-scan annotation may not need.

## Decision

1. **React + TypeScript (strict) + Vite + Tailwind CSS**, TanStack Query for server state, React Router.
2. **Typed API client generated from the FastAPI OpenAPI schema.** CI fails if the generated client is out of date.
3. **In-house viewer**: HTML Canvas 2D first (WebGL if profiling shows a need) with layered rendering (image, mask, uncertainty, guidance clicks), zoom/pan, windowing, per-layer visibility, brush/eraser/boundary tools, undo/redo stack. Isolated in `apps/web/src/viewer/` with its own unit tests.
4. **Colour-blind-safe** layer palette and legends; model version and RUO status always visible.
5. Re-evaluate Cornerstone3D if DICOM-heavy or multi-modal viewing becomes a requirement.

## Alternatives considered

| Option | Pros | Cons | Why not chosen now |
|---|---|---|---|
| OHIF / Cornerstone3D | Rich medical viewer | Heavy; OCT B-scan editing not a primary use case; customisation effort | Revisit later |
| Next.js | SSR, routing | SSR not needed for an authenticated SPA; more server surface | Vite SPA is simpler |
| Plain CSS / component library only | — | Stack specifies Tailwind | — |

## Consequences

- Positive: full control over safety-relevant display behaviour; lightweight.
- Negative: viewer engineering effort; must test rendering correctness (overlay alignment).
- Follow-up: overlay-alignment tests using synthetic fixtures with known boundaries.

## Regulatory / safety impact

Display correctness and clarity are use-error risk controls (H-11, H-04). Usability evaluations per IEC 62366-1.
