# ADR-0012: OIDC + RBAC; append-only hash-chained audit log

- **Status:** Accepted
- **Approved:** 2026-11-20 — approved by the project owner (recorded from chat approval; formal sign-off by named approvers still required under document control)
- **Date:** 2026-11-20
- **Deciders:** TBD (Technical Lead, Security, QA/RA)
- **Related:** FR-AUD-001…004, NFR-SEC-004; Risks S-02, S-07

## Context

Hospitals typically require integration with their identity provider and MFA. Actions on patient data and models must be attributable and tamper-evident. Both web and Slicer clients need authentication.

## Decision

1. **Authentication:** OpenID Connect. Keycloak for development/testing. Customer IdP (e.g. Azure AD / Entra ID, ADFS) in production. Web: Authorization Code + PKCE. Slicer: PKCE with loopback redirect or device flow (Phase 4 spike). API validates JWT access tokens (issuer, audience, expiry, signature).
2. **Authorisation:** RBAC with roles from the PRD (reader, annotator, reviewer, ML engineer, governance approver, site admin, auditor). Permissions checked per endpoint; deny by default. Sensitive transitions (model approval) need specific roles and possibly two distinct approvers.
3. **Audit log:** append-only `audit_events` table. The application DB role has INSERT/SELECT only; no UPDATE/DELETE. Each row stores `prev_hash` and `row_hash = SHA-256(prev_hash ‖ canonical_event)`. A scheduled verifier checks the chain. Periodic export to external/WORM storage or SIEM. No image data or direct identifiers in events.

## Alternatives considered

| Option | Pros | Cons | Why not chosen |
|---|---|---|---|
| Local username/password in app | Simple | Password handling liability; no SSO/MFA | Not acceptable for hospitals |
| API keys for Slicer | Simple | Weak attribution; key leakage | User-bound OIDC tokens preferred |
| Plain audit table | Simple | Undetectable tampering | Hash chaining is cheap |
| External immutable ledger | Strong guarantees | Complexity | Periodic export gives most of the benefit |

## Consequences

- Positive: enterprise SSO/MFA; attributable actions; tamper evidence.
- Negative: IdP dependency for every deployment; chain verification job to operate.
- Follow-up: define audit event catalogue (Phase 2).

## Regulatory / safety impact

Supports PDPA Protection and Accountability obligations, cybersecurity expectations, and traceability of model approval decisions.
