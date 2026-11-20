# data/

Local data area. **Everything here except this README and the `.gitkeep` files is git-ignored.** Patient data, datasets and derived files must never be committed (Risk S-01). A pre-commit guard also blocks medical-image file types.

| Directory | Contents | Rules |
|---|---|---|
| `raw/<source_id>/` | Downloads exactly as obtained + `ACQUISITION.json` (URL, licence, commercial-use status, checksums) + `extracted/` or `parts/` | **Never modified.** Each dataset needs a datasheet in `docs/datasets/` *before* use |
| `processed/<dataset>/<version>/` | `index.json` (metadata only: hashes, geometry, provenance, licence flags) and `validation_<split>.json` | Create-only. Reproducible from `raw/` + code version |
| `splits/<dataset>/<version>/<split_id>/` | `manifest.json` + `train.csv` / `val.csv` / `test.csv` (group-level, leakage-checked) | Immutable. A new split is a new directory |
| `reports/<dataset>/` | Visual inspection HTML (**contains research-only patient images**) | Never distribute |

## How to (re)create

```bash
uv run retinaseg dataset sources
```

```bash
uv run retinaseg dataset acquire oct5k_annotations
```

```bash
uv run retinaseg dataset acquire rasti2018_images_old
```

Extraction uses 7-Zip, with the archive password read from `RLS_RASTI2018_ARCHIVE_PASSWORD`. The password is published on the provider page and is never stored in the repository. Procedure: [docs/datasets/oct5k.md](../docs/datasets/oct5k.md).

```bash
uv run retinaseg dataset oct5k-build --seed 20261121
```

**Licence status:** OCT5k annotations are CC0. The Rasti images carry **no licence**, so everything derived from them is **research-only** (owner decision 2026-11-21).
