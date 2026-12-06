# Changelog

All notable changes to this project. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
The project has no released version yet. Everything is **Research Use Only**.

Entries say what was **built**. Whether each item is tested, validated or still incomplete is
recorded in the audit readiness matrix ([docs/audit/README.md](docs/audit/README.md)), not
here.

## [Unreleased]: working tree after `aa6fcf7` (not committed)

### Added

- **Research platform (ADR-0018).**
  - FastAPI with PostgreSQL;
  - local accounts, MFA (TOTP), role-based access control;
  - append-only, hash-chained audit log;
  - resumable hashed uploads;
  - PostgreSQL job queue and GPU job worker;
  - dataset, model and experiment catalogues;
  - Alembic migrations `0001`–`0002`.
- **React web application** (`interfaces/web_app/`): upload, segmentation, uncertainty
  display, correction tools, review, datasets, models, training, experiments, users, audit
  and settings.
- **Human-in-the-loop correction workflow (ADR-0019).**
  - Immutable annotation revisions and quality checks;
  - comparison with the model output;
  - two-person approval;
  - a learning queue of approved, pseudonymised corrections.

  Slicer extension: sign-in with personal access tokens.
- **Controlled continual learning (ADR-0020).** Engine package
  `src/retinaseg/continual_learning/`:
  - correction-set ingestion;
  - training-data validation and leakage checks (exact plus near-duplicate, including mirrored
    images);
  - full retraining, fine-tuning and fine-tuning with a stratified replay buffer;
  - checkpoints with lineage;
  - validation gates;
  - paired volume-cluster bootstrap;
  - pre-registered study runner and report.

  CLI: `retinaseg learn run | gates | study`. Configs:
  - `configs/continual/oct5k-dme-incremental.yaml` (pre-registered);
  - `configs/continual/platform-learning.yaml`;
  - `configs/governance/gate_policy.yaml` (`gp-0.1`, **provisional**);
  - `configs/governance/retention_policy.yaml` (`rp-0.1`, draft).
- **Champion–challenger governance in the platform.** Migration `0003`:
  - model lifecycle;
  - append-only model events and gate reports;
  - single active model.

  Plus approval (two-person rule), rejection, activation, rollback and retirement; learning
  runs from the approved-corrections queue; gate jobs. Web pages: model lifecycle and
  learning-run start.
- **Security and regulatory-readiness review (RLS-SRR-001).**
  - Encryption at rest of stored images and labels (AES-256-GCM, chunked, `RLSE` format; key
    rotation through a keyring).
  - Encrypted, HMAC-signed, verifiable backups and restore: `rls_api backup | verify-backup |
    restore`.
  - Retention report and transient-data purge.
  - Authentication hardening: sign-in throttling per user and per IP, MFA attempt budget,
    session rotation after MFA, narrow API tokens.
  - Audited permission denials.
  - Documents 09–16: security architecture, threat model, data-protection assessment,
    regulatory classification assessment, software quality, operations, incident response,
    review summary. Risk register v0.2.
- **MLOps and deployment (ADR-0021).**
  - Separate inference service (`rls_api inference`): internal token; serves only the approved
    champion.
  - Prometheus metrics, JSON logs with request IDs, `error_events` table (migration `0004`),
    GPU metrics.
  - Docker runtime and web (nginx, TLS) images; Compose file with `gpu`, `gpu-metrics` and
    `ops` profiles.
  - Least-privilege database roles (`rls_owner` and `rls_app`).
  - Prometheus alerts and a Grafana dashboard; `deploy/README.md` (RLS-DEPLOY-001).
- **Research and engineering audit (RLS-AUD-001).**
  - `docs/audit/`;
  - validation-only metrics script `scripts/audit_validation_metrics.py`;
  - results in `reports/audit/validation_metrics.json`.

### Changed

- Validation and evaluation run one B-scan at a time (`EVAL_BATCH_SIZE = 1`) after a CUDA
  out-of-memory failure on the 8 GB GPU. Scores are per image, so results do not change.
