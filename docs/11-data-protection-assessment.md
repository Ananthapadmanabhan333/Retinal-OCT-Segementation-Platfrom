# Data Protection Assessment (draft DPIA)

| Field | Value |
|---|---|
| Document ID | RLS-DPA-001 |
| Version | 0.1 (Draft) |
| Status | **Draft for the Data Protection Officer and legal counsel.** Not a completed DPIA; not legal advice |
| Date | 2026-11-21 |
| Prepared by | AI-assisted draft (Claude Code) |
| Related | RLS-REG-001 §4, RLS-SEC-001, RLS-OPS-001, RLS-IRP-001, PDPC *Guide to Data Protection Impact Assessments* (to be followed by the DPO) |

> No PDPA compliance is claimed. Items marked **[LEGAL]** need legal counsel or the DPO;
> **[CLINICAL]** needs the Clinical Lead; **[CONFIRM]** needs verification against the current
> text of the law or guidance.

## 1. Processing described

| Item | Description |
|---|---|
| Purpose | Research and development of software that segments retinal layers in OCT images; expert correction of AI output; governed model improvement |
| Individuals | Patients whose OCT scans are used; platform users (staff) |
| Current data | **No identifiable patient data.** Development uses the public OCT5k dataset (images research-only, annotations CC0) and **synthetic phantoms** in all automated tests. The development database holds one OCT5k validation volume and test records |
| Future data | Retrospective and prospective OCT from clinical partners, pseudonymised at the site, under IRB approval and data-sharing agreements **[LEGAL]** |
| Platform users | Name, user name, optional e-mail, roles, sign-in times, IP address, user agent (audit and sessions) |

## 2. Data inventory

| Data | Personal data? | Where | Protection | Retention (rp-0.1) |
|---|---|---|---|---|
| OCT volumes (uploads) | Yes, health data, pseudonymised; retinal images may be identifying (RLS-RSK-001 S-09) | Blob store | AES-256-GCM, RBAC, audit of downloads | Pending legal review |
| Predictions, uncertainty maps | Yes (derived from patient images) | Blob store | As above | Pending |
| Expert annotations and review statements | Yes (patient-derived) + staff data | Blob store + DB | As above; append-only | Pending |
| Patient pseudonym | Yes (pseudonymised identifier) | DB (`image_subjects`) | RBAC; validation refuses NRIC/FIN-like values and long digit runs | Pending |
| Case label | Should not contain identifiers; pattern-restricted | DB | UI and API warnings | Pending |
| Learning-queue export bundles | Yes | `data/api/learning/<job>` | Deleted when the job ends | Transient |
| Correction sets (engine) | Yes | `data/processed/corrections` | **Plaintext** (gap G-04) | Pending |
| Audit log | Staff data + object ids | DB | Append-only, hash chain | Pending |
| Sessions | Staff data (IP, user agent) | DB | Token hashes only | 7 days after expiry |
| Backups | All of the above | `data/backups` | Encrypted + signed | Pending (must follow the source data) |
| OCT5k research data | De-identified public dataset | `data/raw`, `data/processed` | Research-only licence terms | As per licence |

Data **not** collected: names, NRIC/FIN, dates of birth, addresses, contact details of
patients; DICOM files (refused, because headers carry identifiers); original file names.

## 3. PDPA obligations

