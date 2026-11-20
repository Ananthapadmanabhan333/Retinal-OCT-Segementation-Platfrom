# Product Requirements Document (PRD)

**Product (working title):** Dynamic Interactive CNN for Automated Retinal Layer Segmentation in OCT Images
**Code name:** RLS (Retinal Layer Segmentation). Python package: `retinaseg` (placeholder, subject to naming decision)

| Field | Value |
|---|---|
| Document ID | RLS-PRD-001 |
| Version | 0.1 (Draft) |
| Status | Draft — awaiting review |
| Date | 2026-11-20 |
| Prepared by | AI-assisted draft (Claude Code) — requires human review |
| Owner | TBD (Product Manager) |
| Approvers | TBD (Clinical Lead, Technical Lead, QA/RA) |

> **Regulatory status:** This product has **no regulatory clearance, registration, or certification**. Until a regulatory pathway is completed, every build is **Research Use Only — not for clinical diagnosis or treatment decisions**. See [07-regulatory-considerations.md](07-regulatory-considerations.md).

---

## 1. Problem statement

Optical Coherence Tomography (OCT) gives cross-sectional (B-scan) images of the retina. Thickness and integrity of individual retinal layers are clinically relevant in glaucoma, diabetic macular oedema (DME), age-related macular degeneration (AMD), and neurological conditions such as multiple sclerosis. Device-vendor segmentation software is proprietary, inconsistent across vendors, and often fails on pathological retinas. Manual layer delineation by experts is accurate, but slow and variable between graders.

We need a vendor-neutral system that:

1. segments retinal layers automatically,
2. says where it is unsure,
3. lets experts correct it quickly, and
4. improves from those corrections under controlled, auditable governance.

## 2. Product vision

A single, centrally governed AI engine for retinal-layer segmentation, available through two clients:

- an **enterprise web application** for review, annotation, and model governance, and
- a **3D Slicer extension** for research and advanced users working with volumes.

Every prediction is traceable to a specific model version, dataset version, and input.

## 3. Intended use (DRAFT — for planning only)

> *Draft intended-use statement, to be finalised by Regulatory Affairs and the Clinical Lead:*
> "Software intended to automatically segment retinal layers in OCT B-scan images of adult patients acquired on supported OCT devices, and to present the segmentation, associated uncertainty, and derived layer measurements to qualified eye-care professionals, who review and, where needed, correct the output. The software does not provide a diagnosis."

The final wording determines the regulatory classification. Any change to it (e.g. adding diagnosis, disease detection, or treatment recommendation) requires regulatory re-assessment.

**Explicitly out of the intended use for v1:** disease diagnosis or classification; pathology/fluid segmentation (IRF/SRF/PED); paediatric patients; unsupported devices; autonomous use without professional review.

## 4. Users and stakeholders

| Role | Description | Primary client |
|---|---|---|
| **Clinical reader** | Ophthalmologist / optometrist who reviews segmentations and measurements | Web app |
| **Expert annotator (grader)** | Trained grader who creates and corrects reference annotations | Web app, 3D Slicer |
| **Annotation reviewer / adjudicator** | Senior grader who resolves disagreements and approves annotations for training use | Web app |
| **ML engineer** | Trains, evaluates, and proposes model versions | CLI, MLflow, web app (governance view) |
| **Model governance approver** | QA/RA and clinical lead who approve a model version for release | Web app (governance view) |
| **Site administrator** | Manages users, roles, devices, and site configuration | Web app (admin) |
| **Auditor** | Read-only access to audit trails and records | Web app (audit view) |
| **Research user** | Uses 3D Slicer for volumetric research workflows | 3D Slicer |

## 5. Scope

### 5.1 In scope (full product, phased — see [05-development-roadmap.md](05-development-roadmap.md))

1. Automated retinal layer segmentation of 2D OCT B-scans (2D Attention U-Net).
2. Pixel-level and layer-level uncertainty estimation.
3. Interactive expert annotation and correction (manual tools and click-guided AI refinement).
4. Human-in-the-loop learning: corrections captured as versioned annotations.
5. Incremental fine-tuning and continual learning under governance gates.
6. Model versioning, lineage, approval, release, and rollback.
7. Performance evaluation: automated metrics, reports, and per-subgroup analysis.
8. 3D Slicer integration (client extension).
9. Standalone enterprise web application.
10. Audit logging, access control, data provenance.

