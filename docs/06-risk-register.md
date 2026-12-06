# Risk Register

| Field | Value |
|---|---|
| Document ID | RLS-RSK-001 |
| Version | 0.2 (Draft) |
| Status | Draft — awaiting review |
| Date | 2026-11-20; security section updated 2026-11-21 (RLS-SRR-001) |
| Prepared by | AI-assisted draft (Claude Code) — requires human review |
| Owner | TBD (Technical Lead for P/S risks; Risk Management Lead for H risks) |

> **Scope and limitations.** This register mixes **project/technical risks (P)**, **security/privacy risks (S)**, and a **preliminary list of patient-safety hazards (H)**. It is **not** an ISO 14971 risk management file. The H-items are early input to the formal hazard analysis, which needs a risk management plan, defined acceptability criteria, and clinical input. Likelihood and severity scores are **qualitative engineering estimates**, not measured probabilities.

## 1. Scoring

| Score | Likelihood (L) | Severity (S) — project/security | Severity (S) — patient safety (preliminary) |
|---|---|---|---|
| 1 | Rare | Negligible | Negligible: inconvenience |
| 2 | Unlikely | Minor delay/cost | Minor: temporary, no intervention |
| 3 | Possible | Significant delay/cost | Serious: delayed or incorrect management, reversible |
| 4 | Likely | Major: phase failure, breach | Critical: irreversible harm (e.g. vision loss from missed progression) |
| 5 | Almost certain | Project-threatening | Catastrophic |

Risk rating = L × S. **≥ 15 High**, 8–14 Medium, ≤ 7 Low. For H-items the rating only prioritises analysis work. Acceptability is decided under the ISO 14971 plan.

## 2. Patient-safety hazards (preliminary)

| ID | Hazard / hazardous situation | Cause(s) | Potential harm | L | S | Rating | Proposed risk controls | Linked reqs |
|---|---|---|---|---|---|---|---|---|
| H-01 | Incorrect segmentation accepted without adequate review | Automation bias; plausible-looking error; time pressure | Wrong layer thickness → missed/delayed diagnosis or progression (e.g. glaucoma) | 3 | 4 | 12 | Intended use requires professional review; AI output visibly labelled; uncertainty flags; "needs review" gating; usability evaluation of review workflow; validation vs inter-grader variability | FR-ANN-010, FR-UNC-003, NFR-USA-001 |
| H-02 | Degraded performance on unseen devices, populations, or pathologies (domain shift) | Training data from limited devices/sites/diseases | Systematic measurement error | 4 | 4 | 16 | Restrict intended use to validated devices; per-device/subgroup validation; input QC; distribution-shift monitoring; out-of-distribution warnings | FR-EVA-003, FR-EVA-006, FR-ING-006 |
| H-03 | Model update degrades performance (catastrophic forgetting) or learns from wrong corrections | Continual learning on biased/erroneous/malicious annotations | Systematic error introduced after release | 3 | 4 | 12 | No automatic deployment; locked test set; champion/challenger gates; forgetting metrics; annotation review/adjudication; human approval; rollback | FR-HIL-001…007, ADR-0007 |
| H-04 | Result associated with wrong patient/eye/scan | ID mapping error; UI confusion; caching bug | Wrong clinical decision for a patient | 2 | 4 | 8 | Hash-linked lineage; display of series identifiers and laterality on every view; integration tests on association; no client-side result caching across studies | FR-SEG-007 |
| H-05 | Spurious output on poor-quality input | Low signal, motion/blink artefacts, clipping, off-centre scans | Misleading measurement | 4 | 3 | 12 | Image-quality checks; reject/flag low-quality; uncertainty flags | FR-ING-006 |
| H-06 | Uncertainty miscalibrated → false reassurance | MC dropout under-estimates uncertainty out-of-distribution | Erroneous region not reviewed | 3 | 4 | 12 | Calibration evaluation per version; avoid presenting uncertainty as correctness probability; usability testing of uncertainty display | FR-UNC-004, FR-UNC-005 |
| H-07 | Wrong physical scale → wrong thickness (µm) | Missing/incorrect spacing metadata; resampling bug | Wrong measurement values | 3 | 4 | 12 | Require spacing from trusted metadata; disable µm measurements when absent; unit tests on spacing propagation | FR-ING-002, FR-SEG-005 |
| H-08 | Orientation/laterality error | Axis convention mismatch between readers, engine, Slicer | Layers mis-ordered; OD/OS swapped | 2 | 3 | 6 | Single documented axis convention; laterality only from metadata; orientation tests per reader and Slicer round-trip | Arch §5.1 |
| H-09 | Anatomically impossible output (layer order violated) | Model error in pathology | Misleading measurements | 3 | 3 | 9 | Topology enforcement + flagging of corrected columns | FR-SEG-003 |
| H-10 | Output shown from a different model version than believed | Deployment drift; client/server mismatch | Unvalidated model used clinically | 2 | 4 | 8 | Model version embedded in every result and displayed; hash verification at load; site pinning | FR-MOD-004, FR-MOD-005 |
| H-11 | Use error: overlay colours, opacity, or uncertainty map misread | UI design | Misinterpretation | 3 | 3 | 9 | IEC 62366-1 process; colour-blind-safe palettes; legends; formative testing | NFR-USA-001 |

