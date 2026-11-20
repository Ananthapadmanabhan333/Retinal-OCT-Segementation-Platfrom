# ADR-0006: Interactive refinement via click-guidance channels; MONAI Label not used as backbone

- **Status:** Accepted
- **Approved:** 2026-11-20 — approved by the project owner (recorded from chat approval; formal sign-off by named approvers still required under document control)
- **Date:** 2026-11-20
- **Deciders:** TBD (Technical Lead, ML Lead, Product)
- **Related:** FR-ANN-003/004, NFR-PERF-002; AQ-1; ADR-0003, ADR-0011

## Context

The product name says "Dynamic Interactive CNN". Experts must be able to steer the model, not only edit pixels by hand. Interaction must be fast (≈ sub-second) and must not change model weights at inference time (keeps the clinical model locked; ADR-0007). MONAI Label provides interactive segmentation (e.g. DeepEdit) with a server and a 3D Slicer plugin, but brings its own server, API, and data-store model.

## Decision

1. **Interaction model:** the network accepts optional **guidance channels** concatenated to the image: per-layer positive/negative click maps encoded as Gaussian heatmaps (or distance maps). With empty guidance it behaves as the automatic model.
2. **Training:** simulate clicks from reference annotations during training (iterative click simulation on error regions, following the DeepEdit/DeepIGeoS family of approaches). The automatic and interactive modes may share weights (one model, guidance optional) or be separate versions. This is decided by experiment in Phase 5 and recorded in the model lineage.
3. **Manual tools** (brush, eraser, boundary edit) are always available alongside AI refinement.
4. **Platform:** use **MONAI core** (networks, transforms, interactive-transform utilities where useful) but **not** the MONAI Label server as the product backbone. Our API owns auth, audit, versioning, and governance.
5. Interactive refinement **never updates weights**. Corrections become annotation versions that may later enter governed training (ADR-0007).

## Alternatives considered

| Option | Pros | Cons | Why not chosen |
|---|---|---|---|
| MONAI Label server + its Slicer plugin | Fast start; proven interactive workflows | Separate server, auth, and data model; governance/audit/versioning would need deep customisation; two backends to secure | Conflicts with single governed platform (ADR-0003) |
| Online weight updates per correction | "Learns" immediately | Unvalidated model changes in clinical use; regulatory issue; poisoning risk | Rejected for safety |
| Manual editing only | Simple | Not "interactive CNN"; slower annotation | Insufficient for product goal |
| Foundation interactive models (SAM-family) | Generic prompting | Not specialised to layer topology; licensing/size; governance of large SOUP | Possible future evaluation |

## Consequences

- Positive: one governed backend; interaction without changing the locked model; DeepEdit-style training is well documented.
- Negative: we implement click simulation and the interactive endpoint ourselves.
- Follow-up: Phase 5 spike on latency (AQ-1); usability testing of click interaction.

## Regulatory / safety impact

Keeps inference-time interaction separate from learning (important for HSA's AI change considerations, see RLS-REG-001 §3.3). AI-refined annotations must be labelled as AI-assisted in provenance (FR-ANN-007/010).