- Backend modules `db.py`, `store.py`, `inference.py` and `volumes.py` moved into the `db/` and
  `services/` packages. `tests/integration/test_api_slice.py` was superseded by
  `test_platform_api.py`.
- Training checkpoints started by a platform job record the job id in their lineage, so the
  person who requested the training cannot approve the resulting model.

### Fixed (phase-gate review, 2026-11-21)

**Engine:**
- The mixture sampler under- or over-sampled small sources. Fixed before any valid
  full-retraining run; the deviation is recorded in `study_state.json`.
- The per-image gate ignored images whose Dice was undefined (NaN).
- The calibration gate passed on a single volume.
- The time gate used evaluation wall time instead of a benchmark.
- The gate job did not check the candidate's lineage against the champion and correction set.
- The study did not refuse training after the test split was opened.
- The audit script loaded the test-split tensors into memory (no prediction or metric was
  computed on them; see `docs/audit/03` §5.5).

**Backend:**
- An approval given against an earlier champion could still be used to activate (H1).
- Withdrawn or no-longer-approved queue entries could be exported for training (H2).
- MFA verification ignored an existing lock, left parallel pending sign-ins alive, and counted
  failures non-atomically (M4).
- A crashed worker left jobs `running` and plaintext export bundles on disk. Jobs are now
  failed and cleaned. An orphan reaper checks whether the worker process is still alive (M1).
- Database errors could store row values (for example pseudonyms) in `error_events`. SQL
  parameters are now hidden (M3).
- Inference blocked the inference service's event loop (M5).
- Concurrent blob writes could collide on one temporary name (M6).
- Concurrent activations returned 500 instead of 409.
- The rate limiter's memory bound did not drop idle keys.
- Backup verification exempted `manifest.json` in any folder, not only the backup root.
- The TLS status flag claimed TLS behind a proxy without secure cookies.
- The experiment-tracking database was copied as a raw file during backups. It now uses
  SQLite's online backup.

**Deploy and clients:**
- Compose could not start: the API's database-transport check refused the `postgres` host.
  PostgreSQL now runs with TLS, using a deployment CA from `init_secrets.py`; clients use
  `sslmode=verify-full`, and plaintext network connections are refused by `pg_hba`.
- The API data directory in the image was not writable by the service user.
- The Content-Security-Policy blocked the browser's WebAssembly upload hashing. It now allows
  `'wasm-unsafe-eval'` (WebAssembly compilation only; `eval()` stays blocked).
- Secret file modes made secrets unreadable to container users on Linux.
- The `InferenceDown` alert fired on CPU-only deployments.
- nginx returned 503 for rate limits (now 429). It throttled whole-volume B-scan loading, and
  dropped server-level security headers in some locations.
- Web:
  - dialogs moved focus back to the first field on every keystroke;
  - saving an unchanged user signed that user out;
  - the boundary tool edited the nearest column instead of the one under the pointer;
  - the slice index carried over between images;
  - the review panel kept state across versions;
  - manifest downloads could be revoked before they started.
- Slicer: an organisational CA can be supplied (`RLS_CA_FILE`). Verification cannot be turned
  off.

## [0.1.0.dev0]: `aa6fcf7`, `149ef9d`, `dcaf594` (2026-11-21)

### Added

- Phase 1 environment and repository foundation:
  - uv-locked, GPU-verified Python 3.11 environment;
  - config, provenance and ontology modules;
  - pre-commit guards against data and secrets.
- OCT5k dataset engineering pipeline: content-hashed version, group-disjoint stratified split,
  datasheet. The images are research-only.
- MONAI U-Net baseline and in-house U-Net and Attention U-Net (ADR-0016); controlled comparison
  runner; MC-dropout uncertainty evaluation.
- Localhost development API slice (ADR-0017) and 3D Slicer 5.12.4 extension.