## 3. Security and privacy risks

Status column (added in v0.2): **Implemented** = control in code and tested;
**Partial**; **Open**. Evidence and threat links: RLS-SEC-001, RLS-THM-001.

| ID | Risk | L | S | Rating | Mitigation | Status (2026-11-21) |
|---|---|---|---|---|---|---|
| S-01 | PHI leakage via DICOM headers, private tags, burned-in text, filenames, or logs | 3 | 4 | 12 | Versioned de-identification profile; quarantine on failure; burned-in text check; PHI-free logging policy + automated tests; pseudonymous IDs | Partial: DICOM refused, file names not stored, identifier checks on pseudonyms and case labels, no PHI in logs; burned-in text check not built (no DICOM path yet) |
| S-02 | Unauthorised access to API or data | 3 | 4 | 12 | OIDC + RBAC, deny-by-default; MFA at IdP; network segmentation; audit log; pen testing (P7) | Partial: local accounts with Argon2id, MFA (admins), RBAC, rate limits, audit; no IdP; MFA for other privileged roles open (G-03); no pen test (G-08) |
| S-03 | Tampering with model artefacts or dependencies (supply chain) | 2 | 5 | 10 | Lockfiles; hash verification; artefact signing (P7); SBOM; dependency/container scanning | Partial: lockfiles, hash-verified weights, `weights_only` loading; no SBOM or signing (G-08) |
| S-04 | Known vulnerabilities in dependencies (incl. MLflow, which has a history of CVEs) | 4 | 3 | 12 | Automated scanning in CI; patch process; MLflow internal-only, no internet exposure | Partial: `pnpm audit` clean; Python scanning missing (G-08); MLflow local only |
| S-05 | Data poisoning via malicious or careless annotations | 2 | 4 | 8 | Review/adjudication; annotation outlier detection; per-annotator influence limits; approval gates | Partial: two-person review, QC, leakage checks, gates (ADR-0019/0020); no annotator-influence analysis |
| S-06 | Cross-border transfer of personal data (PDPA Transfer Limitation Obligation) | 3 | 4 | 12 | On-prem or Singapore-region hosting; data-flow inventory; contractual safeguards for any transfer; no foreign SaaS for PHI | Implemented for the current single-host set-up; assessment needed before any cloud or foreign access (RLS-DPA-001 §4) |
| S-07 | Audit log tampering or loss | 2 | 4 | 8 | Append-only table, hash chaining, periodic verification, off-system export | Partial: append-only triggers, hash chain, signed backup anchors; app role can bypass (G-02) |
| S-08 | Secrets committed to repository | 3 | 4 | 12 | `.env` git-ignored; `.env.example` only; pre-commit + CI secret scanning; rotation procedure | Implemented: git-ignored `.env`, detect-secrets hook; secrets never passed to job subprocesses |
| S-09 | Re-identification from retinal images themselves (biometric-like features) | 2 | 4 | 8 | Treat images as personal data unless anonymisation is assessed under PDPC guidance; access control; no public release of clinical images | Partial: images treated as personal data, encrypted at rest; anonymisation assessment open [LEGAL] |
| S-10 | Encryption keys lost (no escrow) → stored data and backups unrecoverable | 2 | 5 | 10 | Escrow procedure RLS-OPS-001 §2 | **Open** until escrow executed (G-05) |
| S-11 | Database files and engine correction sets readable from disk | 2 | 4 | 8 | Blob store and backups encrypted; full-disk encryption required | **Open** (G-01, G-04): disk encryption unverified |
| S-12 | Administrator satisfies a two-person rule with a second self-created account | 2 | 4 | 8 | Audit of user creation and role changes | **Open** (G-06): dual control needed |
| S-13 | Brute force of passwords/MFA, session fixation, token misuse | 3 | 4 | 12 | Fixed in review: MFA budget, session rotation, rate limits, narrow and revocable tokens | Implemented (`test_auth_hardening.py`) |
| S-14 | Denial of service via oversized uploads or inference load | 3 | 2 | 6 | Header-first size budget, PNG size check, chunk limits, MC cap | Partial (no global body limit or per-user quota, G-09) |
| S-15 | Plaintext safety copy of the blob store left on disk after the encryption migration | 3 | 4 | 12 | Owner to delete after confirming the encrypted backup | **Open** — owner action (RLS-OPS-001 §3.5) |
| S-16 | Personal data pasted into external AI or SaaS tools during development | 2 | 4 | 8 | Staff data-handling policy; development uses only public and synthetic data | Open — policy [LEGAL] |

