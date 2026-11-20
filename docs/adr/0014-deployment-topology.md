# ADR-0014: Containerised deployment; on-premises first, Singapore-region cloud option; Linux production

- **Status:** Accepted
- **Approved:** 2026-11-20 — approved by the project owner (recorded from chat approval; formal sign-off by named approvers still required under document control)
- **Date:** 2026-11-20
- **Deciders:** TBD (Technical Lead, Management, QA/RA)
- **Related:** NFR-DEP-001, NFR-SEC-001; Risks S-06, P-12, P-13

## Context

Singapore healthcare customers often require patient data to remain on premises or within Singapore. The PDPA Transfer Limitation Obligation restricts transfers abroad. Development happens on a Windows laptop. Production GPU workloads run best on Linux with the NVIDIA Container Toolkit.

## Decision

1. All server components ship as **OCI container images** (API, workers with CUDA base image, web static assets behind the reverse proxy).
2. **Reference production:** Linux GPU host(s) **on hospital premises** (first priority) or in a **Singapore-region cloud** account controlled by the company or customer. No PHI processed by foreign-hosted SaaS.
3. **Orchestration:** Docker Compose for single-site pilots. Kubernetes when multi-site/HA is needed (future ADR).
4. **Development:** engine/API run natively on Windows from the uv env with CUDA PyTorch. Supporting services (PostgreSQL, MLflow, Keycloak) in containers. CI runs on Linux to keep parity.
5. Container runtime licence: confirm Docker Desktop subscription status for the company, or use Docker Engine in WSL2 / Podman / Rancher Desktop.

## Alternatives considered

| Option | Pros | Cons | Why not chosen |
|---|---|---|---|
| Cloud-only SaaS (multi-tenant) | Easiest ops | Data-residency and hospital acceptance issues; multi-tenant isolation burden | Possible later product tier |
| Bare-metal installs without containers | No container dependency | Hard to reproduce/validate | Reproducibility |
| Windows production servers | Matches dev | Weaker GPU container support | Linux standard for GPU serving |

## Consequences

- Positive: data residency control; reproducible, validatable deployments.
- Negative: on-prem support burden; GPU hardware at customer sites.
- Follow-up: installation qualification procedure (P7); hardware sizing guide.

## Regulatory / safety impact

Supports PDPA transfer limitation and hospital security requirements. Container images are versioned release artefacts, with an SBOM per image.
