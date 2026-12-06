# Regulatory Considerations

| Field | Value |
|---|---|
| Document ID | RLS-REG-001 |
| Version | 0.1 (Draft) |
| Status | Draft — **for discussion with qualified Regulatory Affairs, Quality, and Legal professionals** |
| Date | 2026-11-20 |
| Prepared by | AI-assisted draft (Claude Code) — requires expert review |
| Owner | TBD (Regulatory Affairs / Quality Lead) |

> ## Important disclaimer
> - **No regulatory compliance, certification, registration, or approval is claimed** for this product or any part of it. None has been sought or obtained.
> - This is an engineering **planning** document. It identifies frameworks likely to be relevant and the design activities that support them. It is **not legal or regulatory advice**.
> - Regulations and guidance change. Every reference must be checked against the **current official version** (HSA, PDPC, MOH, ISO/IEC) by a qualified person before it is relied on.
> - Items marked **[CONFIRM]** are working assumptions that need expert confirmation.

---

## 1. Regulatory status by phase

| Phase | Status of software | Labelling |
|---|---|---|
| P0–P6 | Research / development prototype. Not placed on the market. Not used for patient care | **"Research Use Only — Not for clinical use"** shown in UI, CLI banner, API responses, and model cards |
| P7+ | Candidate medical device software, subject to HSA pathway decision | Per approved labelling only |

Research use on identifiable patient data (e.g. retrospective hospital OCT) still needs **ethics/IRB approval** and a lawful basis for data use (see §4 and §5), even though the software is not a marketed device.

## 2. Intended use and qualification

Whether, and how, the software is regulated depends on the **intended use statement** (draft in PRD §3). Segmenting retinal layers and presenting measurements to inform clinical management meets the general description of **Software as a Medical Device (SaMD)**.

- Adding diagnosis, disease detection, or treatment recommendations would likely **raise** the risk classification. **[CONFIRM]**
- Marketing claims, UI wording, and documentation must stay consistent with the intended use. Engineering will not add features that imply diagnosis without RA review.

## 3. Singapore — Health Sciences Authority (HSA)

### 3.1 Framework (to verify against current versions)

- **Health Products Act** and **Health Products (Medical Devices) Regulations**: legal basis for medical device regulation, including standalone software.
- HSA **Regulatory Guidelines for Software Medical Devices – A Life Cycle Approach**: qualification, risk classification, lifecycle expectations, cybersecurity, and specific considerations for **AI medical devices** (datasets, performance, continuous learning, change management).
- HSA guidance on **change notification** for registered medical devices.
- HSA dealer licensing (manufacturer / importer / wholesaler) for the company, depending on business model. **[CONFIRM]**
- Product registration via HSA's online system before supply, unless an exemption applies. **[CONFIRM]**

### 3.2 Risk classification — working assumption

Singapore uses risk classes **A (lowest) to D (highest)**. HSA's software guidance draws on IMDRF SaMD concepts (significance of the information to the healthcare decision × state of the healthcare situation).

**Working assumption: Class B** (software that informs clinical management of conditions such as glaucoma/DME, with clinician review). **[CONFIRM]** The class could be **higher** if the final intended use includes diagnosis, if outputs directly drive treatment, or if HSA views the conditions or use context as more critical. Do **not** use this assumption in any external communication.

### 3.3 AI-specific considerations (relevant to this design)

| HSA / AI-MD topic (as understood) | Design response |
|---|---|
| Training/validation dataset description, representativeness, and provenance | Dataset datasheets; provenance per image; subgroup metadata; subject-level splits (ADR-0009) |
| Performance evaluation and clinical evidence | Locked test sets; pre-specified metrics; clinical validation study (P7) |
| **Continuous / adaptive learning** | Clinical deployments run **locked** model versions. Learning happens offline and yields new candidate versions released through change control (ADR-0007). Any learning-in-production mode would need explicit regulatory strategy. **[CONFIRM]** with HSA whether and how a pre-agreed change protocol is accepted |
| Change management of model versions | Model lifecycle state machine; approval records; lineage; release notes; assessment of whether a change is notifiable **[CONFIRM]** |
| Post-market monitoring | Drift monitoring (FR-EVA-006); complaint/feedback capture; audit logs |
| Cybersecurity | §9 below |

