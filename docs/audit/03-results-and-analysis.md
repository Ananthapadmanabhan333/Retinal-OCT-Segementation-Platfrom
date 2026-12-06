# 5–7. Experimental results, comparative analysis and limitations

Part of the audit RLS-AUD-001 ([index](README.md)).

> RESEARCH USE ONLY. All numbers are **validation-split** measurements on research-only data
> (OCT5k, image licence not granted). Validation also selected each checkpoint's epoch, so the
> numbers are optimistic. **No test-split result exists yet.** Nothing here is a clinical
> performance claim.

Sources, all in the repository:
- `reports/audit/validation_metrics.json`: audit re-measurement on CPU, 2026-11-21 11:29 UTC,
  `scripts/audit_validation_metrics.py`;
- `reports/experiments/*/report.md`: training reports;
- `reports/experiments/uncertainty/oct5k-unet-baseline-…-mc20-val-…/report.md`.

## 5. Actual experimental results

### 5.1 Segmentation, validation split (297 B-scans, 9 volumes)

Foreground = ILM–OPL, OPL–IS/OS, OS, RPE (classes 1–4). Distances are in **pixels**: the
dataset has no pixel spacing. The human reference is inter-grader foreground Dice on the same
scans, 0.9211 (891 grading pairs).

| Model (run) | Params | Best epoch | Dice fg | IoU fg | Boundary MAE (px) | HD95 fg (px) | ECE (all labelled px) |
|---|---|---|---|---|---|---|---|
| MONAI U-Net baseline (`oct5k-unet-baseline-…0f9925f1`) | 6.50 M | 134 | **0.9313** | 0.8751 | 1.21 | 2.95 | 0.0040 |
| In-house U-Net, seed 20261121 | 7.76 M | 82 | 0.9293 | 0.8717 | 1.50 | 4.05 | 0.0042 |
| In-house U-Net, seed 20261122 | 7.76 M | 129 | 0.9310 | 0.8745 | 1.14 | 3.35 | 0.0041 |
| In-house U-Net, seed 20261123 | 7.76 M | 59 | 0.9270 | 0.8680 | 2.24 | 3.99 | 0.0048 |
| In-house U-Net, mean of 3 seeds | | | 0.9291 | 0.8714 | 1.63 | 3.80 | 0.0044 |

Per-boundary MAE (px), boundaries 1–5 in order:

| Run | B1 | B2 | B3 | B4 | B5 |
|---|---|---|---|---|---|
| baseline | 0.99 | 1.49 | 1.01 | 1.21 | 1.33 |
| seed 20261121 | 1.34 | 1.79 | 1.26 | 1.48 | 1.63 |
| seed 20261122 | 0.95 | 1.43 | 0.93 | 1.12 | 1.28 |
| seed 20261123 | 2.01 | 2.55 | 2.00 | 2.20 | 2.44 |

The Dice and IoU values above match the training reports to four decimals, so the audit
re-measurement agrees with training-time validation. No image lacked an HD95 value
(`hd95_missing = 0`).

### 5.2 Uncertainty (MC dropout, T = 20, baseline U-Net, validation)

| Measure | Value |
|---|---|
| ECE, ROI pixels: MC mean vs single deterministic pass | 0.0262 vs 0.0300 |
| Error detection AUROC, predictive entropy, ROI | 0.940 (AP 0.451 at error rate 0.059) |
| Agreement with inter-grader disagreement, entropy, ROI | AUROC 0.937 |
| Image-level Spearman ρ, boundary-zone entropy vs boundary MAE | 0.843 (95 % cluster-bootstrap CI 0.739–0.893; 297 images / 9 volumes) |
| Sensitivity to T | AUROC 0.938 at T = 2, 0.940 from T = 10 |

Thresholds were selected on half of the validation volumes and checked on the other half. None
is adopted: an operating point needs clinical governance and independent data.

**Model confidence is not clinical certainty.** These figures say where this model tends to be
wrong on these 9 volumes. They do not say a highlighted region is clinically abnormal, or that
an unhighlighted region is correct.

### 5.3 Training cost and resources

| Run | Epochs run | Training time | Mean epoch | Peak GPU memory (PyTorch) |
|---|---|---|---|---|
| baseline | 150 / 150 | 21.0 min | 8.3 s | 451 MiB |
| seed 20261121 | 102 (early stop) | 583.0 min | 342.9 s ⚠ | 1,356 MiB |
| seed 20261122 | 149 (early stop) | 95.1 min | 38.2 s | 1,358 MiB |
| seed 20261123 | 79 (early stop) | 53.9 min | 40.9 s | 1,358 MiB |