| Obligation | Assessment | Status / owner |
|---|---|---|
| Consent | Clinical data will arrive under the partner's consent or an applicable exception (incl. research exceptions with conditions) **[LEGAL]**. The platform records provenance per dataset, not consent per patient | Open — Legal |
| Purpose limitation | Purposes fixed above; models trained on research-only data cannot be promoted commercially (owner decision 2026-11-21) | Documented |
| Notification | Partner sites notify patients; platform users are informed through an internal privacy notice **[LEGAL]** | Open |
| Access and correction | Requests go to the source site, which holds the key linking pseudonyms to patients; the platform can locate records by pseudonym | Process to define — DPO |
| Accuracy | Hash-verified immutable storage; corrections create new versions; pseudonym changes recorded with reasons | Implemented |
| **Protection** | RBAC, MFA (admins), encryption at rest (blobs, backups), TLS-capable transport, audit, rate limits, backups with verified restore (RLS-SEC-001) | Partly implemented — gaps G-01…G-09 |
| **Retention limitation** | Policy rp-0.1 drafted; record periods **undecided** because PDPA retention limitation and medical-device record-keeping pull in different directions **[LEGAL]**; tool reports ages and purges transient data only | Open — Legal/QA |
| **Transfer limitation** | All processing and storage on one host in Singapore; no cloud services; no third-party SaaS receives data; MLflow is local; no telemetry. See §4 | Implemented for current set-up |
| **Data breach notification** | Incident procedure RLS-IRP-001: assess promptly; notify PDPC no later than 3 calendar days after determining a breach is notifiable; notify affected individuals where significant harm is likely **[CONFIRM]** current thresholds | Documented — DPO to adopt |
| Accountability | DPO to be appointed and named; policies, training, this DPIA completed **[LEGAL]** | Open — Management |
| Data portability (if in force) | Not applicable to current research processing **[CONFIRM]** | — |

Related Singapore frameworks to be assessed by counsel: Human Biomedical Research Act (IRB,
consent for research), Healthcare Services Act obligations passed down by partners, MOH/HSA
AI in Healthcare Guidelines, and the status of any health-information legislation **[CONFIRM]**.
Public-sector partners follow public-sector data rules rather than the PDPA **[LEGAL]**.

## 4. Cross-border data transfer

| Flow | Leaves Singapore? |
|---|---|
| Platform data (DB, blobs, backups) | No — single local host |
| Source code and documents | Not to any remote today (no git remote configured). A future GitHub/cloud remote must never hold data: `data/**`, `.env`, checkpoints are git-ignored and secret-scanned |
| Software dependencies (PyPI, npm downloads) | Inbound only; package names are public metadata |
| AI coding assistant | Development used an AI assistant that processes source code and documents; **no patient data** was provided to it. Clinical data must never be pasted into such tools **[LEGAL]**: include in the staff data-handling policy |

Before any cloud hosting, external backup site, foreign collaborator or vendor support access:
a Transfer Limitation assessment and contractual safeguards providing comparable protection
**[LEGAL]**.

## 5. Patient privacy risks

| Risk | Likelihood / impact (qualitative) | Measures | Residual |
|---|---|---|---|
| Re-identification from retinal images | Low–medium / high | Treat images as personal data; no public release; access control; encryption | Medium until anonymisation is assessed by experts **[LEGAL]** |
| Identifiers entered in free text (case labels, statements) | Medium / high | Pattern checks; pseudonym validation; UI warnings; staff training | Medium |
| Unauthorised internal access | Low / high | RBAC, MFA (admins), audit, least privilege | Low–medium (MFA scope, G-03) |
| Loss or theft of the host or backups | Low / high | Encryption at rest for blobs and backups | Medium (DB files, correction sets, keys on host) |
| Over-retention | Medium / medium | Retention report; transient purge | Medium until periods are decided |
| Use of data beyond its purpose (e.g. commercial training on research-only data) | Low / high | Provenance on every dataset, model and learning-queue entry; research-only flags | Low |

## 6. Decisions and reviews needed

1. **[LEGAL]** Lawful basis and consent model for each clinical data source; IRB/HBRA position.
2. **[LEGAL]** Retention periods for images, predictions, annotations and audit records, and the
   disposal procedure (RLS-OPS-001 §4).
3. **[LEGAL]** Whether retinal OCT can ever be treated as anonymised, and under which
   conditions.
4. **[LEGAL]** DPO appointment, privacy notices, staff data-handling policy (incl. AI tools).
5. **[CLINICAL]** Which clinical metadata (diagnosis, laterality, device) is necessary — collect
   nothing more (data minimisation).
6. **[CONFIRM]** Breach-notification thresholds and timelines in the current PDPA and PDPC
   guidance.