Interactive click-guided refinement (ADR-0006) changes outputs **at inference time only**. It does not change model weights, so by itself it is not "continuous learning". This distinction should be stated explicitly in the technical documentation. **[CONFIRM]**

## 4. Personal data — Singapore PDPA

The **Personal Data Protection Act 2012 (PDPA)**, administered by the **PDPC**, applies to private-sector organisations collecting, using, or disclosing personal data in Singapore.

### 4.1 Applicability notes

- **Public agencies** are excluded from the PDPA and follow public-sector data governance rules. Whether a given healthcare partner (e.g. a public healthcare cluster or institution) is a public agency for PDPA purposes, and which rules then govern data shared with us, must be confirmed by legal counsel. **[CONFIRM]**
- **OCT images and metadata about identifiable patients are personal data** (health data) unless properly anonymised. Retinal images may carry identifying characteristics. **Pseudonymised data is still personal data** under the PDPA. Anonymisation must be assessed against PDPC's advisory guidance, including re-identification risk. **[CONFIRM]**

### 4.2 PDPA obligations and design mapping

| Obligation | Design / process response |
|---|---|
| Consent, Purpose Limitation, Notification | Data enters only with a recorded legal basis and purpose (provenance field `consent_basis`). Use limited to declared purposes. Note the PDPA's research-related exceptions have specific conditions. **[CONFIRM]** applicability |
| Access and Correction | Data-source sites handle patient requests. Platform supports locating records by pseudonymous ID via the site's key |
| Accuracy | Hash-verified immutable storage; metadata validation at ingest |
| **Protection** | Encryption, RBAC, audit logging, network segmentation, security testing (§9) |
| Retention Limitation | Configurable retention per dataset/source; documented disposal procedure (deletion is a controlled, audited process. Content-addressed storage needs a reference-checked deletion routine) |
| **Transfer Limitation** | Default hosting on-prem or Singapore-region cloud. No transfer of personal data outside Singapore without a comparable-protection mechanism. No foreign SaaS for PHI (MLflow, logging, error tracking are self-hosted) |
| **Data Breach Notification** | Incident response runbook. Assess notifiability promptly. Notify PDPC (and affected individuals where required) within statutory timelines (currently no later than 3 calendar days after assessing a breach as notifiable). **[CONFIRM]** current rules |
| Accountability | Appoint a Data Protection Officer; data-protection policies; staff training; Data Protection Impact Assessment (DPIA) before handling clinical data |

### 4.3 Related Singapore frameworks to assess

- **Human Biomedical Research Act (HBRA)**: research using identifiable health information may be human biomedical research needing IRB approval and consent or a waiver. Clinical training data and validation studies will very likely need IRB review at the partner institution. **[CONFIRM]**
- **Healthcare Services Act**: relevant to licensed healthcare service providers (our clinical partners). Check any obligations passed on through contracts.
- MOH / HSA / IHiS **Artificial Intelligence in Healthcare Guidelines (AIHGle)**: good-practice guidance for developers and implementers of healthcare AI.
- **Health Information** legislation for health data sharing: monitor its status and impact. **[CONFIRM]**
- PDPC/IMDA **Model AI Governance Framework** and **AI Verify**: voluntary AI governance and testing references.

## 5. Quality management — ISO 13485

ISO 13485 certification applies to the **organisation's QMS**, not to the software alone. The company does not currently have a certified QMS (Risk P-10).

| ISO 13485 element (design & development, §7.3) | How engineering supports it now |
|---|---|
| Design and development planning | Roadmap (RLS-RDM-001), Phase 1 plan (RLS-P1-001), Software Development Plan (P1) |
| Design inputs | PRD with uniquely identified requirements (RLS-PRD-001) |
| Design outputs | Code, architecture (RLS-SAD-001), ADRs, specifications, all version-controlled |
| Design review | Phase gate reviews with recorded attendees, decisions, and actions |
| Design verification | Automated tests traced to requirements; verification reports per release |
| Design validation | Clinical validation study + summative usability (P7) |
| Design transfer | Release process, deployment documentation, installation qualification |
| Control of design changes | ADRs, change records, impact assessment on risk and requirements |
| Design and development files (DHF) | The repository + controlled document set, identified by version/commit |
| Document and record control | Document IDs, versions, status, owners in every controlled doc; git history as the change record. **A formal document-control procedure is still needed** |

