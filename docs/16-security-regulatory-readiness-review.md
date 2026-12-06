# Security and Regulatory-Readiness Engineering Review

| Field | Value |
|---|---|
| Document ID | RLS-SRR-001 |
| Version | 0.1 |
| Status | Engineering review record — **not** an audit, certification or legal opinion |
| Date | 2026-11-21 |
| Performed by | AI-assisted engineering review (Claude Code), including an independent read-only code review by a separate AI agent; **human specialist review required** (§7) |
| Scope | Engine, platform backend, web app, 3D Slicer client, database, operations, documents, as of 2026-11-21 (uncommitted working tree on branch `feat/unet-baseline`) |

> **Bottom line.** The platform is a research prototype with a solid security base and is
> **not ready for identifiable clinical data** until the open items in §5 marked "before
> clinical data" are closed and the specialist reviews in §7 are done. No regulatory approval or
> compliance is claimed for anything in this repository.

## 1. Method

1. Read the existing regulatory and risk documents (RLS-REG-001, RLS-RSK-001, ADRs).
2. Checked live configuration: PostgreSQL (`ssl=off`, `listen_addresses=localhost`,
   `scram-sha-256`), API binding (localhost, plain HTTP), disk encryption (could not be
   confirmed on Windows 11 Home), git remotes (none), telemetry (none).
3. Independent, read-only security code review of `services/api`, the web client and the
   Slicer client (authentication, authorisation, input handling, XSS/CSRF, transport and
   storage, audit, availability).
4. Fixed the findings that could be fixed safely in code, with tests; documented the rest.
5. Wrote the missing documents (§4) and updated the risk register.

## 2. Assessment by area

| # | Area | Readiness (engineering view) | Main evidence | Main open points |
|---|---|---|---|---|
| 1 | Singapore PDPA | **Partial** | Data inventory, obligations mapping, no transfer out of Singapore, protection controls (RLS-DPA-001) | DPO, consent basis, retention periods, anonymisation position, privacy notices **[LEGAL]** |
| 2 | HSA classification / SaMD | **Assessed, not decided** | Scenarios A–C with IMDRF reasoning; working assumption Class B (RLS-RCA-001) | Determination by RA; route, licences, change notification for model updates **[RA]** |
| 3 | ISO 13485 | **Not established** | Design-control-like records (PRD, ADRs, plans, tests) | No QMS, document control, CAPA, design reviews (RLS-RCA-001 §3.1) |
| 4 | ISO 14971 | **Early** | Hazard list, security risks, threat model, designed-in controls | Risk management plan, criteria, formal analysis with clinicians |
| 5 | IEC 62304 | **Partial** | Items, provisional Class B, SOUP list, extensive automated verification, configuration management (RLS-SQD-001) | Controlled SDP, SRS, traceability, coverage, problem resolution, release process |
| 6 | IEC 62366-1 | **Early** | Safety-related UI design choices (labelling, uncertainty presentation, acknowledgements) | Use specification, formative/summative evaluation **[CLINICAL]** |
| 7 | Cybersecurity | **Good base, gaps** | RLS-SEC-001, RLS-THM-001; review findings fixed; security tests | DB role separation, MFA scope, SBOM/scanning, pen test, off-host backups |
| 8 | Patient privacy | **Partial** | Pseudonyms only, identifier checks, DICOM refused, encryption at rest, RBAC, audit | DB files and engine copies plaintext; re-identification assessment |
| 9 | Data retention | **Mechanism ready, periods undecided** | Policy rp-0.1, report and transient purge (tested) | Record periods and disposal procedure **[LEGAL]** |
| 10 | Cross-border transfer | **Controlled for current set-up** | Single Singapore host; no cloud/SaaS/telemetry; no git remote | Assessment before any cloud, remote repository or foreign access |
| 11 | Access management | **Good** | RBAC by permission, two-person rules, MFA (admins), revocation on resets and role changes, access-review procedure | MFA for reviewers and ML engineers; dual control for role grants |
| 12 | Auditability | **Good, one structural gap** | Append-only hash-chained log; denials audited; model and annotation lifecycles | App role could bypass triggers and rebuild the unkeyed chain (G-02) |

## 3. Implemented or documented in this review

| Requested item | Outcome | Where |
|---|---|---|
| Encryption in transit | **Implemented**: TLS listener option, HSTS, `Secure` cookie, remote exposure refused without TLS, remote DB refused without `verify-full`, Slicer refuses cleartext tokens and redirects. Not yet *enabled* (localhost) | RLS-SEC-001 §4 |
| Encryption at rest | **Implemented** for stored images/labels/uncertainty (AES-256-GCM, address-bound, rotation) and backups; existing dev blobs migrated. **Open** for DB files and engine copies | RLS-SEC-001 §5 |
| Role-based access | Existing; **strengthened** (narrow API tokens; revocation on role change) | RLS-SEC-001 §3 |
| Secure authentication | **Strengthened**: MFA brute-force fix, session rotation, rate limiting, no account enumeration | RLS-SEC-001 §6 |
| Secrets management | **Implemented/documented**: dedicated random keys, no secrets to job subprocesses, rotation and escrow procedure | RLS-SEC-001 §7, RLS-OPS-001 §2 |
| Audit logging | **Strengthened**: denials and lockouts recorded in separate transactions; backups and retention audited | RLS-SEC-001 §8 |
| File upload validation | **Strengthened**: decoded-size budget, PNG size before decode, cleanup on hash mismatch | RLS-SEC-001 §9 |
| Secure storage | **Implemented**: encrypted, content-addressed, verified-on-read store | RLS-SEC-001 §5, §10 |
| Backup and recovery | **Implemented**: encrypted signed backups, verified restore, drill passed | RLS-OPS-001 §3 |
| Data retention policies | **Drafted + tooling**: policy rp-0.1, report, transient purge; periods pending | RLS-OPS-001 §4 |
| Incident response | **Documented** | RLS-IRP-001 |
| Threat modelling | **Documented** (STRIDE, 27 threats) | RLS-THM-001 |
| Security architecture, DFD, DPIA, classification, quality docs, risk register | **Created/updated** | RLS-SEC-001, RLS-DPA-001, RLS-RCA-001, RLS-SQD-001, RLS-RSK-001 v0.2 |

