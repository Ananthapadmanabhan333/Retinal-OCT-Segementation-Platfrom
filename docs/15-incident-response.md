# Incident Response Procedure

| Field | Value |
|---|---|
| Document ID | RLS-IRP-001 |
| Version | 0.1 (Draft) |
| Status | Draft — roles and contacts to be assigned; timelines to be confirmed by the DPO and RA |
| Date | 2026-11-21 |
| Related | RLS-SEC-001, RLS-DPA-001, RLS-OPS-001; PDPC *Guide on Managing and Notifying Data Breaches* (to be followed) |

> Statutory timelines below must be confirmed against the current PDPA, PDPC guidance and HSA
> requirements **[CONFIRM]** before this procedure is adopted.

## 1. Scope

Security incidents (unauthorised access, data breach, malware, credential or key compromise,
tampering with records or models), and events that may affect product safety (wrong model
activated, corrupted ground truth, wrong-patient association).

## 2. Roles (to be named)

| Role | Responsibility | Name |
|---|---|---|
| Incident lead | Coordinates response, decisions, log | TBD |
| Technical lead | Containment, evidence, recovery | TBD |
| Data Protection Officer | PDPA assessment and notifications | TBD |
| Clinical lead | Patient-safety assessment | TBD |
| Quality/RA lead | Device-safety and regulatory reporting assessment | TBD |
| Management | Approvals, external communication | TBD |

## 3. Severity

| Level | Examples | Initial response |
|---|---|---|
| SEV-1 | Personal data exposed outside the organisation; keys or admin credentials compromised; audit chain broken; an unapproved model active | Immediately; incident lead and DPO informed within 1 hour |
| SEV-2 | Suspected unauthorised internal access; malware on the host; repeated rate-limit or lockout storms; failed backup verification | Same working day |
| SEV-3 | Policy deviation without data exposure; single suspicious sign-in | Within 2 working days |

## 4. Phases

1. **Detect and report.** Anyone reports to the incident lead. Sources: `auth.*` audit events,
   `rls_api status` (audit chain, encryption), backup verification failures, user reports.
2. **Contain.**
   - Revoke the affected user's sessions and tokens (Users → Revoke sessions, or deactivate).
   - Roll back the champion model if the model is involved (Models → Roll back).
   - Stop the API and worker if the host may be compromised; keep it powered for evidence
     unless data is actively leaking.
   - Rotate compromised keys or secrets (RLS-OPS-001 §2).
3. **Preserve evidence.** Export the audit log (CSV) and record `audit/verify` output; copy
   job and server logs; take a backup to separate media; record times in UTC with the
   machine's local offset.
4. **Assess.**
   - Data: what personal data, how many individuals, which sites (pseudonyms map to sites).
   - **PDPA:** assess whether the breach is notifiable (significant harm, or significant scale,
     e.g. affecting 500 or more individuals) **[CONFIRM]**; do the assessment expeditiously
     (PDPC guidance: within 30 days) **[CONFIRM]**.
   - Safety: could any patient-care decision have been affected? (Research use only today: none
     expected; confirm.)
   - Contracts: data-sharing agreements usually require notifying the data-providing institution
     within a set time.
5. **Notify.**
   - **PDPC:** as soon as practicable, and no later than **3 calendar days** after determining
     the breach is notifiable **[CONFIRM]**.
   - Affected individuals: where significant harm is likely, after or with PDPC notification
     (usually through the data-providing site, which holds the identities) **[LEGAL]**.
   - Data-providing institutions and IRB: per agreements and approvals.
   - HSA: once the product is a registered device, adverse events and field safety corrective
     actions follow HSA reporting timelines **[RA]**; not applicable to the research prototype.
6. **Recover.** Restore from a verified backup if needed (RLS-OPS-001 §3.3); verify the audit
   chain, encryption state and model registry; re-enable access.
7. **Learn.** Within 10 working days: root cause, corrective and preventive actions (CAPA), update
   the threat model and risk register, brief staff.

## 5. Incident log template

| Field | Entry |
|---|---|
| Incident ID / severity | |
| Reported by / when (UTC) | |
| Detected how | |
| Systems, data and individuals affected | |
| Containment actions and times | |
| Evidence preserved (files, hashes) | |
| PDPA assessment and decision (who, when) | |
| Notifications made (to whom, when, reference) | |
| Recovery and verification | |
| Root cause and CAPA | |
| Closed by / when | |

## 6. Exercises

A tabletop exercise before any clinical data is received, then annually. The restore drill in
RLS-OPS-001 §3.4 is part of the recovery capability.
