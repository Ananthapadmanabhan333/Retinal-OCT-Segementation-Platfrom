# 8. Risk assessment

Part of the audit RLS-AUD-001 ([index](README.md)). Summarises the live risk register
(RLS-RSK-001 v0.2) and the threat model (RLS-THM-001), plus research risks found by this
audit. Ratings are qualitative (likelihood × severity, 1–5 each), not measured probabilities.
This is **not** an ISO 14971 risk management file.

## 8.1 Highest risks now

| ID | Risk | Rating | Status | Needed |
|---|---|---|---|---|
| P-01/P-02 | Only research-only training data (OCT5k images unlicensed) | 20 / 16 | Open | Licensed or consented clinical data with IRB approval **[Legal]** |
| H-02 | Domain shift: single device (Spectralis), single source, three diagnosis groups | 16 | Open | Multi-device, multi-site data; external validation **[Clinical]** |
| P-07 | HSA position on model updates (continual learning) | 16 | Open | RA consultation **[RA]** |
| P-10 | No QMS | 16 | Open | QMS establishment |
| R-A1 (new) | Comparative claim on attention gates unsupported: Attention U-Net run crashed | 12 | Open | Rerun queued after the study |
| R-A2 (new) | Continual-learning conclusions pending; single dataset, simulated corrections | 12 | Running | Complete study; repeat with real corrections |
| R-A3 (new) | Validation set used both for checkpoint selection and for reported metrics → optimistic | 9 | Mitigated by stating it; test split locked | Use the pre-registered test evaluation and external data |
| S-10 | Encryption keys not yet escrowed | 10 | Open | Owner action |
| S-15 | Plaintext pre-encryption copy of blobs on disk | 12 | Open | Owner deletes after confirming backup |
| G-01/G-04 | Database files and engine copies not encrypted by the app; disk encryption unverified | 8 | Open | Full-disk encryption on hosts holding data |

## 8.2 Patient-safety hazards (preliminary, from RLS-RSK-001 §2)

All remain **preliminary**: no clinical use, no hazard analysis with clinicians yet. Controls
that now exist in software:

| Hazard | Control implemented | Verified by |
|---|---|---|
| H-01 automation bias | Review gating, two-person approval, uncertainty-ranked review regions, quality warnings requiring acknowledgement | Integration tests; **no usability study** |
| H-03 model update degrades performance | Gates incl. forgetting, approval, rollback, locked inference | Unit + integration tests; gate policy **provisional** |
| H-06 miscalibrated uncertainty | Calibration measured (ROI ECE 0.026 on validation); never presented as correctness probability | Uncertainty report; **no out-of-distribution test** |
| H-07 wrong physical scale | µm disabled without verified spacing | Unit tests |
| H-09 impossible layer order | Quality check flags order violations; boundary editing keeps neighbours ordered | Unit + integration tests |
| H-10 wrong model version | Version recorded with every prediction; hash-verified loading; approved champion only | Integration tests |

## 8.3 Residual risk statement

The software controls reduce the likelihood of using an unvalidated model or wrong ground
truth. They do not reduce the dominant research risks: unlicensed training data, one device,
small validation and test sets, and no clinical evaluation. **The system must not be used for
patient care.**
