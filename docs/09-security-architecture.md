# Security Architecture

| Field | Value |
|---|---|
| Document ID | RLS-SEC-001 |
| Version | 0.1 (Draft) |
| Status | Draft — requires review by a security specialist and the Quality/RA lead |
| Date | 2026-11-21 |
| Prepared by | AI-assisted draft (Claude Code), from the code at the time of writing |
| Related | RLS-THM-001 (threat model), RLS-DPA-001 (data protection), RLS-OPS-001 (operations), RLS-IRP-001 (incidents), RLS-SRR-001 (review), ADR-0012, ADR-0018, ADR-0020 |

> **Scope.** The research platform as built: FastAPI backend (`services/api`), PostgreSQL 17,
> the encrypted blob store, the GPU job worker, the React web app, and the 3D Slicer client.
> It describes controls that **exist in code and are tested**, controls that are **documented
> only**, and **gaps**. No certification or compliance is claimed (see RLS-REG-001).
> The deployment today is a single Windows workstation, localhost only, research use only.

## 1. Data flow diagram

```mermaid
flowchart LR
  subgraph User devices
    B[Web browser<br/>React app]
    S[3D Slicer<br/>RetinaLayerSeg client]
  end
  subgraph TB1[Trust boundary: platform host]
    API[FastAPI API<br/>auth, RBAC, CSRF, audit]
    W[Job worker<br/>train, gates, learn]
    ENG[retinaseg engine<br/>subprocesses]
    BS[(Blob store<br/>AES-256-GCM)]
    FS[(Engine files<br/>checkpoints, data/processed,<br/>correction sets)]
    subgraph TB2[Trust boundary: database]
      DB[(PostgreSQL<br/>records, sessions,<br/>append-only audit)]
    end
    BK[(Backups<br/>encrypted, signed)]
  end
  KEYS{{.env secrets<br/>session, data, backup keys}}
  B -- "HTTPS (TLS when enabled)<br/>session cookie + CSRF" --> API
  S -- "HTTPS (TLS when enabled)<br/>bearer API token" --> API
  API -- "SQL (local socket / verify-full TLS)" --> DB
  API -- "encrypt / decrypt" --> BS
  W -- "export bundle (deleted after job)" --> ENG
  W --> DB
  ENG --> FS
  API -- "pg_dump + blobs" --> BK
  KEYS -.-> API
  KEYS -.-> W
```

| Flow | Data | Personal data? | Protection |
|---|---|---|---|
| Browser → API | credentials, MFA codes, OCT uploads, label edits, pseudonyms | Yes (pseudonymised health data) | TLS when configured (§4); `HttpOnly`/`SameSite=Strict` cookie; CSRF token; rate limits |
| Slicer → API | API token, OCT volumes, labels | Yes | TLS required for non-loopback hosts (client refuses `http`); no redirects followed |
| API → PostgreSQL | records, audit, sessions (token hashes only) | Yes | localhost; `verify-full` TLS required for any remote DB host (§4); SCRAM-SHA-256 |
| API → blob store | image, label, uncertainty volumes | Yes | AES-256-GCM at rest, bound to the content hash (§5) |
| Worker → engine | learning-queue export bundle | Yes | deleted when the job ends; engine correction set persists (gap G-04) |
| API → backups | database dump, blobs | Yes | backup key (dump) + data key (blobs), HMAC-signed manifest (§8) |

## 2. Trust boundaries and actors

| Actor | Authenticates with | Trust |
|---|---|---|
| Web user (annotator, reviewer, ML engineer, auditor, viewer, admin) | user name + password (Argon2id), TOTP MFA (mandatory for admins) | Per role (RBAC, §3) |
| 3D Slicer user | personal API token (created from an MFA-capable web session) | Same user, **narrower**: tokens never carry `user:manage`, `settings:manage`, `model:approve` |
| Job worker | runs as the platform service; no secrets passed to job subprocesses | Platform |
| Database role `rls_app` | SCRAM password via `pgpass` | Platform (owns schema today — gap G-02) |
| Operator (OS account) | Windows account | Full: can read `.env` keys (gap G-05) |

## 3. Access control

- **RBAC by permission**, deny by default (`security/rbac.py`, `security/deps.py`). Every
  route except `/auth/login` and `/health` requires an authenticated principal; this was
  verified across all routers in the review (RLS-SRR-001).
- **Two-person rules**: annotation approval (author ≠ reviewer), model approval (approver ≠
  registrar ≠ requester, ADR-0020), MFA reset of oneself refused.
- **Separation of duties**: approval of models is a clinical-reviewer permission
  (`model:approve`); activation is an ML-engineer permission (`model:manage`); admins manage
  accounts but hold neither.
