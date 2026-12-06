# Deployment guide

| Field | Value |
|---|---|
| Document ID | RLS-DEPLOY-001 |
| Version | 0.1 (Draft) |
| Status | Draft — for controlled research deployments only; **not** a clinical installation qualification |
| Date | 2026-11-21 |
| Related | ADR-0014, ADR-0020, ADR-0021, RLS-SEC-001, RLS-OPS-001, RLS-IRP-001 |

> Research Use Only. Nothing here deploys, selects or activates a model: inference serves only
> the champion that people approved and activated under ADR-0020.

## 1. Architecture

```mermaid
flowchart LR
  user[Browser / 3D Slicer] -- "HTTPS 8443" --> web[web: nginx<br/>TLS, SPA, rate limits]
  subgraph backend[internal network: no internet, no published ports]
    web --> api[api<br/>CPU]
    api -- "token, champion check" --> inf[inference<br/>GPU]
    api --> pg[(postgres<br/>owner + app roles)]
    inf --> pg
    worker[worker<br/>GPU: train, learn, gates] --> pg
    prom[prometheus] -. scrape .-> api
    prom -. scrape .-> inf
    prom -. scrape .-> dcgm[dcgm-exporter]
    graf[grafana] --> prom
  end
  admin[Operator] -- "127.0.0.1:3000" --> graf
  api --- vol1[(appdata: encrypted blobs)]
  worker --- vol2[(checkpoints, data, reports, mlruns)]
  backup[backup: one-shot] --> bk[(backups folder → off-host copy)]
```

Separation: frontend (`web`), API (`api`), GPU inference (`inference`), training workers
(`worker`), PostgreSQL (`postgres`), file storage (volumes and host folders), monitoring
(`prometheus`, `grafana`, `dcgm-exporter`). **Redis is not used** (ADR-0011/0021).

## 2. Where each workload runs

| Workload | Default (hospital on-premises) | Cloud option (Singapore region, only if the customer requires it) |
|---|---|---|
| Web + API | On-premises VM or server | Container service or VM in the Singapore region |
| GPU inference | On-premises GPU server | GPU instance in the Singapore region |
| Training / learning workers | On-premises GPU server (data stays on site) | Usually **stays on-premises**; cloud GPUs only with a transfer assessment |
| PostgreSQL | On-premises, local SSD, encrypted disk | Managed PostgreSQL in the same region, private networking, CMEK |
| File storage | Encrypted local volume | Object storage in the same region (future `BlobStore` backend) |
| Monitoring | On-premises (Prometheus, Grafana) | Same, inside the customer's account; never a foreign SaaS |
| Backups | Off-host copy inside the hospital | Second region **within Singapore** if offered, or the customer's own site |

## 3. Docker evaluation

| Aspect | Assessment |
|---|---|
| Reproducibility | Strong: the runtime image installs exactly `uv.lock` (incl. CUDA PyTorch); the web image installs exactly `pnpm-lock.yaml` |
| GPU | Needs a Linux host with the NVIDIA driver + NVIDIA Container Toolkit, or Windows with Docker Desktop on WSL2 |
| Image size | Runtime image is large (CUDA PyTorch wheels); shared by api, inference, worker, so stored once |
| Security | Non-root user, read-only root filesystem, dropped capabilities, `no-new-privileges`, internal network, Docker secrets |
| Licensing | Docker Desktop needs a paid subscription for larger companies (RLS-RSK-001 P-13); Docker Engine on Linux has no such limit |
| Verdict | **Suitable for single-site pilots** with Compose; Kubernetes when multi-site or high availability is needed |

## 4. Install (single host)

1. Prerequisites: Docker Engine (Linux) or Docker Desktop (licensed); for GPUs, the NVIDIA
   driver and Container Toolkit.
2. Secrets — generated locally, never printed, refused if they already exist:

   ```bash
   uv run python deploy/scripts/init_secrets.py
   ```

   **Escrow** `deploy/secrets/data_key.txt`, `backup_key.txt`, `session_secret.txt`
   (RLS-OPS-001 §2). Replace `tls_cert.pem`/`tls_key.pem` with an organisational certificate
   for any shared deployment.

   The script also creates a **deployment CA and a server certificate for the database**:
   `pg_ca.pem`, `pg_server_cert.pem`, `pg_server_key.pem`. PostgreSQL accepts network
   connections only over TLS (`hostssl`), and every service connects with
   `sslmode=verify-full`. The CA's private key is not kept: to renew, delete the three `pg_*`
   files and run the script again.

   On Linux, the secrets folder is `0700` and the files `0644`. Compose (non-swarm) secrets are
   bind mounts that keep the host mode, and the services run as other users (rls 10001,
   postgres 999, nginx 101). Only the folder keeps other host users out, so do not loosen it.