## 6. Risk management — ISO 14971

| Activity | Status / plan |
|---|---|
| Risk management plan (scope, acceptability criteria, responsibilities) | **Not started.** Needed before formal hazard analysis (P1) |
| Hazard identification | Preliminary list in RLS-RSK-001 §2 |
| Risk estimation and evaluation | After plan defines criteria |
| Risk control (inherent safety by design → protective measures → information for safety) | Controls proposed in register. To be traced to requirements and tests |
| Residual risk evaluation and benefit-risk | P7 |
| Risk management report | P7 |
| Production and post-production information | Post-market surveillance plan (P7). Drift monitoring and feedback capture designed in from P6 |

AI-specific hazards (domain shift, automation bias, data drift, annotation errors, adaptive-learning degradation) should be analysed explicitly. Relevant guidance includes the AAMI technical information report on applying ISO 14971 to machine learning (AAMI TIR34971). **[CONFIRM]** current edition.

## 7. Software lifecycle — IEC 62304, and IEC 82304-1

### 7.1 Software safety classification (provisional)

**Provisional: Class B** for the system, pending hazard analysis. **[CONFIRM]** A hazardous situation from software failure (e.g. undetected incorrect segmentation) could contribute to non-serious injury. Clinician review is an external risk control. If analysis shows a failure could contribute to **serious injury** and external controls are not adequate, the affected software items become **Class C**, which requires more rigorous detailed design and unit verification.

Software items can be segregated so they carry different classes, e.g. the AI engine (SI-1) vs administrative UI (SI-4 admin pages). Segregation must be justified in the architecture.

### 7.2 IEC 62304 process mapping

| Clause | Activity | Plan |
|---|---|---|
| 5.1 | Software development planning | Software Development Plan v0 in Phase 1 |
| 5.2 | Software requirements analysis | PRD FR/NFR IDs, refined per phase into software requirements |
| 5.3 | Architectural design | RLS-SAD-001 + ADRs; software items identified (SAD §11) |
| 5.4 | Detailed design | Module-level design notes for the engine (required for Class C items) |
| 5.5 | Unit implementation and verification | Code review, static analysis (ruff, mypy), unit tests, coverage |
| 5.6 | Integration and integration testing | Integration tests per phase; CI |
| 5.7 | Software system testing | System tests traced to requirements; traceability matrix |
| 5.8 | Software release | Release checklist, SBOM, known-anomalies list, versioned artefacts |
| 6 | Maintenance | Maintenance plan, feedback/problem intake |
| 7 | Risk management (software) | Software contributions to hazards; risk controls verified |
| 8 | Configuration management | Git, lockfiles, SOUP register, model/dataset versioning |
| 9 | Problem resolution | Issue tracker with problem-report workflow |

**SOUP:** PyTorch, MONAI, CUDA libraries, FastAPI, PostgreSQL, MLflow, React, 3D Slicer, etc. are SOUP. Each needs a documented version, purpose, functional/performance requirements, and a review of published anomalies. **Pretrained weights and third-party datasets need equivalent provenance records.**

### 7.3 IEC 82304-1

If the product is placed on the market as standalone health software, **IEC 82304-1** (health software product safety and security) is likely relevant in addition to IEC 62304. **[CONFIRM]**

## 8. Usability — IEC 62366-1

| Deliverable | Phase |
|---|---|
| Use specification (users, use environment, intended use, operating principle) | P2 |
| User-interface characteristics related to safety; known use problems (incl. automation bias) | P3 |
| Hazard-related use scenarios; selection for summative evaluation | P3–P5 |
| UI specification and evaluation plan | P3 |
| Formative evaluations with representative users (clinicians, graders) | P3, P5 |
| Summative evaluation | P7 |
| Usability engineering file | Maintained throughout |

Key topics: presentation of AI vs human annotations, uncertainty display, review gating, colour accessibility, and making sure model version and RUO/clinical status are always visible.

## 9. Cybersecurity

| Framework | Relevance |
|---|---|
| HSA software guidance — cybersecurity expectations for medical devices | Required consideration for a registered SaMD **[CONFIRM]** current content |
| **IEC 81001-5-1** (health software security lifecycle) | Secure development lifecycle activities: threat modelling, secure coding, security testing, vulnerability management |
| IMDRF medical device cybersecurity guidance | Total-product-lifecycle principles, SBOM |
| CSA Singapore **Cybersecurity Labelling Scheme for Medical Devices (CLS(MD))** | Voluntary scheme. Consider for market positioning **[CONFIRM]** current requirements |
| Customer (hospital) security requirements | Expect vendor security assessments, penetration test reports, hosting/data-residency requirements |

