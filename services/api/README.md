# services/api — RLS development API (ADR-0017)

> **RESEARCH USE ONLY.** Development backend: SQLite, local blob files, a static API key, a
> **self-declared** user name, synchronous inference, localhost only. It must not process
> identifiable patient data and is not the Phase 2 backend (ADR-0008, ADR-0011, ADR-0012).

Package `rls_api` (workspace member of the root uv project). It imports the `retinaseg` engine.
Clients (the 3D Slicer extension) never do.

## Run

From the repository root:

```bash
uv run --frozen python -c "import secrets; print(secrets.token_urlsafe(32))"
```

| Variable | Meaning | Default |
|---|---|---|
| `RLS_API_KEY` | shared API key, at least 16 characters (**required**; never commit it) | — |
| `RLS_API_MODEL` | path to a checkpoint manifest `checkpoints/<run>/best.json` (its `config.json` must sit next to it) | none (no inference; 503) |
| `RLS_API_DATA_DIR` | database and blob store | `data/api` (git-ignored) |
| `RLS_API_HOST` / `RLS_API_PORT` | bind address | `127.0.0.1` / `8765` |
| `RLS_API_DEVICE` | `auto`, `cpu` or `cuda` | `auto` |
| `RLS_API_ALLOW_REMOTE` | `1` allows binding a non-local address (isolated networks only) | off |

```bash
uv run --frozen rls-api
```

OpenAPI documentation: `http://127.0.0.1:8765/api/v1/docs`.

The weights file is verified against the manifest's SHA-256 at start-up. The model version
reported to clients is `architecture@first-12-hex-of-weights-hash`.

## Endpoints (`/api/v1`)

All except `health` need the headers `X-RLS-API-Key` and `X-RLS-User`.

| Method and path | Purpose |
|---|---|
| `GET /health` | status, API version, model loaded |
| `GET /models/current` | model version, weights hash, training dataset/split, ontology, label mapping, disclaimers |
| `POST /uploads` | start an upload: `size`, `sha256`, `kind` (`image`/`annotation`), `format` (`nrrd`, `nii`, `nii.gz`, `mha`, `tif`, `tiff`, `png`) |
| `PUT /uploads/{id}?offset=N` | send a chunk at the server's `received` offset (409 tells the client where to resume) |
| `GET /uploads/{id}` | upload status (`received`) |
| `POST /uploads/{id}/complete` | verify SHA-256, store content-addressed |
| `POST /images` | register an uploaded image (de-duplicated by content hash; geometry recorded) |
| `POST /images/{id}/predictions` | MC-dropout inference (`n_samples`, `seed`) |
| `GET /predictions/{id}` (`/labels`, `/uncertainty?kind=entropy\|mutual_information`) | metadata and NRRD files with the image's exact geometry |
| `POST /images/{id}/annotations` | new immutable annotation version from an uploaded label volume (geometry must match the image) |
| `GET /images/{id}/annotations`, `GET /annotations/{id}` (`/labels`) | versions, status history, files |
| `POST /annotations/{id}/submit` | author only: draft → submitted |
| `POST /annotations/{id}/approve` | different user, statement ≥ 10 characters: submitted → approved |
| `GET /audit/verify` | verify the hash-chained audit log |

Errors are JSON: `{"error": "...", "detail": "..."}`.

Label files use **value = band + 1, 0 = unlabelled**. Uncertainty files hold normalised
predictive entropy or mutual information (0..1). These are model uncertainty, not clinical
certainty.

## Tests

`tests/integration/test_api_slice.py` starts a real server on a random port with an
**untrained** tiny test model (`rls_api.devtools.make_untrained_checkpoint`, CPU) and uses
synthetic phantoms. Run it with the rest of the suite (`uv run pytest`).