- **Session and token lifecycle**: sessions idle-expire after 30 min, absolute 12 h; the
  session token is **rotated** at every sign-in stage change; password changes, admin resets,
  MFA resets, deactivation and **role changes** revoke all sessions **and API tokens**.
- **Gap G-06**: an administrator can create additional accounts and assign roles alone, so a
  single administrator could construct a second identity to satisfy a two-person rule.
  Mitigation pending: dual control for role grants (needs a design decision).

## 4. Encryption in transit

| Link | Implemented | Evidence |
|---|---|---|
| API listener | TLS via `RLS_TLS_CERT`/`RLS_TLS_KEY` (uvicorn); HSTS sent when TLS is on; cookie `Secure` automatically | `settings.py`, `__main__.py`, `app.py` |
| Remote exposure | Refused unless TLS is configured (`RLS_API_ALLOW_REMOTE=1` without TLS fails at start-up) | `test_security_controls.py::test_settings_refuse_unsafe_configurations` |
| Database | Local only today (`listen_addresses=localhost`, PostgreSQL `ssl=off`). A non-local DB host is refused unless the URL has `sslmode=verify-full`/`verify-ca` | `check_database_transport`, unit test |
| Slicer client | Refuses `http` to non-loopback hosts; never follows redirects (token leakage) | `client.py`, `test_slicer_lib.py` |

**Deployment requirement (not yet done here):** a certificate from the hospital's or company's
CA for any non-localhost deployment; TLS 1.2+ only; enable `ssl=on` with server certificates
in PostgreSQL if the database moves off the API host.

## 5. Encryption at rest

| Store | Protection | Status |
|---|---|---|
| Blob store (`data/api/blobs`): OCT volumes, predictions, uncertainty, annotations | **AES-256-GCM**, chunked (4 MiB), per-file random nonce prefix, AAD binds every chunk to the blob's SHA-256 address, its index and a final flag (no swapping, reordering, truncation). Every read re-verifies the plaintext hash. Key id in the header supports rotation | **Implemented**; existing dev blobs encrypted 2026-11-21 (5/5); `test_security_controls.py`, `test_operations_security.py` |
| Database dump in backups | AES-256-GCM under a **separate backup key**; manifest HMAC-SHA256 | **Implemented** |
| TOTP secrets in the database | Fernet (AES-128-CBC + HMAC) with a key derived from the session secret | Implemented; recommend HKDF and a dedicated key (finding I-4) |
| Passwords, session and API tokens | never stored: Argon2id hashes; tokens as SHA-256 | Implemented |
| PostgreSQL data files | **not encrypted** by the application (PostgreSQL has no built-in TDE); rows hold pseudonyms, case labels, review statements | **Gap G-01**: rely on full-disk encryption — **unverified on this Windows 11 Home machine** |
| Engine files: `data/processed/corrections/*` (copies of platform corrections), `data/raw` (OCT5k) | plaintext NPZ/TIFF | **Gap G-04**: OS disk encryption + folder ACLs, or engine-side encryption |
| `data/backups/blobs-before-encryption-*` | **plaintext** safety copy made before the 2026-11-21 encryption migration | **Action**: delete after confirming the encrypted backup (RLS-OPS-001 §3) |

## 6. Authentication

- Passwords: Argon2id (library defaults), 12–256 characters, deny-list, user name not allowed,
  transparent re-hash; dummy hash for unknown users (timing).
- MFA: TOTP (±1 step, replay protection by last counter); **mandatory for administrators**
  (system setting). **Recommendation R-1**: extend to reviewers (`model:approve`) and ML
  engineers (`model:manage`) — decision for the product owner.
- Brute force: per-account failure counter that a correct password **no longer resets**
  until sign-in is complete (fix of finding H1); lockout after 5 failures for 15 min; locked
  accounts answer exactly like a wrong password (no enumeration); **rate limits** of 10
  attempts per user name and 100 per IP per 5 minutes on login, MFA and password change
  (in-process; a multi-process deployment needs a shared store).
- API tokens: 256-bit random, stored as SHA-256, expiring (≤ 1 year), created only from a
  full web session, revocable by the user, revoked by resets and role changes.

## 7. Secrets management

| Secret | Where | Rotation |
|---|---|---|
| `RLS_SESSION_SECRET` | git-ignored `.env` | Rotating signs everyone out and makes stored TOTP secrets unreadable (users re-enrol) |
| `RLS_DATA_KEY` (+ `RLS_DATA_KEYS_OLD`) | `.env` | Add new key, move old to `_OLD`, run `rls_api encrypt-blobs` (re-encrypts), then drop the old key |
| `RLS_BACKUP_KEY` | `.env` | New key for new backups; keep old keys for as long as old backups are retained |
| DB password | `%APPDATA%\postgresql\pgpass.conf` (never in URLs or the command line) | PostgreSQL `ALTER ROLE`; update pgpass |

