# 2–4. Research methodology, dataset and experimental setup

Part of the audit RLS-AUD-001 ([index](README.md)).

## 2. Research methodology

| Question | Method | Status |
|---|---|---|
| Can a 2D U-Net segment the OCT5k retinal bands at the level of human inter-grader agreement? | Supervised training on all usable gradings (random grading per sample); model selection by validation foreground Dice; comparison against inter-grader Dice on the same scans | Measured (validation only) |
| Do attention gates help? (ADR-0016) | Controlled comparison: in-house U-Net vs Attention U-Net built from the same blocks, identical recipe, 3 seeds, paired volume-cluster bootstrap | **U-Net arm done; Attention arm not completed** (out-of-memory crash, rerun queued) |
| Does MC-dropout uncertainty indicate errors? | T = 20 dropout samples; calibration (ECE, Brier, NLL); error detection (AUROC, AURC); image-level correlation with error; threshold transfer across validation halves | Measured on validation (baseline U-Net) |
| How do full retraining, fine-tuning and fine-tuning with replay compare when a new disease group arrives? | Pre-registered simulation (ADR-0020 §6): base on Normal + AMD, DME arrives in 3 rounds, 3 seeds, single final evaluation on the locked test split | **Running**; no results |
| Does AI assistance reduce annotation time? | Not designed yet: needs real annotators and a timing protocol | Not started |
| Active learning (choosing which scans to annotate) | Not implemented; only an uncertainty **ranking** of regions for review exists | Not implemented |

Principles followed throughout: no result is reported that was not measured; the test split is
used only once, by the pre-registered study; every report states that validation data also
selected the checkpoint; uncertainty is never presented as clinical certainty; no threshold is
adopted without validation.

## 3. Dataset

| Item | Value |
|---|---|
| Source | OCT5k (layer annotations, CC0) on images from Rasti et al. 2018 (Heidelberg Spectralis), datasheet `docs/datasets/oct5k.md` |
| Licence | Annotations CC0; **images have no licence → research-only**; no commercial use of models trained on them (owner decision 2026-11-21) |
| Content | 60 annotated volumes (folders: AMD 21, DME 19, Normal 20); 1,672 annotated B-scans; 3 manual gradings each (4 placeholder gradings excluded) |
| Geometry | 512 rows × 496 columns, uint8; **no pixel spacing** → all distances in pixels |
| Labels | 6 bands from 5 boundaries: vitreous (0), ILM–OPL (1), OPL–IS/OS (2), OS (3), RPE (4), sub-RPE (5); foreground = classes 1–4 |
| Version | `oct5k@333023d671fd` (content-hashed) |
| Split | `1452ba0402a2`: 70/15/15, group-disjoint by volume (duplicate-linked groups merged), stratified by diagnosis, seed 20261121 |

| Split | B-scans | Volumes (AMD / DME / Normal) | B-scans (AMD / DME / Normal) |
|---|---|---|---|
| Train | 1,108 | 15 / 13 / 14 | 457 / 289 / 362 |
| Validation | 297 | 3 / 3 / 3 | 183 / 57 / 57 |
| Test (locked) | 267 | 3 / 3 / 3 | 99 / 57 / 111 |

Known issues (datasheet §6): folder diagnosis counts differ from the paper; 62 unlabelled
B-scans; placeholder gradings excluded; volume = subject is an **assumption** (fellow eyes
cannot be detected); OPL boundary definition differs between paper and README (Clinical Lead
to confirm). Inter-grader foreground Dice on the validation scans: **0.9211** (891 pairs).

## 4. Experimental setup

| Item | Value |
|---|---|
| Hardware | One laptop: NVIDIA GeForce RTX 4060 Laptop GPU (8 GB), 16 logical CPUs, Windows 11 |
| Software | Python 3.11.9, PyTorch 2.14.1+cu130, MONAI 1.6.1; locked with `uv.lock` |
| Input | Native resolution; training patches 256 × 256; per-B-scan percentile normalisation |
| Augmentation | Lateral flip 0.5, intensity scale 0.9–1.1, shift ±0.05, gamma 0.8–1.25, Gaussian noise 0.02 |
| Loss / optimiser | Dice + cross-entropy (1:1); AdamW lr 3e-4, weight decay 1e-4; cosine schedule, 3 warm-up epochs; AMP; gradient clip 5 |
| Epochs | ≤ 150 with early-stopping patience 20 (the baseline ran all 150; in-house U-Net seeds stopped at 102, 149 and 79) |
| Models | MONAI U-Net (6.50 M parameters); in-house U-Net (7.76 M); in-house Attention U-Net (same blocks + attention gates) |
| Selection | Best validation foreground Dice |
| Metrics | Dice and IoU per class (mean over usable gradings, then images); boundary MAE and HD95 in pixels; ECE (15 bins); inference latency; peak GPU memory (PyTorch allocator) |
| Statistics | Paired volume-cluster bootstrap (B-scans of a volume are correlated); descriptive, no hypothesis test |
| Uncertainty | MC dropout p = 0.1, T = 20, seed 0; dropout sampled, normalisation frozen |
| Continual-learning study | `configs/continual/oct5k-dme-incremental.yaml`, protocol hash recorded in ADR-0020 §6 |
| Reproducibility caveat | Seeded and deterministic flags on, but CUDA cross-entropy has no deterministic kernel: runs are **not bit-reproducible** on GPU |
| Confounder | Several runs overlapped with other GPU work; the first in-house U-Net seed averaged 343 s/epoch vs about 40 s for the others. Accuracy is not affected; its **time** figures are |
