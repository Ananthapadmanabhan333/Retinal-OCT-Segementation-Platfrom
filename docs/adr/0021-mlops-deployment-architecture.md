# ADR-0021: MLOps and deployment architecture (containers, inference service, observability)

- **Status:** Accepted
- **Approved:** 2026-11-21. The project owner approved:
  - a separate GPU inference service;
  - Prometheus + Grafana for monitoring;
  - in-platform error tracking (no hosted SaaS);
  - building and testing Docker images on the development machine.
- **Date:** 2026-11-21
- **Related:**
  - ADR-0008 (storage), ADR-0010 (model registry), ADR-0011 (job queue, Redis deferred);
  - ADR-0014 (deployment topology), ADR-0018 (platform), ADR-0020 (champion–challenger);
  - RLS-SEC-001, RLS-OPS-001.

## Context

The platform runs natively on one Windows workstation. Enterprise (hospital) deployment needs:
- separable, reproducible services, with GPU work isolated;
- monitoring of the API, the GPU and the jobs;
- logs and error tracking that keep personal data on site;
- backup, recovery and rollback procedures;
- the guarantee that an unapproved candidate model is never deployed.

ADR-0014 already fixed the topology: OCI containers, on-premises first, Singapore-region cloud
where required, and Docker Compose for single-site pilots.

## Decision

1. **Services** (one runtime image built from `uv.lock` for the Python services):

   | Service | Image | Network | GPU | Notes |
   |---|---|---|---|---|
   | `web` | nginx + built React app | frontend + backend | – | TLS termination, security headers, rate limits; the only user-facing port |
   | `api` | rls-runtime | backend | – | `RLS_BEHIND_PROXY=1`; CPU only when the inference service is used |
   | `inference` | rls-runtime | backend | yes | Internal only; token-authenticated; serves **only the approved champion** |
   | `worker` | rls-runtime | backend | yes | Training, learning and gate jobs from the PostgreSQL queue |
   | `postgres` | postgres 17 | backend | – | Owner role for migrations, least-privilege app role (closes G-02 in containers) |
   | `migrate` | rls-runtime | backend | – | One-shot: migrations + grants |
   | `prometheus`, `grafana` | upstream | backend (+frontend for Grafana) | – | Self-hosted, telemetry disabled |
   | `dcgm-exporter` | NVIDIA | backend | yes | Optional, Linux GPU hosts |
   | `backup` | rls-runtime | backend | – | One-shot: encrypted, signed backup |

2. **Redis is not introduced.** No ADR-0011 trigger is met: the PostgreSQL job queue is
   sufficient, and rate limiting is per process. Redis is reconsidered if the API runs as
   several replicas, which would need shared rate-limit state.
3. **File storage:**
   - the encrypted blob store is a named volume;
   - checkpoints, engine data and reports are host folders, read-only except for the worker;
   - backups go to a host folder that is copied off-host.
   - A later object-storage backend (Singapore-region bucket or on-prem S3-compatible store)
     replaces the volume behind the same `BlobStore` interface.
4. **Inference service:**
   - The API sends the volume and the model id it expects.
   - The service checks in PostgreSQL that this model is the active champion, that its
     weights hash matches, and that it was approved under ADR-0020 or recorded as
     pre-ADR-0020 legacy. Otherwise it refuses with 409.
   - The API applies the same check in process (`check_deployable`).
   - The database also refuses two active models (unique constraint).
5. **Observability:**
   - Prometheus metrics are implemented in-house (no new SOUP) and require a bearer token.
   - Labels are route templates, statuses, components and model versions; never ids or
     personal data.
   - Logs are JSON on stdout with request ids, with no bodies or query strings.
   - Unhandled errors are grouped by fingerprint in `error_events`, keeping code locations and
     a scrubbed message. They are shown on the web Operations page and in Grafana.
6. **Secrets:**
   - Docker secrets files are read through `*_FILE` variables. Database passwords are passed
     as connect arguments, never in URLs.
   - Each service gets only the secrets it needs; the inference service gets no storage keys.
7. **Model rollback:**
   - Rollback is an audited lifecycle transition (web, or `rls_api model rollback`).
   - The inference service reloads on its next request, because it checks the champion on
     every call.
   - Releases are image tags. Database migrations are forward-only, so restoring a backup is
     the rollback path for a failed schema upgrade.

## Cloud (future)

Not all workloads go to the cloud.
- Default: everything on the hospital's premises.
- Where a customer requires cloud hosting, use a **Singapore region** of a major provider. The
  same containers run on VMs or Kubernetes with managed PostgreSQL in the same region,
  encrypted block or object storage, and GPU instances for inference.
- Training may stay on-premises while inference runs in the cloud, or the reverse; data
  flows follow RLS-DPA-001 §4 and need a transfer assessment.
- No foreign SaaS receives personal data: not logs, error traces, metrics or support access.

## Alternatives considered

| Option | Why not chosen |
|---|---|
| Inference inside the API | Couples web traffic to GPU memory; cannot scale or place separately |
| Hosted error tracking (Sentry SaaS) | Stack traces can carry personal data abroad (PDPA transfer limitation) |
| Self-hosted GlitchTip/Sentry | Another stack to operate and secure; in-platform grouping is enough now |
| Kubernetes now | Not needed for single-site pilots (ADR-0014); Compose first |
| Redis job queue | No ADR-0011 trigger met |

## Consequences

- Positive:
  - Separable, reproducible services; GPU isolation.
  - Least-privilege database roles in containers.
  - Monitoring and alerting without telemetry leaving the site.
  - The deployment rule is enforced in two places plus the database.
- Negative:
  - Large runtime image (CUDA PyTorch).
  - Docker Desktop licensing on Windows workstations (RLS-RSK-001 P-13).
  - GPU containers need Linux or WSL2 with the NVIDIA toolkit.
- Follow-up:
  - Image signing and an SBOM per image.
  - Alertmanager with an on-site receiver.
  - Object-storage backend.
  - Installation qualification procedure.

## Regulatory / safety impact

Implements risk controls for H-10 (wrong model version) and H-03 (unvalidated model change) at
deployment level. Logs and metrics are designed to carry no personal data, so the PDPA transfer
limitation is not engaged by monitoring. Research Use Only; this is not a clinical deployment.
