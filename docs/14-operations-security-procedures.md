# Operations Security Procedures

| Field | Value |
|---|---|
| Document ID | RLS-OPS-001 |
| Version | 0.1 (Draft) |
| Status | Draft — procedures for the research deployment; to be adopted under document control |
| Date | 2026-11-21 |
| Related | RLS-SEC-001, RLS-DPA-001, RLS-IRP-001 |

Commands below run from the repository root with `PYTHONPATH=services/api/src`
(`uv run --frozen python -m rls_api <command>`).

## 1. Access management

| Activity | Procedure | Frequency |
|---|---|---|
| Joiner | Administrator creates the account with the least role needed; temporary password given out of band; user changes it at first sign-in; admins enrol MFA | On request, with the line manager's written request |
| Mover | Change roles in Users; this revokes the user's sessions and API tokens | On role change |
| Leaver | Deactivate the account (revokes sessions and tokens); never delete (audit integrity) | Same day |
| Access review | Export Users and roles; line managers confirm each account; record the review | Quarterly, and before any clinical pilot |
| Privileged access | Admin accounts are personal, MFA-protected, not used for daily work | Continuous |
| API tokens | Users create tokens only for 3D Slicer, shortest practical lifetime; revoke unused tokens | Review quarterly |

## 2. Keys and secrets

1. **Generate** keys with `rls_api keygen` (32 random bytes, base64). Never reuse a key for two
   purposes; `RLS_BACKUP_KEY` must differ from `RLS_DATA_KEY` (enforced).
2. **Store** in the git-ignored `.env` on the host; restrict the file to the service account.
3. **Escrow (required, not yet executed):** store `RLS_DATA_KEY`, `RLS_BACKUP_KEY` and
   `RLS_SESSION_SECRET` in two separate protected places (e.g. the company password manager
   and a sealed offline copy held by a second named person). **Without the data and backup keys,
   stored data and every backup are permanently unreadable.**
4. **Rotate** the data key: set the new key as `RLS_DATA_KEY`, move the old one to
   `RLS_DATA_KEYS_OLD`, restart, run `encrypt-blobs` (re-encrypts under the new key, verifies
   each file), take a new backup, then remove the old key once no retained backup needs it.
5. **Compromise:** treat as an incident (RLS-IRP-001); rotate the affected key; revoke sessions
   (session secret) or re-encrypt (data key).

## 3. Backup and recovery

### 3.1 Backup

```
rls_api backup --out <backup-folder>
rls_api verify-backup <backup-folder>/rls-backup-<timestamp>
```

Creates an encrypted database dump (backup key), a copy of the encrypted blob store (data
key) and an HMAC-signed manifest with file hashes, schema revision, audit-chain head and record
counts. Refuses to run while any blob is unencrypted.

### 3.2 Targets (proposed, to be agreed with the business owner)

| Parameter | Proposed value (research deployment) |
|---|---|
| Frequency | Daily, and before every migration or upgrade |
| RPO (maximum data loss) | 24 hours |
| RTO (time to restore) | 1 working day |
| Copies | One on the host, one off-host (encrypted, access-controlled) — **off-host copy not yet set up** |
| Retention of backups | Follows the record retention policy; older backups deleted with an audit note |

### 3.3 Restore

```
rls_api restore <backup-folder> --database-url <TEST or new empty DB> --data-dir <new folder>
```

Refuses databases whose name does not contain `test` unless `--allow-non-test` is given for
a new, empty database. Verifies the manifest signature, every file hash, the schema revision,
the audit-chain head, record counts, and that every referenced blob decrypts to its content
hash. Switching production to a restored copy is a manual, recorded change.

### 3.4 Restore drill record

| Date | Backup | Target | Result |
|---|---|---|---|
| 2026-11-21 | `rls-backup-20261121T102458Z` (development database, 6 files) | `rls_test`, new folder `data/restore-drill-20261121` | **Passed**: revision, audit chain (26 records, head matches), record counts, 5/5 blobs decrypted and hash-verified |

Drill frequency: quarterly, and after any change to the backup tooling.

### 3.5 Encryption migration record (2026-11-21)

1. Database dump before migration 0003: `data/backups/rls-before-0003-20261121T095757Z.dump`.
2. Plaintext safety copy of the blob store: `data/backups/blobs-before-encryption-20261121T102450Z`
   (5 files). **Action for the owner:** after confirming the encrypted backup, delete this
   folder, because it holds the same data unencrypted. Not deleted automatically.
3. `encrypt-blobs`: 5 checked, 5 encrypted, each verified by reading back.
4. Encrypted backup taken and verified; restore drill passed (§3.4).

## 4. Data retention and disposal

### 4.1 Policy

`configs/governance/retention_policy.yaml` (rp-0.1, **draft**). Record periods are **not
decided** (RLS-DPA-001 §6.2); transient data periods are engineering values.

### 4.2 Routine

```
rls_api retention report             # ages of records vs policy; transient candidates (read-only)
rls_api retention purge              # dry run
rls_api retention purge --apply      # expired sessions, abandoned uploads, stale work folders,
                                     # finished learning bundles; audited
```

Monthly, and before backups are rotated.

### 4.3 Disposal of records (when periods are decided)

Records are append-only by design; disposal is therefore an exceptional, approved change:
written request with legal basis → DPO and QA approval → backup → controlled script that
removes the records and their blobs (reference-checked: a blob may be shared) → audit record
with the approval reference → verification → removal from backups as they expire. This
procedure is not implemented in code yet; no tool can delete records today.

## 5. Patching and vulnerability management

| Activity | Frequency |
|---|---|
| OS and PostgreSQL security updates | Monthly, or within 7 days for critical issues |
| `pnpm audit --prod`; Python dependency audit (tool to be added) | Monthly and before each release |
| Lockfile updates | Planned, tested, recorded; minimum release age honoured |
| Review vendor advisories for SOUP (RLS-SQD-001 §4) | Monthly |

## 6. Monitoring

- `rls_api status`: schema revision, audit-chain validity, encryption state, TLS state — run
  daily and after any change.
- Review `auth.*` audit events weekly (failed and rate-limited sign-ins, permission denials,
  CSRF and token rejections).
- Investigate any `valid: false` audit chain immediately as an incident.
