# 9. Software test report

Part of the audit RLS-AUD-001 ([index](README.md)). Test campaign: 2026-11-21, working tree
after `aa6fcf7` (uncommitted), reference machine described in
[02-methodology-dataset-setup.md](02-methodology-dataset-setup.md#4-experimental-setup).
**All test data is synthetic or public research data. No patient data.**

## 9.1 Summary

| Suite | Command | Result | Evidence |
|---|---|---|---|
| Python unit, integration, tooling and GPU tests | `uv run pytest tests --cov=retinaseg --cov=rls_api` | **383 passed, 0 failed, 0 skipped**; line + branch coverage **79 %** | `reports/audit/pytest-full.log`, `reports/audit/coverage.json` |
| Re-run after the lock fix (HITL, governance, platform API, authentication, security controls) | see §9.4 | **51 passed** | console, 2026-11-21 |
| Web: types | `npx tsc --noEmit` | no errors | console |
| Web: unit and component tests | `npx vitest run` | **23 passed** (2 files) | console |
| Web: production build | `npm run build` | built (JS 718 kB, 224 kB gzip) | console |
| 3D Slicer 5.12.4 functional tests | `uv run python interfaces/slicer_extension/scripts/run_slicer_tests.py` | **5/5 passed** | `reports/audit/slicer-tests.log` |
| Container stack, end to end (fresh stack) | `uv run python deploy/scripts/stack_smoke_test.py --project rls-verify --checkpoint …` | **30 passed, 0 failed, 0 skipped** | `reports/audit/stack_smoke.json`, `deploy/README.md` §10 |
| Lint and format | `uv run ruff check` / `ruff format --check` (src, services, tests, scripts, deploy, Slicer) | clean | console |
| Static types | `uv run mypy src services/api/src scripts deploy/scripts` and `mypy tests` (strict) | no issues (125 + 42 files) | console |
| Secret scan | `detect-secrets-hook --baseline .secrets.baseline` over 371 tracked and new files | clean, after removing a generated JUnit file (§9.5) | `reports/audit/detect-secrets.log` |

## 9.2 What the tests cover, by audit area

| Area | Tests (count) | What is checked |
|---|---|---|
| Backend APIs | `test_platform_api` (12), `test_hitl_annotation` (9), `test_model_governance` (9), `test_deployment` (7) | Upload, image, prediction, annotation, review, learning-queue, model and job endpoints against PostgreSQL |
| Frontend workflows | vitest (23): design-system components, label and boundary tools, upload format detection, dialog focus | **Components and logic only.** No browser end-to-end test; see §9.6 |
| 3D Slicer integration | Slicer functional tests (5), `test_slicer_client` (5), `test_slicer_lib` (15) | Volume export geometry, segmentation round trip, widget, end-to-end against a test server, client TLS and CA handling |
| Annotation persistence | `test_hitl_annotation`, stack smoke test | Immutable versions; parent linkage; quality checks; approval states; encrypted blobs; the latest approved version is ground truth |
| Model versioning | `test_model_governance`, `test_deployment`, stack smoke test | Hash-verified registration; lineage; gates tied to the champion; second-person approval; stale approvals refused; rollback; single active model; append-only history |
| Access control | `test_auth_hardening` (8), `test_security_controls` (13), governance and HITL tests | RBAC per role; MFA budget and lock; session rotation; narrow API tokens; revocation on role change; two-person rules; CSRF |
| Error handling | `test_observability` (6), `test_deployment` | Errors grouped without request data, database values hidden; 409/403/422 paths; orphaned jobs failed and cleaned |
| Data validation | `test_data_validation`, `test_annotation_qc`, `test_continual_learning` (20), `test_acquisition_schema` | Input formats and sizes; label ontology; layer order; leakage (exact, near-duplicate, mirrored); non-finite metrics |
| Security | `test_security_controls`, `test_operations_security` (4), `test_auth_hardening`, stack smoke test | Encryption at rest; key rotation; backup signatures; CSP; transport rules; DB TLS; no row locks on append-only tables |
| Backup and recovery | `test_operations_security`, `test_deployment`, stack smoke test | Encrypted backup; HMAC manifest; tamper detection; restore into an empty database with model artefacts. Container: backup and verify only |

## 9.3 Defects found and fixed in this phase gate

Found by three code reviews (engine, backend, clients and deploy) and by running the container
stack. Each fix has a test unless the row says otherwise.

| ID | Severity | Defect | Test |
|---|---|---|---|
| ENG-H1 | High | The mixture sampler distorted source proportions (the full-retraining arm of the study was invalid; run aborted and recorded) | `test_continual_learning` |
| BE-H1 | High | A stale approval, given against an earlier champion, could activate a model | `test_an_approval_is_void_once_the_champion_changes` |
| BE-H2 | High | Withdrawn queue entries could be exported for training | `test_learning_run_snapshots_the_queue_and_exports_a_valid_bundle` |
| DEP-H1 | High | The Compose stack could not start (database transport check); fixed with PostgreSQL TLS (verify-full) | stack smoke test |
| DEP-H2 | High | The API data folder was not writable in the image | stack smoke test |
| DEP-H3 | High | The CSP blocked WebAssembly hashing in the browser | stack smoke test (header) |
| WEB-H4 | High | Dialogs moved focus to the first field on every keystroke | `Dialog focus (review H4)` |
| DEP-H5 | High | On Linux, secrets were unreadable to container users | **No automated test**: documented; Docker Desktop ignores file modes |
| RUN-1 | High | Correction submit and approve failed under the least-privilege role (row lock on an append-only table) | `test_no_row_locks_on_append_only_tables`, stack smoke test |
| BE-M1, M3–M7 | Medium | Orphaned jobs and bundles; database values in error records; MFA lock handling; blocking inference; temporary-name collisions; requester missing from training lineage | reaper, error-scrubbing and MFA tests; M5/M6 by review only |
| BE-M2 | Medium | Backup consistency. The ordering is safe (dump first; content-addressed blobs). The tracking database now uses SQLite's online backup | by review |
| WEB/DEP Medium and Low | Medium/Low | User edits signing users out; nginx 503s and B-scan throttling; header inheritance; alert on CPU-only deployments; boundary column rounding; slice reset; panel state; download revoke; Slicer custom CA | tests where listed in CHANGELOG |
| RUN-2 | Medium | Prometheus did not start (invalid flag) | stack smoke test |

## 9.4 Disclosures about the test campaign itself

- **The GPU was not hidden from test runs.** On this Windows setup, `CUDA_VISIBLE_DEVICES=""`
  does not hide the GPU; `-1` does (verified). All earlier `pytest` runs in this phase,
  including the 383-test campaign, therefore used the GPU **alongside the continual-learning
  study**. This affects:
  - the study's epoch times (confounded);
  - not its accuracy (separate processes; the study did not fail).

  The 51-test re-run used `CUDA_VISIBLE_DEVICES=-1`.
- **Consequence: the study crashed.** At 2026-11-21 11:53:05Z (17:23 IST), at the end of the
  383-test run, the study's full-retraining round 1 failed in the backward pass:
  `cuDNN error: CUDNN_STATUS_EXECUTION_FAILED_CUDART`. The process hung until it was stopped.
  The timing points to GPU sharing with the test suite; the exact mechanism was not
  investigated. Handling:
  - the incomplete run folder was discarded;
  - the deviation is recorded in `study_state.json` (pre-edit copy kept);
  - the study resumed at 12:20Z with the identical protocol, reusing the hash-verified base
    model;
  - the test split was not accessed.

  About 40 minutes of GPU time were lost, plus the round-1 progress.
- **The host integration tests connect as the schema owner.** That is why they missed RUN-1.
  The test database login cannot create roles, so a least-privilege run on the host is not
  possible yet. The container smoke test is the check for this, together with the static
  guard.
- **`migrations/versions/0004_error_events.py` shows 0 % coverage.** Alembic loads migration
  files in a way the coverage tool does not trace. The migrations are exercised: every
  integration test migrates the test database to head.

## 9.5 Housekeeping during the campaign

- A JUnit XML file generated by pytest was flagged by the secret scanner. The flagged string
  was base64 Hypothesis metadata, not a credential, but the file also held the machine's host
  name, so it was deleted.
- Local user paths were removed from the audit logs.

## 9.6 Not tested

| Item | Why | What is needed |
|---|---|---|
| Browser end-to-end use of the web app (correction tools, review, models, operations pages) | The browser here does not trust the self-signed deployment certificate. The earlier attempt on the development server was blocked by a credentials-file read | Owner trusts the certificate or signs in; then a scripted browser pass (Playwright) |
| GPU inference service and worker in containers | GPU busy with the study | Run `--profile gpu` after the study |
| Restore from a container backup | Only on host | Run restore into a fresh `rls-restore` project |
| Annotation time, usability (IEC 62366-1) | No users, no protocol | Formative evaluation with clinicians **[Clinical]** |
| Load and concurrency beyond single-user bursts | Not in scope yet | Load test (k6 or Locust) |
| Linux host deployment | No Linux host | Linux CI or VM |
| Dependency vulnerability scan (Python, npm) | Not run in this phase | `pip-audit`, `npm audit` in CI |