3. Settings: `cp deploy/.env.example deploy/.env` and edit (bind address, ports, folders).
   For GPU inference set `RLS_INFERENCE_URL=http://inference:8770`.
4. Build and start:

   ```bash
   docker compose -f deploy/compose.yaml --env-file deploy/.env build
   ```

   ```bash
   docker compose -f deploy/compose.yaml --env-file deploy/.env up -d
   ```

   ```bash
   docker compose -f deploy/compose.yaml --env-file deploy/.env --profile gpu up -d
   ```

   `migrate` runs once per start: migrations as `rls_owner`, then least-privilege grants
   for `rls_app` (SELECT/INSERT only on append-only tables, no ownership). Then run the
   end-to-end check (synthetic data, creates three test accounts):

   ```bash
   uv run python deploy/scripts/stack_smoke_test.py --checkpoint <run-folder>/best.json
   ```
5. First administrator:

   ```bash
   docker compose -f deploy/compose.yaml --env-file deploy/.env run --rm api create-admin --username admin --display-name "Administrator"
   ```

6. Model: copy the approved checkpoint folder into the checkpoints folder, register it in the
   web app, gate it against the current champion (if any), have it **approved by a second
   person**, then activate it. With no champion yet, the approver acknowledges that no gates
   applied (ADR-0020).

## 5. Monitoring

- **Grafana** at `http://127.0.0.1:3000` (admin password in `deploy/secrets/grafana_admin_password.txt`),
  dashboard *RLS platform*:
  - service health: API and inference up, champion present and version, refused inferences;
  - worker heartbeat, last backup age, error events, jobs;
  - API request rate by status, latency p50/p95, slowest routes, sign-in events;
  - inference count by outcome, inference time, GPU utilisation, memory and temperature
    (nvidia-smi from the inference host, or DCGM on Linux);
  - models by lifecycle status, jobs by status, unhandled errors.
- **Alerts** (`deploy/monitoring/alerts.yml`): API/inference down, 5xx rate, champion missing,
  inference refused, worker stale, backup overdue, new errors, sign-in abuse, GPU hot. Add an
  Alertmanager with an on-site receiver for paging.
- **Operations page** in the web app (`/operations`, `job:read`): champion and deployability,
  inference health, worker, GPU, jobs, last backup, encryption/TLS state, grouped errors.
- **Logs**: `docker compose logs <service>`; JSON lines with request ids. The proxy's request id
  is passed to the API, so one id follows a request through both logs.

## 6. Backup strategy

| What | How | Frequency |
|---|---|---|
| Database (all records, audit, lifecycle) | `pg_dump` encrypted with the backup key | Daily + before upgrades |
| Images, predictions, annotations | Encrypted blob store copied as is (data key) | Daily |
| Model artefacts of every registered model | Weights + manifest + config, hash-verified | Daily |
| Experiment tracking | `mlruns/mlflow.db` | Daily |
| Integrity | HMAC-signed manifest with every file hash, audit-chain head, record counts | Every backup |

```bash
docker compose -f deploy/compose.yaml --env-file deploy/.env --profile ops run --rm backup
```

Then copy `deploy/backups/rls-backup-<time>` **off-host** (encrypted already; still
access-controlled). Keep at least 7 daily, 4 weekly, 12 monthly copies, subject to the
retention policy (RLS-OPS-001 §4). Schedule with the host's scheduler (cron or Task
Scheduler). Restore drills are quarterly (RLS-OPS-001 §3.4).

## 7. Recovery

1. Stop the stack (`docker compose ... down`, keep volumes unless they are damaged).
2. Verify the backup: `... run --rm api verify-backup /backups/<name>` (mount the folder).
3. Restore into a **new, empty** database and data folder; the restore checks the signature,
   every file hash, the schema revision, the audit-chain head, record counts, every blob, and
   the model artefacts (`--models-dir`).
4. Point the stack at the restored database and volume; start; check `rls_api status`, the
   Operations page and Grafana.
5. Record the recovery as an incident or change (RLS-IRP-001).

Targets (proposed): RPO 24 h, RTO 1 working day.

## 8. Rollback procedures

### 8.1 Model rollback (most common)

A model can only return to service if it was approved and active before.

- Web: Models → select the previous champion → **Roll back to this**, with a reason.
- CLI (when the UI is down):

  ```bash
  docker compose -f deploy/compose.yaml --env-file deploy/.env run --rm api model status
  ```

  ```bash
  docker compose -f deploy/compose.yaml --env-file deploy/.env run --rm api model rollback --to <model-id> --statement "<reason, 10+ characters>"
  ```

The inference service checks the champion on every request, so the next prediction uses the
restored model; restart `inference` to free GPU memory at once. The change is an append-only
lifecycle event and an audit record.

### 8.2 Release (image) rollback

