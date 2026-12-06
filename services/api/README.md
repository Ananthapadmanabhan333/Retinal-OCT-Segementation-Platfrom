# services/api: RLS platform backend (ADR-0018)

> **RESEARCH USE ONLY.** Localhost deployment. Local accounts with RBAC (OIDC-ready), PostgreSQL,
> content-addressed file storage, a hash-chained audit log. It does not claim conformity with
> ADR-0012, PDPA or any medical-device standard. Never process identifiable patient data with it.

Package `rls_api` (workspace member of the root uv project) imports the `retinaseg` engine.
Clients (web app, 3D Slicer extension) never do.

## Setup

1. **PostgreSQL 17** on localhost. On the reference machine it was installed with
   `winget install PostgreSQL.PostgreSQL.17 --version 17.11-5`, and
   `listen_addresses = 'localhost'` was set. Create an application role without superuser
   rights, and two databases:

   ```sql
   CREATE ROLE rls_app LOGIN PASSWORD '<generated>' NOSUPERUSER NOCREATEDB NOCREATEROLE;
   CREATE DATABASE rls OWNER rls_app;
   CREATE DATABASE rls_test OWNER rls_app;
   ```

2. **Secrets** in the git-ignored `.env` at the repository root (never commit them):

   | Variable | Meaning |
   |---|---|
   | `RLS_DATABASE_URL` | `postgresql+psycopg://rls_app:<password>@localhost:5432/rls` |
   | `RLS_TEST_DATABASE_URL` | same for `rls_test`. Tests **drop and re-create** its schema |
   | `RLS_SESSION_SECRET` | ≥ 32 random characters. It also encrypts TOTP secrets at rest, so changing it invalidates enrolled MFA |
   | `RLS_DATA_KEY` | AES-256 key (`rls-api keygen`) encrypting every stored blob. **Required**; escrow it |
   | `RLS_BACKUP_KEY` | A different key for backups; escrow it |

   Optional: `RLS_TLS_CERT` / `RLS_TLS_KEY` (HTTPS listener with HSTS; required for remote
   binding), `RLS_DATA_KEYS_OLD` (key rotation), `RLS_API_DATA_DIR` (default `data/api`, git-ignored), `RLS_API_HOST` /
   `RLS_API_PORT` (default `127.0.0.1:8765`), `RLS_API_DEVICE` (`auto`, `cpu` or `cuda`),
   `RLS_COOKIE_SECURE=1` behind HTTPS, and `RLS_WEB_DIR` to serve the built web app
   same-origin.

3. **Schema and first administrator**:

   ```bash
   uv run --frozen rls-api migrate
   ```

   ```bash
   uv run --frozen rls-api create-admin --username admin --display-name "Administrator"
   ```

   The password is prompted, never passed as an argument. The administrator must change it and
   enrol MFA at first sign-in. For local development only,
   `services/api/scripts/seed_dev_users.py` creates one account per role. Their random
   temporary passwords go to `data/api/dev-credentials.txt` (git-ignored).

## Operations (RLS-OPS-001)

| Command | Purpose |
|---|---|
| `rls-api status` | Schema revision, audit-chain check, encryption at rest, TLS |
| `rls-api keygen` | Print a new random key |
| `rls-api encrypt-blobs` | Encrypt legacy plaintext blobs / re-encrypt after key rotation (verified) |
| `rls-api backup --out DIR`, `verify-backup DIR` | Encrypted, HMAC-signed backup of database and blob store |
| `rls-api restore DIR --database-url URL --data-dir DIR` | Verified restore into a test or new empty database |
| `rls-api retention report`, `retention purge [--apply]` | Record ages vs policy; purge transient data only |
| `rls-api inference` | Internal GPU inference service (ADR-0021); serves only the approved champion |
| `rls-api model status`, `model rollback --to ID --statement …` | Champion and deployability; audited rollback when the UI is unavailable |
| `rls-api migrate --grant-app-role ROLE` | Migrations as the schema owner, then least-privilege grants for the app role |

Deployment settings (ADR-0021): `RLS_INFERENCE_URL` + `RLS_INFERENCE_TOKEN` (API uses the
inference service), `RLS_METRICS_TOKEN` (enables `/metrics` for Prometheus),
`RLS_BEHIND_PROXY=1` (TLS ends at nginx), `RLS_DATABASE_PASSWORD(_FILE)`, `RLS_COMPONENT`,
`RLS_REPO_ROOT`, `RLS_LOG_LEVEL`. Every secret can be given as `<NAME>_FILE` (Docker secrets).
Container deployment: [deploy/README.md](../../deploy/README.md).

## Run

```bash
uv run --frozen rls-api serve
```

```bash
uv run --frozen rls-api worker
```

The worker runs queued training and evaluation jobs one at a time. It waits while another
process uses the GPU. `rls-api status` prints the schema revision and checks the audit chain.
The OpenAPI documentation is at `http://127.0.0.1:8765/api/v1/docs`.

