# 10. Deployment readiness report

Part of the audit RLS-AUD-001 ([index](README.md)). Deployment design: ADR-0021,
[deploy/README.md](../../deploy/README.md) (RLS-DEPLOY-001).

## 10.1 Verdict

| Deployment purpose | Ready? | Basis |
|---|---|---|
| Local research use on the development machine, synthetic or public de-identified data | **Yes, with the open items in §10.3** | Core stack built and run; 30/30 end-to-end checks on a fresh stack; 383 automated tests pass |
| Shared research deployment at a partner site (de-identified data, internal network) | **No** | GPU services not verified in containers; no Linux host test; self-signed certificates; no off-host backups or alerting; DPIA and agreements not done |
| Any use with identifiable patient data | **No** | Needs legal review (PDPA, data-sharing agreements), DPO sign-off, penetration test, organisational IdP and MFA, retention periods agreed **[Legal]** |
| Clinical use | **No** | Not a medical device. No clinical validation, no QMS, no HSA classification or registration **[Clinical][RA]** |

## 10.2 Component status

| Component | Implemented | Tested | Verified in containers | Notes |
|---|---|---|---|---|
| Web proxy (nginx, TLS 1.2/1.3, security headers, rate limits) | yes | stack smoke test | **yes** | Self-signed certificate for local tests only |
| API backend (CPU inference in process) | yes | 383 tests | **yes** | |
| PostgreSQL 17 with TLS, owner and app roles | yes | integration + smoke | **yes**: TLS 1.3, plaintext refused | Host tests run as owner (see the test report §9.4) |
| Migrations and least-privilege grants | yes | smoke | **yes** | |
| Encryption at rest (blobs) | yes | unit + integration | **yes** (image created encrypted) | Keys in Docker secrets; **escrow is an owner action, still pending** |
| Backup (encrypted, signed) and verification | yes | integration + smoke | **yes** | Stored on the same host; no off-host copy |
| Restore | yes | integration (host) | **no** | |
| Prometheus metrics and alerts | yes | unit + smoke | **scrape yes; alerts not exercised** | No Alertmanager receiver |
| Grafana dashboard | yes | | **service healthy; dashboard not viewed** | Browser blocked by the certificate |
| GPU inference service (only the approved champion) | yes | integration (host, `test_deployment`) | **no** | GPU busy with the study |
| Training and learning worker | yes | integration (host) | **no** | Same |
| DCGM GPU exporter | config only | | **no** | Linux GPU hosts only |
| Model rollback | yes | integration | **no** (needs two models in containers) | |
| Redis | not used (ADR-0011) | | | PostgreSQL job queue suffices at this scale |
| Cloud deployment (Singapore region) | design only (ADR-0021) | | | No cloud resources created |

## 10.3 Open items before a shared deployment

1. **Owner actions:**
   - escrow `data_key`, `backup_key` and `session_secret`;
   - decide on certificates: an organisational CA, or trust the local one;
   - delete the plaintext pre-encryption blob copy
     (`data/backups/blobs-before-encryption-20261121T102450Z`).
2. **Verification:**
   - run the GPU profile;
   - test a container restore;
   - drive the web app in a browser through the proxy;
   - test on a Linux host (file modes of secrets, DCGM).
3. **Operations:**
   - Alertmanager with a receiver;
   - off-host encrypted backup copies;
   - log shipping and retention;
   - image signing and an SBOM;
   - dependency scanning.
4. **Security:**
   - penetration test;
   - an organisational identity provider (OIDC) with MFA for every privileged role;
   - dual control for role grants.
5. **Governance:** gate policy `gp-0.1` is provisional. Its limits need Clinical Lead
   agreement before an approval means more than a research decision **[Clinical]**.

## 10.4 Rollback and recovery readiness

- **Model rollback:**
  - one audited step (`rls_api model rollback` or the web app);
  - only to a previously active model;
  - tested on the host.
- **Software rollback:** redeploy the previous image tags (procedure in `deploy/README.md` §8).
  Not exercised, because only one version of the images exists.
- **Data recovery:** restore from a verified backup into an empty database (tested on the
  host). The recovery-time and recovery-point objectives are **not defined yet**.
