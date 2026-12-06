# 11. Research paper draft

Part of the audit RLS-AUD-001 ([index](README.md)). **Draft for internal review.**

> Status: the sections on the Attention U-Net comparison and on continual learning have **no
> results yet**. They are marked `[PENDING: …]` and must not be filled with expected values.
> Every number below is copied from [03-results-and-analysis.md](03-results-and-analysis.md).

---

## A governed human-in-the-loop platform for retinal layer segmentation in OCT: design and validation-set evaluation

### Abstract

**Purpose.** Retinal layer segmentation of OCT B-scans is labour-intensive to correct. We
describe a research platform that combines a convolutional segmentation model, uncertainty
display, expert correction and governed model updates. We also report its first validation-set
evaluation.

**Methods.**
- Data: OCT5k layer annotations on 60 Heidelberg Spectralis volumes (AMD, DME, normal), with
  three manual gradings per B-scan.
- Split: 70/15/15, group-disjoint by volume.
- Models: a MONAI U-Net and an in-house U-Net (three seeds), trained with Dice plus
  cross-entropy at native resolution.
- Uncertainty: Monte-Carlo dropout (T = 20).
- Model updates: a champion–challenger process with validation gates and two-person approval.
- A pre-registered study compares full retraining, fine-tuning and fine-tuning with experience
  replay when a new disease group arrives.

**Results (validation, 297 B-scans, 9 volumes).**
- Foreground Dice: 0.9313 for the MONAI U-Net; 0.9270–0.9310 for the in-house seeds. The
  inter-grader agreement on the same scans was 0.9211.
- Mean absolute boundary error: 1.14–2.24 px.
- Predictive entropy ranked erroneous pixels in the retinal region with AUROC 0.940.
- Image-level boundary-zone entropy correlated with boundary error: Spearman ρ = 0.843, 95 %
  cluster-bootstrap CI 0.739–0.893.
- `[PENDING: attention comparison]`. `[PENDING: continual-learning study, single test-split
  evaluation]`.

**Conclusions.** On one public single-vendor dataset, a standard U-Net reaches inter-grader
level overlap on validation data, and MC-dropout entropy marks where it errs. These are
optimistic, single-site, validation-only findings. The model has had no clinical validation and
no regulatory review.

### 1. Introduction

Layer thickness from OCT is used in the management of AMD, DME and other retinal diseases.
Automatic segmentation reduces manual effort, but errors need expert correction. Corrected data
could improve the model, but uncontrolled retraining risks silent regressions and catastrophic
forgetting. We designed a platform where:
- the active model changes only through a recorded gate-and-approval process;
- uncertainty is displayed as model confidence, never as clinical certainty;
- every model and dataset version is traceable.

### 2. Methods

#### 2.1 Data

- **Dataset.** OCT5k: 1,672 annotated B-scans from 60 volumes, 3 gradings each (4 placeholder
  gradings excluded). Annotations are CC0. The images carry no licence, so all models trained
  here are research-only.
- **Labels.** Six bands from five boundaries.
- **Version.** Dataset version `oct5k@333023d671fd`.
- **Split.** `1452ba0402a2`: group-disjoint by volume, stratified by diagnosis, seed 20261121.
  - Train 1,108 B-scans.
  - Validation 297.
  - Test 267, locked.

#### 2.2 Models and training

- **Models.**
  - MONAI U-Net: channels 32–512, 2 residual units, dropout 0.1, 6.50 M parameters.
  - In-house U-Net: 7.76 M parameters.
  - In-house Attention U-Net: the same blocks with additive attention gates.
- **Training.**
  - 256 × 256 patches;
  - augmentation: lateral flip, intensity scale and shift, gamma, Gaussian noise;
  - AdamW, lr 3·10⁻⁴, cosine schedule with 3 warm-up epochs, mixed precision;
  - up to 150 epochs, early-stopping patience 20;
  - selection by validation foreground Dice.

#### 2.3 Metrics