Before the first `uv sync` after this change, call it as
`PYTHONPATH=services/api/src uv run --frozen --no-sync python -m rls_api <command>`.

## Security model

- **Passwords:** Argon2id, policy of ≥ 12 characters, not containing the user name, not on a
  common-password list. Lockout after 5 failures for 15 minutes. The response for a wrong user
  name and a wrong password is the same.
- **Sessions:** a random token in an `HttpOnly; SameSite=Strict; Path=/api` cookie, stored only
  as SHA-256. 30-minute idle and 12-hour absolute timeouts. A new session is created at each
  sign-in. Changing the password signs out every other session.
- **Sign-in stages:** password → MFA code (if enabled) → forced password change → mandatory MFA
  enrolment (administrators). Until the last step the session can only call the endpoints that
  complete it.
- **CSRF:** every mutating cookie-authenticated request must send the session's
  `X-CSRF-Token`.
- **MFA:** TOTP (RFC 6238), secret encrypted at rest (Fernet), replay of a used code refused.
- **API tokens** (3D Slicer): `Authorization: Bearer rls_…`, SHA-256 stored, shown once, can
  expire and be revoked. A token cannot create tokens. It acts with its owner's roles.
- **RBAC:** endpoints check permissions (`image:upload`, `annotation:review`, …), never role
  names. Roles: viewer, annotator, reviewer (clinical), ml_engineer, auditor, admin.
- **Two-person rule:** only the author submits. Only a *different* user with
  `annotation:review` approves or requests changes, and must give a statement of at least 10
  characters.
- **Records:** images, predictions, annotations, review events and the audit log are
  append-only. PostgreSQL triggers reject `UPDATE`, `DELETE` and `TRUNCATE`. The audit log is
  hash-chained, and appends are serialised with an advisory lock. Blobs are content-addressed
  and create-only.
- **Uploads:** chunked, offset-checked, size-limited, SHA-256-verified, owner-bound. The format
  is declared by the client, and the content is parsed by SimpleITK. DICOM is refused. Original
  file names are not stored.
- **Responses:** JSON errors `{"error", "detail", "fields"}`, no stack traces,
  `Cache-Control: no-store`, `nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`.
  Pages of the served web app carry a strict CSP.

## API (`/api/v1`)

| Area | Endpoints |
|---|---|
| Health | `GET /health` (public, minimal) |
| Auth | `POST /auth/login`, `/auth/mfa/verify`, `/auth/password`, `/auth/mfa/setup`, `/auth/mfa/enable`, `/auth/logout`. `GET /auth/me`. `GET/POST/DELETE /auth/tokens`. `GET/PUT /me/preferences` |
| Users | `GET /roles`. `GET/POST /users`. `PATCH /users/{id}`. `POST /users/{id}/reset-password`, `/unlock`, `/reset-mfa`, `/revoke-sessions` |
| Uploads | `POST /uploads`. `PUT /uploads/{id}?offset=`. `GET /uploads/{id}`. `POST /uploads/{id}/complete` |
| Images | `POST /images` (optional `subject_pseudonym`). `GET /images?q=&limit=&offset=`. `GET /images/{id}`. `GET /images/{id}/bscans/{k}.png`. `GET /images/{id}/file`. `PUT /images/{id}/subject` (`subject:assign`; a change needs a reason) |
| Predictions | `POST /images/{id}/predictions`. `GET /predictions/{id}`. `/labels`, `/uncertainty?kind=` (NRRD). `/bscans/{k}/labels.png`, `/bscans/{k}/uncertainty.png?kind=` |
| Annotations | `POST /images/{id}/annotations` (label volume upload). `POST /images/{id}/annotations/edits` (per-B-scan PNG edits). `GET /images/{id}/annotations`. `GET /annotations/{id}` (`/labels`, `/bscans/{k}/labels.png`). `POST /annotations/{id}/submit` (`acknowledge_warnings` when quality warnings exist), `/approve`, `/reject`. `GET /reviews?status=` |
| Human in the loop (ADR-0019) | `GET /annotations/{id}/history`, `/comparison?against=original\|parent`, `/quality`, `/boundaries`, `/events`. `GET /predictions/{id}/review-regions?top=&segment=&kind=`. `GET /images/{id}/ground-truth` |
| Learning queue | `GET /learning-queue?status=` (`learning:read`). `POST /learning-queue/{id}/withdraw` (`learning:manage`, reason). `GET /learning-queue/manifest` (queued entries only, audited) |
| Catalogue | `GET/POST /datasets`, `GET /datasets/candidates`, `GET /datasets/{id}` (integrity check). `GET/POST /models`, `GET /models/candidates`, `GET /models/active`, `POST /models/{id}/activate` (approved models only), `/rollback`, `/retire` |
| Model governance (ADR-0020) | `POST /learning-runs` (`learning:manage`; snapshots the queue, queues a `learn` job). `POST /models/{id}/gates` (`model:manage`; queues a `gates` job against the champion). `GET /models/{id}/lifecycle` (lineage, events, gate reports, approval blockers). `GET /gate-reports/{id}`. `POST /models/{id}/approve`, `/reject` (`model:approve`, second person, statement, policy acknowledgement) |
| Jobs | `GET /jobs/configs`. `GET/POST /jobs`. `GET /jobs/{id}`, `/log`. `POST /jobs/{id}/cancel`. `GET /system/compute` |
| Experiments | `GET /experiments`, `/experiments/{run}`, `/experiments/{run}/report`. `GET /reports`, `/reports/view?id=`, `/reports/asset?path=` |
| Governance | `GET /dashboard`. `GET /audit` (filters, cursor paging). `GET /audit/verify`. `GET /audit/export.csv`. `GET/PUT /settings/system` |