### 5.2 Out of scope for v1

- Fluid / lesion segmentation (candidate for a later version).
- Native 3D (volumetric) network architectures. Volumes are processed B-scan by B-scan; 3D consistency is handled in post-processing.
- Direct PACS/EMR write-back. Read-only DICOM import first; integration later.
- Mobile apps.
- Fully automatic (unattended) continual learning in clinical deployments (see ADR-0007).

## 6. Functional requirements

Requirement IDs are stable and will be traced to design, tests, and risk controls (IEC 62304 traceability). Priority uses MoSCoW: **M**ust / **S**hould / **C**ould.

### 6.1 Data ingestion and management

| ID | Requirement | Priority |
|---|---|---|
| FR-ING-001 | Import OCT B-scans and volumes from DICOM (Ophthalmic Tomography Image Storage) and from common research formats (PNG/TIFF B-scans, dataset-specific formats) | M |
| FR-ING-002 | Capture and keep acquisition metadata needed for measurement: axial and lateral pixel spacing (µm), device manufacturer/model, scan pattern, laterality | M |
| FR-ING-003 | De-identify data on ingestion according to a versioned de-identification profile; reject or quarantine files where de-identification cannot be verified | M |
| FR-ING-004 | Compute and store a cryptographic hash (SHA-256) of every stored file; stored source files are immutable | M |
| FR-ING-005 | Record provenance for every image: source (dataset/site), licence/consent basis, ingestion time, ingesting user/process, de-identification profile version | M |
| FR-ING-006 | Run automated image-quality checks (e.g. low signal, clipping, missing spacing metadata) and flag failures | S |
| FR-ING-007 | Import selected vendor-proprietary formats (subject to legal/technical feasibility) | C |

### 6.2 Automated segmentation

| ID | Requirement | Priority |
|---|---|---|
| FR-SEG-001 | Segment each B-scan into the configured set of retinal layers using an approved model version | M |
| FR-SEG-002 | Use a canonical, versioned layer ontology; dataset-specific label sets map onto it (e.g. GCL+IPL merged) | M |
| FR-SEG-003 | Enforce anatomical layer ordering (topology) in the output and flag any column where the constraint had to be corrected | M |
| FR-SEG-004 | Derive layer boundaries (surfaces) from the segmentation | M |
| FR-SEG-005 | Compute layer thickness (µm) per A-scan and summary statistics. Disable measurements when spacing metadata is absent | M |
| FR-SEG-006 | Process a whole volume as a batch of B-scans and return results per B-scan | M |
| FR-SEG-007 | Record with every result: model version ID, engine version, preprocessing config hash, input file hash, timestamp | M |

### 6.3 Uncertainty estimation

| ID | Requirement | Priority |
|---|---|---|
| FR-UNC-001 | Produce a per-pixel uncertainty map (e.g. predictive entropy, mutual information) for each B-scan | M |
| FR-UNC-002 | Produce per-layer and per-B-scan uncertainty summaries | M |
| FR-UNC-003 | Flag B-scans / regions above a configurable uncertainty threshold as "needs review" | M |
| FR-UNC-004 | Evaluate calibration of uncertainty on held-out data and report it with each model version | M |
| FR-UNC-005 | Never present an uncertainty value as a "probability of being correct" unless validated as such | M |

### 6.4 Interactive annotation and correction

| ID | Requirement | Priority |
|---|---|---|
| FR-ANN-001 | View B-scans with segmentation overlay, adjustable opacity, per-layer visibility toggles | M |
| FR-ANN-002 | View uncertainty heatmap overlay | M |
| FR-ANN-003 | Manually edit segmentations (brush, eraser, boundary drag/redraw) | M |
| FR-ANN-004 | Click-guided AI refinement: positive/negative clicks on a layer trigger re-segmentation conditioned on the clicks | S |
| FR-ANN-005 | Undo/redo for all edits within a session | M |
| FR-ANN-006 | Save every edit as a new **annotation version**; never overwrite an earlier version | M |
| FR-ANN-007 | Record annotation provenance: author (pseudonymous ID), tool used (manual / AI-assisted / AI-only + model version), parent version, time spent | M |
| FR-ANN-008 | Review workflow: annotation states Draft → Submitted → Reviewed → Approved-for-training / Rejected, with reviewer identity | M |
| FR-ANN-009 | Multi-grader support: several independent annotations of the same B-scan, with inter-grader agreement metrics and adjudication | S |
| FR-ANN-010 | Clearly distinguish AI-generated, AI-assisted, and human-only annotations in the UI | M |