- Dice and IoU per class, averaged over usable gradings and then over images.
- Mean absolute boundary error and HD95, both in pixels (the dataset has no spacing).
- ECE with 15 bins.
- Error-detection AUROC and AURC.
- Statistical summaries use a paired volume-cluster bootstrap, because B-scans of one volume
  are correlated.

#### 2.4 Uncertainty

- MC dropout, p = 0.1, T = 20; normalisation layers frozen.
- Scores: predictive entropy, mutual information, predicted-class variance and one minus the
  maximum probability.
- Thresholds are chosen on half of the validation volumes and assessed on the other half.

#### 2.5 Governed continual learning (ADR-0020)

- **Lifecycle.** Expert-approved corrections enter a learning queue. A learning run snapshots
  the queue and trains a *candidate* from the current champion. The run uses one of three
  methods: full retraining, fine-tuning, or fine-tuning with a stratified replay buffer.
- **Gates.** Against the champion: forgetting on the original validation data, improvement on
  a subject-disjoint holdout of the corrections, per-image regression limits, calibration,
  inference time and functional checks.
- **Activation.** A reviewer other than the requester and the registrar must approve. An
  approval is valid only against the champion it was given for. Rollback restores a previously
  active model only. Nothing activates automatically.
- **Pre-registered study.**
  - Protocol hash recorded before training.
  - The base model is trained on Normal and AMD.
  - DME arrives in three rounds.
  - Three seeds.
  - The test split is evaluated once, after all training.

### 3. Results

#### 3.1 Segmentation (validation)

| Model | Dice fg | IoU fg | Boundary MAE (px) | HD95 (px) |
|---|---|---|---|---|
| MONAI U-Net | 0.9313 | 0.8751 | 1.21 | 2.95 |
| In-house U-Net (mean of 3 seeds; range) | 0.9291 (0.9270–0.9310) | 0.8714 | 1.63 (1.14–2.24) | 3.80 |
| Inter-grader agreement (same scans) | 0.9211 | | | |

#### 3.2 Uncertainty

- **Calibration (ROI).** ECE 0.0262 with MC averaging, 0.0300 for a single pass.
- **Error detection.** Entropy AUROC 0.940 in the ROI; 0.937 for inter-grader disagreement
  pixels.
- **Image level.** Boundary-zone entropy vs boundary MAE: ρ = 0.843 (0.739–0.893).
- **Number of samples.** Results are stable from T = 10.

#### 3.3 Attention gates

`[PENDING: paired comparison of U-Net vs Attention U-Net, 3 seeds each; rerun queued after
an out-of-memory failure on the first attempt.]`

#### 3.4 Continual learning

`[PENDING: new-group and old-group Dice per round, forgetting, annotation efficiency, gate
outcomes; single locked test-split evaluation after all training.]`

### 4. Discussion

- **Overlap.** The U-Net's overlap exceeds inter-grader agreement on validation scans. The
  figure is optimistic: validation selected the epoch, and there are only 9 validation volumes.
  `[TODO: related-work comparison with cited, checked sources; none is cited yet.]`
- **Seeds.** Variation between seeds in boundary error (1.14–2.24 px) is larger than the
  difference between architectures, so single-run comparisons would mislead.
- **Uncertainty.** Uncertainty is informative about error on this split. Whether it shortens
  expert correction time is the clinically relevant question, and we have not tested it.

### 5. Limitations

See [03-results-and-analysis.md §7](03-results-and-analysis.md#7-limitations):
- single vendor and site;
- unlicensed images;
- no pixel spacing;
- validation-only;
- no clinical reader study;
- no annotation-time measurement;
- active learning not implemented.

### 6. Conclusion

`[To be written after §3.3 and §3.4 have results.]`

### Statements

- **Intended use.** Research use only. Not a medical device. No clinical decisions.
- **Regulatory.** No regulatory submission, classification decision or approval exists. HSA
  classification is an open item for regulatory affairs.
- **Data.** Public, de-identified research data; no patient data from partners was used.
- **Code and data provenance.** Dataset, split, configuration and weights are content-hashed;
  MLflow run IDs are in the training reports.