## 4. Project and technical risks

| ID | Risk | L | S | Rating | Mitigation | Owner |
|---|---|---|---|---|---|---|
| **P-01** | **No dataset with suitable licence/consent available. Phase 1 training is blocked** | 4 | 5 | **20** | Decide dataset now (PRD Q-1); pursue clinical data partnership + IRB early; engineering continues on synthetic test fixtures only (never for claims) | Product / Legal |
| P-02 | Public OCT layer datasets may be licensed for non-commercial/research use only | 4 | 4 | 16 | Legal review of each dataset licence; record licence in dataset datasheet; separate "research-only" models from commercial-track models in the registry | Legal |
| P-03 | Insufficient expert annotation capacity; high inter-grader variability | 3 | 4 | 12 | Annotation guidelines; grader training; AI-assisted annotation; measure inter-grader agreement; budget graders early | Clinical Lead |
| P-04 | Vendor-proprietary OCT formats unreadable or legally restricted | 4 | 3 | 12 | DICOM OCT first; vendor export workflows; legal review before using reverse-engineered readers | Tech Lead |
| P-05 | Insufficient compute (8 GB laptop GPU) for training/sweeps | 4 | 3 | 12 | AMP, modest input sizes, gradient accumulation; GPU server/cloud by Phase 2 | Management |
| P-06 | 3D Slicer Python environment constraints / API changes between releases | 3 | 2 | 6 | Thin client with minimal dependencies (ADR-0003); pin supported Slicer versions; Slicer self-tests in CI | Tech Lead |
| P-07 | Regulatory constraints on continual learning (HSA change management) restrict "learning in production" | 4 | 4 | 16 | Design for locked clinical models + controlled periodic releases (ADR-0007); confirm pathway with RA/HSA early | RA |
| P-08 | Scope too large for team size (two clients + interactive + continual learning) | 4 | 4 | 16 | Phased roadmap with gates; MVP per phase; P4 can slip without blocking P5 | Product |
| P-09 | PyTorch / MONAI / CUDA version incompatibility, Windows-specific issues | 3 | 2 | 6 | Pin tested combination in lockfile; `check_env.py`; Linux CI parity via containers/WSL2 | Tech Lead |
| P-10 | QMS (ISO 13485) not yet established; development records may not meet design-control expectations | 4 | 4 | 16 | Start design controls now (this document set); appoint QA/RA owner; establish document control and design reviews at each phase gate | Management |
| P-11 | MLflow lacks enterprise-grade auth in OSS; exposure risk | 3 | 3 | 9 | Internal network only; reverse proxy auth if needed; governance source of truth in app DB (ADR-0010) | Tech Lead |
| P-12 | Dev/prod parity gap (Windows laptop vs Linux GPU servers) | 3 | 2 | 6 | Containerised services; CI on Linux; WSL2 testing | Tech Lead |
| P-13 | Docker Desktop requires a paid subscription for commercial use in larger organisations | 3 | 2 | 6 | Confirm company eligibility; alternatives: Docker Engine in WSL2, Podman, Rancher Desktop | Management |
| P-14 | Project folder path contains spaces; breaks some build tools (CMake/Slicer) | 3 | 1 | 3 | Clone repo to a space-free path when git is initialised | Tech Lead |
| P-15 | Published benchmark numbers are not comparable to our results (different splits, label sets) | 3 | 2 | 6 | Subject-level splits; documented protocol; never compare without matching protocol; cite sources | ML Lead |
| P-16 | Licence conflicts in dependencies or pretrained weights (copyleft, non-commercial) | 3 | 3 | 9 | Licence policy + automated checks; record weights provenance | Legal / Tech Lead |

## 5. Top risks requiring decisions now

1. **P-01 / P-02 — Dataset and licence.** Without a dataset, Phase 1 can build and test the engine only on synthetic fixtures, with no meaningful model results.
2. **P-07 / H-03 — Continual learning vs regulation.** The architecture assumes locked clinical models with governed releases. This needs RA confirmation.
3. **P-10 — QMS ownership.** A QA/RA owner should be named so design-control records are produced correctly from the start.
4. **H-02 — Domain shift.** The device list for v1 (PRD Q-2) determines data needs.

## 6. Review cadence

The register is reviewed at every phase gate, and whenever a new hazard, incident, or significant design change arises. Changes are made through version-controlled edits, with the reason recorded in the commit message.