### 6.5 Human-in-the-loop learning and continual learning

| ID | Requirement | Priority |
|---|---|---|
| FR-HIL-001 | Only annotations in state *Approved-for-training* can enter a training dataset version | M |
| FR-HIL-002 | Create a new immutable dataset version from approved annotations, with a content hash and manifest | M |
| FR-HIL-003 | Fine-tune from a parent model version on a dataset version, producing a **candidate** model version (never a released one) | M |
| FR-HIL-004 | Mitigate catastrophic forgetting (e.g. replay of earlier data, regularisation) and measure forgetting on earlier test sets | M |
| FR-HIL-005 | Evaluate each candidate against the current released model on a locked, held-out test set before it is eligible for approval (champion/challenger) | M |
| FR-HIL-006 | No model version is deployed for clinical-facing use without explicit human approval recorded in the system | M |
| FR-HIL-007 | Detect suspicious annotation patterns that may indicate errors or poisoning (e.g. outlier corrections, single-annotator dominance) | S |
| FR-HIL-008 | Schedule fine-tuning runs (manual trigger in v1; scheduled later) | S |

### 6.6 Model versioning and governance

| ID | Requirement | Priority |
|---|---|---|
| FR-MOD-001 | Every model version has a unique ID and lineage: parent model, training dataset version, code commit, config, environment | M |
| FR-MOD-002 | Model lifecycle states: Draft → Candidate → Validated → Approved (Released) → Deprecated → Retired | M |
| FR-MOD-003 | State transitions to Approved/Released require named approvers with recorded rationale | M |
| FR-MOD-004 | Model artefacts are hashed. The serving layer verifies the hash before loading | M |
| FR-MOD-005 | Each deployment site pins an approved model version. Rollback to the previous approved version is a single, audited action | M |
| FR-MOD-006 | Generate a model card per version (intended use, training data summary, metrics, known limitations) from recorded data only | M |

### 6.7 Performance evaluation

| ID | Requirement | Priority |
|---|---|---|
| FR-EVA-001 | Compute per-layer Dice, boundary mean absolute error (pixels and µm), 95th-percentile Hausdorff distance, and topology-violation rate | M |
| FR-EVA-002 | Compute uncertainty quality metrics: calibration error (ECE) and uncertainty-vs-error discrimination | M |
| FR-EVA-003 | Report metrics by subgroup where metadata allows (device, pathology, laterality, age band, site) | S |
| FR-EVA-004 | Compare model output with inter-grader variability where multiple graders exist | S |
| FR-EVA-005 | Evaluation reports are generated only from computed results and stored with the model version. No manual editing of metrics | M |
| FR-EVA-006 | Monitor production inputs for distribution shift (e.g. new device, intensity statistics) | C |

### 6.8 Clients

| ID | Requirement | Priority |
|---|---|---|
| FR-WEB-001 | Web app: study/worklist view, B-scan viewer, segmentation review and correction, uncertainty view | M |
| FR-WEB-002 | Web app: model governance views (versions, metrics, approvals, lineage) | M |
| FR-WEB-003 | Web app: admin (users, roles, sites) and audit-log viewer | M |
| FR-SLC-001 | 3D Slicer extension: authenticate to the platform, load an OCT volume, request segmentation, display results as a Slicer segmentation | M |
| FR-SLC-002 | 3D Slicer extension: edit with Slicer's Segment Editor and submit corrections as a new annotation version | M |
| FR-SLC-003 | 3D Slicer extension: display uncertainty as a scalar overlay | S |
| FR-SLC-004 | Both clients use the same server-side engine and model versions. Neither client embeds its own model | M |

### 6.9 Audit and access control

| ID | Requirement | Priority |
|---|---|---|
| FR-AUD-001 | Append-only, tamper-evident audit log of security- and safety-relevant events (login, data access, inference, annotation, model state change, configuration change, export) | M |
| FR-AUD-002 | Audit records hold who, what, when, where (client/IP), and outcome. They contain no image data or direct identifiers | M |
| FR-AUD-003 | Role-based access control. Least privilege by default | M |
| FR-AUD-004 | Data export requires an authorised role and is audit-logged | M |