### Champion and challengers (ADR-0020)

- Exactly one model is the **champion** (active). A new model becomes active only after:
  1. a gate run against the current champion that **passed** (`learn gates`: non-inferiority
     on the locked gate set, forgetting, per layer, per diagnosis group, correction holdout,
     calibration, per-image regression, functional regression tests);
  2. **approval** by a second person with `model:approve` (clinical reviewer), who is neither
     the registrar nor whoever requested the training, with a statement and, while the gate
     policy is `provisional`, an explicit acknowledgement of that;
  3. **activation** by someone with `model:manage`.
- Learning and gate jobs only register candidates and store reports. **Nothing is deployed
  automatically.**
- **Rollback** re-activates a model that was approved (or legacy-active) and active before.
- `model_events` and `gate_reports` are append-only. Migration `0003_model_lifecycle` adds them
  and records an already-active model as "activated before ADR-0020 gates".
- Run the worker (`python -m rls_api worker`) for `learn` and `gates` jobs. It waits while
  another process uses the GPU.

### Corrections, ground truth and the learning queue (ADR-0019)

- Every save is a new immutable version with a `revision` number, its parent, the **original
  prediction** it descends from and that prediction's model version. Nothing is overwritten.
- Each version stores a quality report (`qc-v1`). Blocking problems (values outside the band
  range, an empty volume, wrong geometry) refuse the save with 422. Warnings (unlabelled pixels
  inside the retina, layer order, fragmented layers, no retina) must be acknowledged at submit,
  or the submit returns 409.
- **Ground truth is the most recently approved version of an image, and nothing else.** Drafts,
  versions awaiting review, rejected versions and older approvals are never ground truth.
- On approval the version is evaluated against `learning-v1` (approved, pseudonym recorded,
  quality checks passed or acknowledged, dataset provenance known). The outcome is an
  append-only queue entry, `queued` or `ineligible` with reasons. A newer approval supersedes
  the older entry. Nothing trains automatically.
- Review regions are rule-based findings plus a **ranking** of segments by mean model
  uncertainty. There is no threshold: no cut-off has been validated.
- Migration `0002_hitl_annotation` adds the columns and tables. `0001` is frozen as the original
  schema dump, so existing databases upgrade without drift.

Label files and PNGs use **value = band + 1, 0 = unlabelled**. Uncertainty files hold
normalised predictive entropy or mutual information (0..1), which is model uncertainty, not
clinical certainty. B-scans with no predicted retina report `null` statistics, not a number.

## Tests

All of these run with the rest of the suite (`uv run pytest`):

- `tests/integration/test_platform_api.py`: PostgreSQL test database, untrained test model,
  synthetic phantoms. Covers the sign-in stages, MFA (replay refused, setup idempotent), CSRF,
  cookie flags, lockout, RBAC, validation errors, user management, the full upload → inference
  → web edit → two-person review workflow, upload edge cases, API tokens, datasets, jobs,
  experiments, path-traversal refusals, settings, the append-only triggers, audit export and
  verification, and migration drift.
- `tests/integration/test_hitl_annotation.py`: revision chains with byte-identical parents,
  database refusal of `UPDATE`/`DELETE`/`TRUNCATE`, comparison and boundary consistency, quality
  gating and acknowledgement, ground truth limited to the latest approval, learning-queue
  eligibility, supersession, withdrawal and manifest, RBAC, review regions and audit records.
- `tests/unit/test_annotation_qc.py`: boundaries, layer order, fragments, holes, comparison.
- `tests/integration/test_model_governance.py`: no activation without passed gates and a
  second person's approval, policy acknowledgement, requester and registrar refused as approver,
  gate reports tied to the champion of their time, rollback limits, learning-run snapshot and
  export bundle, append-only lifecycle records, audit.
- `tests/integration/test_slicer_client.py`: the 3D Slicer client library against a live
  server.