⚠ Seed 20261121 overlapped with other GPU work. Its time is not representative; its accuracy
is not affected.

### 5.4 Inference time (CPU, indicative only)

Median single-B-scan latency on the laptop CPU (AMD, 16 logical CPUs) during the audit run:
95.7 ms for the baseline and 352–420 ms for the in-house U-Net seeds.

These are **not comparable** between models. The CPU was shared with the running
continual-learning study (GPU training plus its data loading), and the baseline was measured
first, with less contention. A GPU benchmark and a quiet-machine CPU benchmark are still to do
(roadmap "Now").

### 5.5 Results that do not exist yet

| Research question | State | Why |
|---|---|---|
| Attention U-Net vs U-Net (ADR-0016) | **No result** | First run crashed with CUDA out-of-memory (15:01 IST, 8 GB GPU shared with the desktop). Fixed by one-B-scan evaluation; rerun queued after the study |
| Full retraining vs fine-tuning vs replay; forgetting; rounds; annotation efficiency | **No result** | Pre-registered study running: seed 1 of 3, base model done. Full-retraining round 1 crashed once (cuDNN error during GPU sharing, recorded as a deviation) and was restarted at 12:20Z. Only the smoke run exists, and it is a software check, not a result |
| Test-split performance | **No result** | Locked for the study's single final evaluation |
| Annotation time with AI assistance | **No result** | No timing instrumentation, no annotators, no protocol |
| Active learning | **No result** | Not implemented |
| GPU inference latency and memory at deployment | **No result** | GPU busy with the study |

**Disclosure.** The audit script's first version loaded the test-split tensors into memory
(through `load_splits`) together with the validation split. It computed no prediction, metric
or statistic on them, and no test image was displayed. The script now loads the validation
split only (`only=("val",)`). The study's test-access record is untouched
(`test_access_started_at` is unset).

## 6. Comparative analysis

1. **Against human agreement.** All four models exceed the inter-grader foreground Dice on the
   same scans (0.927–0.931 vs 0.921). The comparison is optimistic, for three reasons:
   - validation picked the epoch;
   - model scores average over all gradings, while the inter-grader figure compares one grader
     with another;
   - there are only 9 volumes from one device.

   The PRD target (non-inferiority to inter-grader variability on boundary error, per layer,
   agreed with the Clinical Lead) **has not been tested**: there is no agreed margin and no
   independent test data.
2. **MONAI baseline vs in-house U-Net.** The baseline is at least as good on every metric (Dice
   0.9313 vs a seed mean of 0.9291), with fewer parameters. The seed spread of the in-house
   model is wide on boundary MAE (1.14–2.24 px). With one baseline run and three in-house seeds,
   nothing supports a difference in either direction.
3. **Seed sensitivity.** The 20261123 seed stopped early at epoch 79, with its best epoch at 59.
   Its boundary MAE is about twice that of seed 20261122. Patience 20 on a noisy validation
   curve can stop a run early, which matters for the continual-learning recipes, since they
   also use early stopping (see ADR-0020, known deviations).
4. **Uncertainty.** MC averaging slightly improves calibration over a single pass, and entropy
   ranks erroneous pixels well (AUROC 0.94 in the ROI). The image-level association with
   boundary error is strong on this split. These numbers come from a single model on 9 volumes,
   so they show the method can work. They do not validate it.

## 7. Limitations

- **Data:**
  - one public dataset from one device vendor (Heidelberg Spectralis);
  - images have no licence (research only);
  - no pixel spacing, so no micrometre figures;
  - volume = subject is an assumption;
  - diagnosis labels come from folder names.
- **Evaluation:**
  - validation only, and it also drives selection;
  - 9 validation volumes;
  - no external or test-set result;
  - no subgroup analysis beyond the three diagnosis folders.
- **Statistics:** descriptive only; cluster bootstrap over 9 volumes gives wide intervals; no
  pre-specified hypothesis tests outside the continual-learning protocol.
- **Reproducibility:**
  - GPU runs are not bit-reproducible (non-deterministic CUDA cross-entropy);
  - one seed of the in-house U-Net was slowed by other GPU work;
  - CPU latencies were taken on a busy machine.
- **Clinical meaning:** no clinician has reviewed outputs; the OPL boundary definition differs
  between the dataset paper and its README (open question for the Clinical Lead); confidence
  scores are model-internal and uncalibrated for clinical decisions.
- **Missing arms:** Attention U-Net, continual learning, annotation time and active learning
  (§5.5).