## 7. Non-functional requirements

Targets marked *(provisional)* are design targets, not measured results. They will be revisited once hardware and data are known.

| ID | Category | Requirement |
|---|---|---|
| NFR-PERF-001 | Performance | Single B-scan inference (non-interactive, with uncertainty) completes in ≤ 2 s on the reference GPU server *(provisional)* |
| NFR-PERF-002 | Performance | Click-guided refinement round trip ≤ 1 s at the client on the reference deployment *(provisional)* |
| NFR-PERF-003 | Performance | Volume of 128 B-scans segmented in ≤ 2 min on the reference GPU server *(provisional)* |
| NFR-REL-001 | Reliability | Failed inference never returns a partial result presented as complete. Failures are explicit |
| NFR-REP-001 | Reproducibility | Given the same model version, input, and config, inference output is identical (deterministic mode). MC-dropout sampling uses recorded seeds |
| NFR-REP-002 | Reproducibility | A training run can be reproduced from the recorded commit, config, dataset version, and environment lockfile |
| NFR-SEC-001 | Security | TLS 1.2+ for all network traffic. Encryption at rest for databases and object storage |
| NFR-SEC-002 | Security | No secrets in source code. Secrets come from environment/secret manager. Secret scanning in CI |
| NFR-SEC-003 | Security | Software Bill of Materials (SBOM) for every release. Dependency vulnerability scanning in CI |
| NFR-SEC-004 | Security | Authentication via OIDC. Sessions expire. MFA delegated to the identity provider |
| NFR-PRV-001 | Privacy | Personal data handled according to PDPA obligations (see regulatory doc). Data minimisation: store only fields needed for the purpose |
| NFR-PRV-002 | Privacy | No personal data in logs, metrics, MLflow parameters, or error messages |
| NFR-MNT-001 | Maintainability | Modular architecture. Engine has no dependency on API or UI code |
| NFR-MNT-002 | Maintainability | Automated tests for all engine modules. Line coverage target ≥ 80% for non-training engine code *(provisional)* |
| NFR-USA-001 | Usability | Usability engineering per IEC 62366-1: formative evaluations with representative users before feature freeze |
| NFR-DEP-001 | Deployability | Containerised services. On-premises and Singapore-region cloud deployments supported |
| NFR-OBS-001 | Observability | Structured logs, health endpoints, metrics for latency, error rate, queue depth, GPU utilisation |
| NFR-DOC-001 | Documentation | Architecture decisions recorded as ADRs. Docs versioned with code |

## 8. Success criteria

Clinical performance targets are **not set in this draft** because no data has been evaluated yet. Inventing targets would be speculation. The approach:

1. Before Phase 1 training, the Clinical Lead and ML lead perform a literature review of published retinal-layer segmentation performance on the chosen datasets and record it with citations.
2. Where multiple graders exist, measure **inter-grader variability** on our data.
3. Set the acceptance criterion for clinical validation as **non-inferiority to inter-grader variability** per layer, with a pre-specified margin agreed by the Clinical Lead and documented before the validation study.
4. Product success metrics (to be baselined): annotation time per B-scan with vs without AI assistance; proportion of B-scans accepted without correction; reviewer agreement.

## 9. Assumptions

- A-1: Retinal OCT B-scans from at least one dataset with suitable licence/consent will be available for Phase 1 (currently **not** available).
- A-2: Expert graders will be available for annotation and review from Phase 5.
- A-3: A GPU server (or Singapore-region cloud GPU) will be available from Phase 2.
- A-4: Initial deployments are single-tenant (one hospital/site per deployment).

## 10. Open questions

| # | Question | Owner |
|---|---|---|
| Q-1 | Which dataset(s) will be used first, and do their licences permit commercial use? | Product / Legal |
| Q-2 | Which OCT devices must v1 support (Heidelberg Spectralis, Zeiss Cirrus, Topcon, Optovue, …)? | Clinical Lead |
| Q-3 | Final canonical layer set for v1 (e.g. 7 vs 8 layers, choroid included?) | Clinical Lead |
| Q-4 | Target markets beyond Singapore (affects regulatory scope) | Management |
| Q-5 | Deployment model for first customers: on-premises vs cloud? | Management |
| Q-6 | Is click-guided refinement (FR-ANN-004) required for first release or a fast-follow? | Product |