Releases are pinned image tags (`RLS_RUNTIME_IMAGE`, `RLS_WEB_IMAGE`). To roll back:

1. If the release ran a **database migration**, the schema is forward-only: restore the backup
   taken before the upgrade (§7), then start the previous tags.
2. Otherwise set the previous tags in `deploy/.env` and `docker compose ... up -d`.
3. Check `rls_api status`, the Operations page, and that the champion is unchanged.

### 8.3 Never deploy an unapproved candidate

Enforced in four places, none of which a deployment setting can override:
1. Activation requires an approved model (ADR-0020).
2. The API checks the champion's approval record before every inference.
3. The inference service repeats the check and refuses (409) anything else.
4. PostgreSQL allows only one active model (unique constraint); the app role cannot alter
   lifecycle history (append-only, least privilege).

## 9. Verification record

See §10, filled from the build and run on the development machine.

## 10. Container verification (2026-11-21)

**Host:**
- Windows 11, Docker Desktop 4.89.0, engine 29.7.2 (WSL 2 backend), NVIDIA runtime present;
- images `rls-runtime:dev` and `rls-web:dev` built from the working tree (`uv.lock`).

**Scope:**
- core profile only: postgres, migrate, api (CPU inference), web, prometheus, grafana;
- plus the `ops` backup job;
- **synthetic data only**: a generated layered volume and generated test accounts.

The `gpu` profile (inference service, worker) and `gpu-metrics` were **not** started: the
GPU was running the pre-registered continual-learning study.

| Run | Stack | Result | Notes |
|---|---|---|---|
| 1 | fresh `rls` | 26/30 | **Defects found:** submitting and approving a correction failed with `permission denied for table annotations`. A row lock (`FOR UPDATE`) needs UPDATE privilege, which `rls_app` lacks on append-only tables. The host integration tests connect as the schema owner, so they missed it. Also, the TLS check in the script queried Postgres without a password (a script bug). Earlier, Prometheus would not start (`--web.enable-lifecycle=false` is not a valid flag) |
| fix | | | Advisory transaction locks (`rls_api.db.locks.lock_record`) replace the two row locks on append-only tables. A static test (`test_no_row_locks_on_append_only_tables`) prevents regressions. Script and flag fixed |
| 2 | same `rls` | 30/30, of which 4 were vacuous | Governance checks passed only because the model was already active. The script now reports such checks as **skipped**, never as passed |
| 3 | fresh `rls-verify` | **30 passed, 0 failed, 0 skipped** | `reports/audit/stack_smoke.json` |

Checks in run 3, made through the TLS proxy unless noted
(`deploy/scripts/stack_smoke_test.py`):

- **Proxy and authentication:**
  - TLS with certificate verification;
  - CSP allows WebAssembly compilation only;
  - HSTS and frame headers present;
  - `/metrics` not exposed;
  - health endpoint answers;
  - wrong password refused;
  - sign-in as annotator, reviewer and ML engineer.
- **Model governance:**
  - the checkpoint is registered (hash-verified);
  - activation before approval is refused (409);
  - the ML engineer cannot approve (403);
  - second-person approval succeeds;
  - activation succeeds.
- **Annotation workflow:**
  - chunked, hash-checked upload;
  - image created (encrypted at rest);
  - segmentation with MC-dropout uncertainty on CPU, 5.3 s for a 4 × 128 × 96 volume;
  - 120 B-scan image requests in a burst, all served (no 429);
  - the correction is saved as a new version and submitted;
  - self-approval is refused (403);
  - the reviewer approves;
  - the correction enters the learning queue.
- **Inside the stack:**
  - every `rls_app` database connection uses TLS (TLS 1.3);
  - a plaintext connection is refused by `pg_hba`;
  - Prometheus scrapes the API with the bearer token;
  - Grafana is healthy;
  - the encrypted backup is written and verifies (signature and hashes, 10 files).

**Not verified in containers:**
- GPU inference service and worker;
- DCGM exporter;
- **restore** from a container backup (restore is tested on the host,
  `tests/integration/test_operations_security.py` and `test_deployment.py`);
- alert delivery (no Alertmanager);
- Linux file-permission behaviour of secrets (Docker Desktop ignores modes);
- browser use of the web app through the proxy. The browser on this machine does not trust
  the self-signed certificate. Trusting `deploy/secrets/tls_cert.pem` is an owner decision.

Stacks left on the machine:
- `rls`: stopped, volumes kept;
- `rls-verify`: stopped, volumes kept, so the study has the machine. Its synthetic test
  accounts are in the git-ignored `deploy/secrets/browser_test_accounts.json`. Restart with
  `docker compose -p rls-verify -f deploy/compose.yaml --env-file deploy/.env start`.

To remove a stack and its synthetic data, run
`docker compose -p <name> -f deploy/compose.yaml --env-file deploy/.env down -v`.