Engineering controls are in the SAD §8 and NFR-SEC requirements.

## 10. Good Machine Learning Practice

The IMDRF **Good Machine Learning Practice (GMLP)** guiding principles (and the earlier FDA/Health Canada/MHRA GMLP principles) shape the design:

| Principle (paraphrased) | Design response |
|---|---|
| Multidisciplinary expertise across lifecycle | Clinical Lead, RA/QA in phase gates |
| Good software engineering and security practices | This document set, CI, security tooling |
| Representative clinical study participants and datasets | Subgroup metadata and analysis; multi-device data |
| Training and test sets independent | Subject-level splits; locked test sets (ADR-0009) |
| Best-available reference standards | Multi-grader annotation with adjudication |
| Model design suited to data and intended use | ADR-0004/0005 rationale |
| Focus on human–AI team performance | Usability evaluations; measure assisted vs unassisted performance |
| Testing demonstrates performance in clinically relevant conditions | Clinical validation (P7) |
| Clear, essential information for users | Model cards, labelling, UI disclosures |
| Deployed models monitored; retraining risks managed | Drift monitoring; governed continual learning (ADR-0007) |

## 11. Clinical validation (P7, planning notes)

- Retrospective, multi-site, multi-device dataset **not used in development** (locked).
- Reference standard: independent annotations by ≥ 2 qualified graders with adjudication. Document grader qualifications.
- **Pre-specified** primary endpoints (e.g. per-layer boundary error / thickness agreement vs reference) and acceptance criteria, likely non-inferiority to inter-grader variability (PRD §8), set before unblinding.
- Sample size justified statistically.
- Subgroup analyses: device, pathology/severity, age, sex, and ethnicity (relevant to Singapore's multi-ethnic population), image quality.
- Ethics/IRB approval; data-sharing agreements; PDPA/HBRA compliance at each site.
- Clinical evaluation report compiled by qualified personnel.

## 12. Document plan (regulatory-relevant deliverables)

| Document | Status |
|---|---|
| Product Requirements (RLS-PRD-001) | Draft v0.1 |
| System Architecture (RLS-SAD-001) | Draft v0.1 |
| ADRs 0001–0020 | Accepted by the project owner |
| Risk Register (RLS-RSK-001) | Draft v0.2 (security section updated) |
| Risk Management Plan | Not started |
| Software Development Plan | Partial: RLS-SQD-001 (draft) |
| SOUP Register | Draft: RLS-DEP-001, RLS-SQD-001 §4 |
| Traceability Matrix | Planned P1 (skeleton), grows each phase |
| Dataset Datasheets | Planned P1 |
| Model Cards | Generated from P1 |
| Threat Model | Draft v0.1 (RLS-THM-001) |
| DPIA | Draft v0.1 (RLS-DPA-001); must be completed by the DPO before any clinical data |
| Use Specification / Usability Engineering File | Planned P2–P3 |
| Clinical Evaluation Plan / Report | P7 |
| Post-Market Surveillance Plan | P7 |
| Security Architecture, Incident Response, Operations Procedures | Draft v0.1 (RLS-SEC-001, RLS-IRP-001, RLS-OPS-001) |
| Regulatory classification assessment | Draft v0.1 (RLS-RCA-001), for RA |

## 13. Open regulatory questions for RA / Legal

1. Confirm qualification and preliminary risk class under HSA rules for the draft intended use.
2. Target markets beyond Singapore (EU MDR, US FDA, others), which change the documentation strategy.
3. HSA's position on governed model updates: what counts as a notifiable change for an AI-MD, and whether a pre-agreed change protocol is possible.
4. PDPA vs public-sector data rules for each prospective clinical partner; anonymisation standard for OCT images.
5. HBRA / IRB requirements for (a) retrospective training data, (b) prospective validation.
6. Licence terms of candidate public datasets for commercial model development.
7. Legal position on reading vendor-proprietary OCT formats.
8. Company dealer-licence requirements and QMS certification timeline.
