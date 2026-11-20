# ADR-0001: Record architecture decisions

- **Status:** Accepted
- **Approved:** 2026-11-20 — approved by the project owner (recorded from chat approval; formal sign-off by named approvers still required under document control)
- **Date:** 2026-11-20
- **Deciders:** TBD (Technical Lead, QA/RA)
- **Related:** NFR-DOC-001; ISO 13485 §7.3 (design changes); IEC 62304 §5.3

## Context

The product is intended to become regulated medical device software. Design decisions and their rationale must be traceable for design reviews, the Design History File, and change impact assessment. Decisions also need to survive team changes.

## Decision

Record every significant architectural decision as an ADR in `docs/adr/`, using the MADR-style template. ADRs are immutable once accepted. Changes are made by a new ADR that supersedes the old one. Each ADR includes a **Regulatory / safety impact** section.

"Significant" means: affects module boundaries, data model, security, safety-relevant behaviour, SOUP selection, or deployment topology.

## Alternatives considered

| Option | Why not chosen |
|---|---|
| Decisions in wiki / chat | Not version-controlled with code; weak traceability |
| Single large design document only | Rationale for individual decisions gets lost; hard to supersede selectively |

## Consequences

- Positive: auditable rationale; supports design reviews and change control.
- Negative: small overhead per decision.
- Follow-up: ADR approval becomes a phase-gate checklist item.

## Regulatory / safety impact

Supports design-change control and documentation of architectural design (IEC 62304 §5.3).