Controls: `.env`/data are git-ignored; `detect-secrets` pre-commit hook with a baseline; keys
are random (CSPRNG), never derived from each other, never logged or stored in the database;
job subprocesses receive **no** `RLS_*` variables (finding L6 fixed). **Gap G-05**: secrets
are plain text in `.env` on the host; a production deployment should use an OS secret store
or vault, and **key escrow** (RLS-OPS-001 §2) — without the data key, encrypted data and
backups are unrecoverable.

## 8. Audit logging

- Append-only `audit_log` (PostgreSQL triggers refuse `UPDATE`, `DELETE`, `TRUNCATE`),
  SHA-256 hash chain, appends serialised with an advisory lock; `rls_api status` and
  `/audit/verify` check the chain; CSV export with formula escaping.
- Recorded: sign-in (success, failure, lockout, rate limiting), MFA, password changes, logout,
  **refused requests** (permission denied, CSRF failure, rejected API tokens — written in a
  separate transaction so they survive the error), user administration, uploads, image
  downloads, predictions, annotation lifecycle, learning queue, model lifecycle, jobs, settings,
  backups, retention purges.
- **Gaps** (finding H2 / M3 residual): the app role owns the tables, so a compromised app
  role could disable triggers and rebuild the (unkeyed) chain; the chain head is anchored
  outside the database only in backup manifests. Not yet audited: views of individual
  B-scan images and label downloads (high volume; decision on granularity needed), audit-log
  reads.

## 9. Upload and input validation

Chunked uploads with size limits, offset checks under a row lock, owner binding and SHA-256
verification; formats declared by the client and parsed by SimpleITK; DICOM refused; original
file names not stored. **New**: the image header is read first and the decoded size checked
against a voxel budget (decompression bombs); label PNG dimensions are checked before pixels
are decoded; unverified upload parts are deleted on a hash mismatch. Pydantic models reject
unknown fields everywhere. **Gap**: no global request-body limit (needs a reverse proxy or
middleware, finding M2 residual).

## 10. Secure storage, backup and recovery

Content-addressed, create-only, encrypted blob store; append-only records; encrypted, signed
backups (`rls_api backup`), verification (`verify-backup`), and a **verified restore**
(`restore`: signature, file hashes, database revision, audit-chain head, record counts, and
decryption of every referenced blob). A restore drill of the development backup passed on
2026-11-21 (RLS-OPS-001 §3.4). Backups are local to the same machine today (**gap G-07**:
off-host copy).

## 11. Platform hardening

- Security headers: `nosniff`, `X-Frame-Options: DENY`, CSP with `frame-ancestors 'none'`,
  `Referrer-Policy: no-referrer`, `Permissions-Policy`, `Cache-Control: no-store` on the API,
  HSTS under TLS. Interactive API docs are disabled when remote access is enabled.
- Job worker: argv lists, no shell, validated parameters, filtered environment.
- Model artefacts: SHA-256-verified weights, `torch.load(weights_only=True)`.
- Report rendering in the browser sanitised with DOMPurify.
- Dependency hygiene: lockfiles (uv, pnpm with a 14-day minimum release age); `pnpm audit`
  (production dependencies): no known vulnerabilities on 2026-11-21. **Gap G-08**: no Python
  vulnerability scan (pip-audit or equivalent) and no SBOM yet.

## 12. Gaps summary

| ID | Gap | Owner | Needs |
|---|---|---|---|
| G-01 | Database files not encrypted at rest; disk encryption unverified | IT / Tech Lead | Full-disk encryption on any host holding data (Windows Pro/Enterprise BitLocker or equivalent) |
| G-02 | App role owns the schema; append-only triggers and the audit chain can be bypassed by that role | DBA / Tech Lead | **Container deployment (ADR-0021): fixed** — `rls_owner` runs migrations, `rls_app` gets least-privilege grants (`migrate --grant-app-role`). **Native dev database: still open.** Keyed (HMAC) chain and periodic external anchoring still open |
| G-03 | MFA mandatory for admins only | Product owner | Decision R-1 |
| G-04 | Engine-side plaintext copies (correction sets, research data) | Tech Lead | Encryption or ACLs + disk encryption |
| G-05 | Secrets in `.env`; no escrow procedure executed yet | Management / IT | Vault or OS secret store; escrow |
| G-06 | Single administrator can satisfy two-person rules with a second account | Product owner / QA | Dual control for role grants |
| G-07 | Backups on the same machine | IT | Off-host, access-controlled copy; tested restores |
| G-08 | No Python vulnerability scanning, no SBOM, no penetration test | Tech Lead | Tooling in CI; pen test before any clinical pilot |
| G-09 | Rate limiting in-process only; no global body-size limit | Tech Lead | Reverse proxy with limits for multi-process deployments |