## 4. Code review findings and disposition

| ID | Severity | Finding | Disposition |
|---|---|---|---|
| H1 | High | A correct password reset the shared failure counter, allowing unlimited TOTP guessing | **Fixed**: counter reset only on completed sign-in; rate limits; test |
| H2 | High | App role owns append-only tables; unkeyed audit chain can be rebuilt | **Open** (G-02): needs DBA role separation and a keyed chain; head anchored in signed backups meanwhile |
| M1 | Medium | API tokens survived resets and carried admin powers without MFA | **Fixed**: revoked by password/MFA resets, deactivation, role changes; tokens exclude account, policy and approval permissions; tests |
| M2 | Medium | Unbounded decoding of uploads; large JSON bodies | **Fixed** (decode budgets); **open**: global body limit (G-09) |
| M3 | Medium | Lockout and failed-password audit records rolled back; denials not audited | **Fixed**: separate-transaction audit for lockouts, failed password changes, permission/CSRF/token denials, rate limiting. **Open**: per-B-scan view auditing (volume decision) |
| M4 | Medium | No rate limiting | **Fixed** for authentication (per user, per IP); **open**: inference quotas |
| M5 | Medium | Separation-of-duty and MFA-scope gaps | **Partly fixed** (role changes revoke access); **open**: MFA for privileged roles (R-1), dual control (G-06) |
| L1 | Low | Session not rotated after MFA; cookie expired after 10 minutes (functional bug) | **Fixed**; test |
| L2 | Low | Account enumeration via lockout status | **Fixed** (identical response) |
| L3 | Low | Slicer client could send tokens over http or to redirect targets | **Fixed**; test |
| L4 | Low | No HSTS; API docs open | **Fixed** (HSTS under TLS; docs off for remote deployments). `style-src 'unsafe-inline'` remains |
| L5 | Low | Unverified upload parts left on disk | **Fixed** |
| L6 | Low | Job subprocesses inherited all secrets | **Fixed**; test |
| L7 | Low | Unbounded list queries and log reads | **Open** (low impact at current scale) |
| I-1…I-4 | Info | Manifest weight path, global image scope, temporary decrypted copies, TOTP key derivation | Documented; recommendation to use HKDF and a dedicated MFA key |

## 5. Open items, prioritised

| Priority | Item | Owner |
|---|---|---|
| **Now** | Escrow `RLS_DATA_KEY`, `RLS_BACKUP_KEY`, `RLS_SESSION_SECRET` (data unrecoverable otherwise) | Owner |
| **Now** | Delete the plaintext safety copy `data/backups/blobs-before-encryption-20261121T102450Z` after confirming the encrypted backup | Owner |
| Before clinical data | Full-disk encryption on every host with data (G-01); engine correction-set protection (G-04) | IT / Tech Lead |
| Before clinical data | Database role separation and keyed audit chain (G-02) | DBA / Tech Lead |
| Before clinical data | MFA for all privileged roles (R-1); dual control for role grants (G-06) | Product owner |
| Before clinical data | TLS certificates and enabling TLS on every non-local link | IT |
| Before clinical data | DPO, DPIA completion, retention periods, consent/IRB basis, staff data-handling policy | Legal / DPO |
| Before clinical data | Off-host encrypted backups; quarterly restore drills | IT |
| Before clinical data | Python dependency scanning, SBOM, penetration test | Tech Lead |
| Before a submission | QMS, risk management file, IEC 62304 documentation set, usability engineering file, clinical evaluation | QA / RA / Clinical |

## 6. Verification of this review's changes

Results on 2026-11-21 (Python suite run with the GPU hidden, because a long training study was
using it):

| Check | Result |
|---|---|
| Python tests (unit + integration) | 360 passed |
| New security tests | `test_security_controls.py` 12, `test_operations_security.py` 4, `test_auth_hardening.py` 7, Slicer client transport 1 |
| Web app tests / type check / build | 21 passed; `tsc -b` clean; build OK |
| 3D Slicer functional tests | 5/5 passed (Slicer 5.12.4) |
| ruff, ruff format, mypy (strict) | clean |
| detect-secrets | clean |
| `pnpm audit --prod` | no known vulnerabilities |
| Restore drill (development backup) | passed |

## 7. Requirements that need specialist review

| Specialist | Items |
|---|---|
| **Regulatory Affairs** | SaMD qualification and class (RLS-RCA-001 §4); HSA route, dealer licences; change management for model updates; cybersecurity submission content; CLS(MD); target markets |
| **Legal / DPO** | PDPA basis and consent per source; HBRA/IRB; retention periods and disposal; anonymisation of retinal images; transfer assessments for any future cloud or foreign access; breach-notification thresholds and timelines; privacy notices; contracts with data providers |
| **Clinical** | Hazard analysis and severity; acceptability of risks; gate-policy limits (gp-0.1 provisional); usability evaluation; necessary clinical metadata |
| **Quality** | QMS; document control; design reviews; CAPA; supplier control (SOUP) |
| **Security specialist** | Review of RLS-SEC-001/RLS-THM-001; penetration test; key-management design; database hardening |
