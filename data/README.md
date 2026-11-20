# data/

Local data area. **Everything here except this README and the `.gitkeep` files is git-ignored.** Patient data, datasets and derived files must never be committed (Risk S-01). A pre-commit guard also blocks medical-image file types.

| Directory | Contents | Rules |
|---|---|---|
| `raw/<dataset>/` | Datasets exactly as obtained | **Never modified.** Each dataset needs a datasheet in `docs/datasets/` (source, licence, consent basis) *before* use |
| `processed/` | Canonical volumes/masks derived from `raw/` (content-addressed, create-only; ADR-0008) | Reproducible from `raw/` + code version. Never edited by hand |
| `splits/` | Dataset-version manifests with subject-level split assignments (ADR-0009) | Immutable. A new split is a new manifest |

No dataset has been selected or downloaded yet (Phase 1 decision D-2).
