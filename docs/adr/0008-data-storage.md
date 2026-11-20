# ADR-0008: PostgreSQL metadata + content-addressed immutable blob storage; NIfTI canonical volumes

- **Status:** Accepted
- **Approved:** 2026-11-20 — approved by the project owner (recorded from chat approval; formal sign-off by named approvers still required under document control)
- **Date:** 2026-11-20
- **Deciders:** TBD (Technical Lead)
- **Related:** FR-ING-004/005, FR-ANN-006, NFR-PRV-001; Risks H-07, H-08, S-01

## Context

Requirements: never overwrite data; full provenance; hash-verified integrity; images usable by MONAI (training) and 3D Slicer (display); relational queries over studies, annotations, datasets, models, and audit.

## Decision

1. **PostgreSQL** is the system of record for metadata, relationships, workflow state, model governance, jobs, and audit (no pixel data).
2. **Blob storage** is content-addressed: key = `sha256:<hex>`. Writes are create-only; an existing key is verified, never replaced. Deletion only through an audited retention procedure with reference checking.
   - Backends: local filesystem (dev), S3-compatible (prod), behind one `BlobStore` interface.
3. **Formats:**
   - Original de-identified source file stored as received.
   - Canonical OCT volume: compressed NIfTI `(n_bscans, H, W)` with spacing (µm), plus JSON sidecar metadata (device, scan pattern, laterality, axis convention version).
   - Masks: aligned NIfTI label volumes (`uint8`), label values mapped through the versioned ontology.
   - Uncertainty maps: NIfTI `float16/float32`.
4. **Axis convention** (versioned): axis 0 = B-scan index, axis 1 = axial depth (top = vitreous), axis 2 = lateral. Readers convert to it; every exporter converts from it. Laterality only from metadata.

## Alternatives considered

| Option | Pros | Cons | Why not chosen |
|---|---|---|---|
| Images in PostgreSQL (bytea/large objects) | One store | DB bloat; backup/perf issues | Not suitable for imaging volumes |
| Mutable file paths (e.g. `/study/123/mask.png`) | Simple | Overwrites possible; weak integrity | Violates never-overwrite principle |
| PNG per B-scan as canonical | Simple; viewable | Loses spacing; many files; not Slicer-native for volumes | NIfTI keeps spacing and volume structure. PNG used for web thumbnails/tiles only |
| DICOM as internal canonical format | Interoperable | Complex to write correctly; heavy | DICOM supported for import, and DICOM SEG export later |
| Orthanc/PACS as store | DICOM-native | Extra system; not all inputs are DICOM | Possible integration later |

## Consequences

- Positive: overwrite-proof by construction; deduplication; integrity verification is trivial.
- Negative: deletion (PDPA retention) needs reference-checked garbage collection; web viewer needs a tile/PNG rendering endpoint.
- Follow-up: retention/deletion procedure design (Phase 2); encryption at rest configuration.

## Regulatory / safety impact

Supports data integrity, provenance (GMLP), and risk controls for H-07/H-08 (spacing and orientation preserved and tested). Deletion procedure must satisfy PDPA retention limitation.
