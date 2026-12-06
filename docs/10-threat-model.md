# Threat Model

| Field | Value |
|---|---|
| Document ID | RLS-THM-001 |
| Version | 0.1 (Draft) |
| Status | Draft — to be reviewed in a threat-modelling session with a security specialist, clinical and QA/RA representatives (IEC 81001-5-1 activity) |
| Date | 2026-11-21 |
| Method | STRIDE per element of the data flow diagram in RLS-SEC-001 §1; likelihood and impact are qualitative engineering estimates (1–5), not measurements |
| Related | RLS-SEC-001, RLS-RSK-001 (S-items), RLS-SRR-001 (review findings) |

## 1. Assets

| Asset | Why it matters |
|---|---|
| A1 Patient OCT volumes and derived label maps | Personal (health) data; re-identification risk (retinal images) |
| A2 Pseudonyms and case labels | Link to patients through the site's pseudonymisation log |
| A3 Approved annotations (ground truth) | Integrity drives model training and evaluation |
| A4 Model weights and the active-model choice | An unvalidated or tampered model gives wrong segmentations (patient-safety hazard H-03/H-10) |
| A5 Audit log | Evidence for investigations, quality records, regulatory submissions |
| A6 Credentials, sessions, API tokens, MFA secrets | Account takeover |
| A7 Encryption keys (`.env`) | Loss = data unrecoverable; theft = at-rest protection void |
| A8 Backups | Contain everything above |

## 2. Threats

Status: **M** = mitigated in code and tested; **P** = partly mitigated; **O** = open (gap in RLS-SEC-001 §12).

| ID | Element | STRIDE | Threat | L | I | Controls | Status |
|---|---|---|---|---|---|---|---|
| T-01 | Browser → API | S | Password guessing / spraying | 3 | 4 | Argon2id; lockout; rate limits per user and per IP; generic errors | M |
| T-02 | Browser → API | S | TOTP brute force by someone who knows the password | 2 | 4 | Failure counter not reset by a correct password; lockout; rate limit | M (fixed H1) |
| T-03 | Browser → API | S | Session fixation / theft | 2 | 4 | Token rotated at every sign-in stage; `HttpOnly`, `SameSite=Strict`, `Secure` under TLS; idle/absolute expiry | M |
| T-04 | Browser → API | T | Cross-site request forgery | 2 | 4 | Per-session CSRF token, constant-time check, `SameSite=Strict`; failures audited | M |
| T-05 | Browser | T/I | Cross-site scripting via reports or data | 2 | 4 | React escaping; DOMPurify for rendered reports; CSP (residual: `style-src 'unsafe-inline'`) | P |
| T-06 | Slicer → API | I | Token sent in clear text or to a redirect target | 2 | 4 | Client refuses `http` off-loopback; redirects not followed | M (fixed L3) |
| T-07 | Slicer → API | E | Stolen API token used for admin actions without MFA | 2 | 4 | Tokens exclude `user:manage`, `settings:manage`, `model:approve`; revoked by resets and role changes; expiry | M (fixed M1) |
| T-08 | API | E | Missing authorisation on an endpoint (IDOR / privilege) | 2 | 4 | `require()` on every route (checked across routers); denials audited | M |
| T-09 | API | E | Administrator bypasses two-person rules with a second account | 2 | 4 | Audit trail of user creation and role changes | **O** (G-06) |
| T-10 | API uploads | D | Decompression bomb / oversized payloads | 3 | 3 | Header-first voxel budget; PNG size check before decode; chunk limits | P (no global body limit, G-09) |
| T-11 | API uploads | T | Malformed or malicious image files | 2 | 3 | SimpleITK parsing of declared formats only; DICOM refused; pixel-type allow-list; SHA-256 | P (parser vulnerabilities: dependency patching) |
| T-12 | Job worker | E | Argument injection into training subprocesses | 1 | 4 | argv lists, validated parameters, no shell | M |
| T-13 | Job worker | I | Secrets leaked to job subprocesses / logs | 2 | 4 | `RLS_*` variables stripped from job environment | M (fixed L6) |
| T-14 | Blob store | I | Theft of stored files (disk, backup, copy) | 3 | 5 | AES-256-GCM at rest; keys outside the store | M (keys on same host: G-05) |
| T-15 | Blob store | T | Files swapped, modified or truncated | 2 | 4 | AAD binds chunks to the content hash; hash verified on every read | M |
| T-16 | Database | T/R | App role disables triggers and rewrites records and the audit chain | 2 | 5 | Triggers, hash chain, head in signed backup manifests | **O** (G-02) |
| T-17 | Database | I | Database files read from disk | 2 | 4 | Localhost only; disk encryption (unverified) | **O** (G-01) |
| T-18 | Engine files | I | Plaintext correction sets / research data copied | 3 | 4 | Git-ignored; export bundles deleted after jobs | P (G-04) |
| T-19 | Model lifecycle | T/E | Unvalidated or tampered model activated | 2 | 5 | Weights hash-verified; candidates need passed gates + second-person approval + activation; append-only events; rollback | M (ADR-0020) |
| T-20 | Learning pipeline | T | Data poisoning through corrections | 2 | 4 | Two-person annotation review; quality checks; leakage checks; gates on locked set | P (no annotator-influence analysis yet) |
| T-21 | Backups | I/T | Backup stolen or altered | 2 | 5 | Encrypted dump (backup key), encrypted blobs (data key), HMAC manifest, verified restore | M (off-host copy missing, G-07) |
| T-22 | Keys | D | Loss of `.env` keys makes data unrecoverable | 2 | 5 | Escrow procedure documented | **O** until escrow is executed (G-05) |
| T-23 | Audit | R | Security-relevant event not recorded or rolled back | 2 | 3 | Denials written in separate transactions; most actions audited | P (B-scan views not audited) |
| T-24 | Dependencies | T | Vulnerable or malicious third-party package | 3 | 4 | Lockfiles; minimum release age (pnpm); `pnpm audit` clean | P (G-08) |
| T-25 | Host | E | Compromised operator workstation | 2 | 5 | Out of application scope | **O** (OS hardening, EDR, patching are IT controls) |
| T-26 | API | D | Inference requests exhaust GPU/CPU | 3 | 2 | Model lock; MC-sample cap | P (no per-user quota) |
| T-27 | People | I | Real identifiers typed into case labels or pseudonym fields | 3 | 4 | Label pattern; pseudonym validation refusing NRIC/FIN and long digit runs; UI warning | P (cannot catch every identifier) |

## 3. Abuse cases tested automatically

`tests/integration/test_auth_hardening.py` (MFA brute force, session rotation, rate limits,
token scope and revocation, CSRF auditing, decompression budget, job environment),
`test_platform_api.py` (CSRF, cookies, lockout, RBAC, path traversal, append-only triggers),
`test_operations_security.py` (encryption at rest, tampered backups, verified restore),
`test_model_governance.py` (no activation without gates and approval),
`tests/unit/test_security_controls.py` (crypto tampering, key rotation, unsafe settings).

## 4. Review triggers

Re-run this model when: a new interface or integration is added (e.g. DICOM, PACS, cloud
hosting, an identity provider); before any clinical pilot; after a security incident; at every
phase gate.
