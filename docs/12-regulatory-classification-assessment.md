# Regulatory Classification and Standards Readiness Assessment

| Field | Value |
|---|---|
| Document ID | RLS-RCA-001 |
| Version | 0.1 (Draft) |
| Status | **Engineering input for Regulatory Affairs.** Not a regulatory determination |
| Date | 2026-11-21 |
| Prepared by | AI-assisted draft (Claude Code) |
| Related | RLS-REG-001 (regulatory considerations), RLS-PRD-001 (intended use), RLS-SQD-001, RLS-RSK-001 |

> **No regulatory approval, registration, classification decision, certification or
> compliance is claimed.** The product is a research prototype, labelled Research Use Only, not
> placed on the market and not used for patient care. Every statement about HSA rules or
> standards must be checked by a qualified RA professional against the current official texts
> before it is relied on. **[RA]** marks items that need that review.

## 1. Is it a medical device (SaMD)?

The draft intended use (PRD §3) is to segment retinal layers in OCT and present layer
boundaries, thicknesses and uncertainty to qualified eye-care professionals, who review and
correct them. Software intended to provide information for the management of eye disease
falls within the general definition of a medical device under the Health Products Act when
placed on the market for that purpose; as standalone software it would be Software as a
Medical Device (SaMD) **[RA]**. The research platform's administrative, annotation and
model-governance functions support that purpose.

## 2. Risk classification reasoning (Singapore, classes A–D)

HSA classifies medical devices into classes A (lowest) to D (highest) using its classification
rules and its guidance for software medical devices, which draws on the IMDRF SaMD risk
framework **[RA]**. The IMDRF framework combines the significance of the information with the
state of the healthcare situation:

| Scenario (depends on final intended use and claims) | IMDRF significance | Situation | IMDRF category | Likely HSA class (assumption) |
|---|---|---|---|---|
| A. Layer boundaries and thickness shown to a clinician who decides (current design: review, correction, RUO) | Inform clinical management | Serious (glaucoma, AMD, DME are vision-threatening) | I–II | **B** (working assumption in RLS-REG-001) **[RA]** |
| B. Thickness values used directly to determine treatment or follow-up intervals | Drive clinical management | Serious | II | B or C **[RA]** |
| C. Output states a diagnosis or disease progression | Diagnose / treat | Serious or critical | III–IV | C or higher **[RA]** |

**Engineering consequence:** the product must not add diagnostic statements, progression calls
or treatment recommendations without an RA decision (RLS-REG-001 §2). The UI already labels
output as Research Use Only and model confidence as not clinical certainty.

AI-specific points for the RA strategy **[RA]**:
- Continuous learning: the design keeps deployed models **locked**; learning produces
  candidates that pass gates, second-person approval and explicit activation (ADR-0007,
  ADR-0020). Whether HSA would accept a pre-agreed change protocol, and which model changes
  are notifiable, is open (RLS-REG-001 §13 Q3).
- Training data: research-only OCT5k data cannot support a commercial submission; clinical data
  with proper rights is needed (RLS-RSK-001 P-01/P-02).
- Cybersecurity information expected in submissions (threat model, SBOM, vulnerability
  management) — inputs exist in RLS-THM-001 and RLS-SEC-001; SBOM missing.

## 3. Standards readiness

Legend: **Evidence** = artefacts that exist now. **Gap** = needed before a submission or audit.

### 3.1 ISO 13485 (QMS) — organisation level

| Area | Evidence | Gap |
|---|---|---|
| Design and development planning, inputs, outputs | Roadmap, PRD with IDs, architecture, ADR-0001…0020, phase plan | Approved Design and Development Plan; design reviews with named attendees |
| Design verification | Automated test suite (RLS-SQD-001 §5) | Verification protocols/reports per release, traced to requirements |
| Design validation | — | Clinical evaluation, summative usability |
| Design changes | ADRs, git history (5 commits so far; much work uncommitted) | Change-control procedure; regular commits with review |
| Document and record control | Document IDs/versions in docs | Document-control procedure, approvals, signatures |
| QMS as a whole | — | **No QMS exists** (RLS-RSK-001 P-10): quality manual, procedures, management review, CAPA, supplier control, training records |

### 3.2 ISO 14971 (risk management)

| Evidence | Gap |
|---|---|
| Preliminary hazard list (RLS-RSK-001 §2), security risks, threat model; risk controls designed in (review gating, uncertainty display, locked models, gates) | Risk management plan with acceptability criteria; formal hazard analysis with clinical input; traceability of controls to verification; benefit–risk; risk management report; AI-specific analysis per AAMI TIR34971 **[RA][CLINICAL]** |

### 3.3 IEC 62304 (software life cycle)

| Clause area | Evidence | Gap |
|---|---|---|
| Safety classification | Provisional **Class B** (RLS-REG-001 §7.1) | Confirmed after hazard analysis **[RA]** |
| Development planning | Phase plan, this document set | Software Development Plan as a controlled document |
| Requirements | PRD FR/NFR IDs | Software requirements specification per item; security requirements traced |
| Architecture | RLS-SAD-001, RLS-SEC-001, ADRs; software items SI-1…SI-5 | Segregation rationale if items get different classes |
| Unit/integration/system verification | 386 automated tests (360 Python, 21 web, 5 in 3D Slicer), ruff, mypy (strict), detect-secrets | Coverage measurement; verification records per release; traceability matrix |
| SOUP | SOUP list with versions (RLS-SQD-001 §4) | Per-SOUP requirements and anomaly-list review |
| Configuration management | git, lockfiles, hashed datasets/models/checkpoints | Release baselines; tagging |
| Problem resolution | — | Problem-report procedure and tracker |
| Maintenance | — | Maintenance plan |

### 3.4 IEC 62366-1 (usability engineering)

| Evidence | Gap |
|---|---|
| Design choices addressing known use risks: AI output visibly labelled; uncertainty shown as a ranking, never as a validated threshold; model confidence explained as not clinical certainty; colour-vision-safe palettes; quality warnings that must be acknowledged; two-person review; ground-truth status shown | Use specification; user-interface specification; known-use-problem analysis; hazard-related use scenarios; **formative evaluations with representative users** (none done); summative plan **[CLINICAL]** |

### 3.5 Cybersecurity (IEC 81001-5-1, HSA expectations, CSA CLS(MD))

| Evidence | Gap |
|---|---|
| Threat model; security architecture; secure-coding practices (typed code, ORM, no shell); security tests; independent code review with fixes (RLS-SRR-001); encryption at rest and TLS support; audit; incident procedure | SBOM; Python vulnerability scanning; penetration test; vulnerability-disclosure and patch policy; security release notes; customer security documentation; decision on CLS(MD) labelling **[RA]** |

## 4. Items for specialist review

| # | Question | Who |
|---|---|---|
| 1 | Qualification as SaMD and risk class under current HSA rules for the final intended use | RA |
| 2 | Registration route, dealer licences, and whether research use of the platform with clinical partners needs any HSA notification | RA |
| 3 | Treatment of model updates (change notification, pre-agreed change protocol) | RA |
| 4 | IEC 62304 safety class after hazard analysis | RA + Clinical |
| 5 | Risk acceptability criteria and gate-policy limits (gp-0.1 is provisional) | Clinical + ML + QA |
| 6 | Usability engineering plan and user groups | Clinical + Human factors |
| 7 | QMS establishment and certification timeline | Management + QA |
| 8 | Target markets beyond Singapore | Management + RA |
