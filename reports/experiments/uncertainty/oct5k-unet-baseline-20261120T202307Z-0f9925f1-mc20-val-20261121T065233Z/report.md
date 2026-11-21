# Uncertainty Evaluation: oct5k-unet-baseline-20261120T202307Z-0f9925f1-mc20-val-20261121T065233Z

> RESEARCH USE ONLY - NOT FOR CLINICAL USE. No regulatory clearance.
> Research-only data. Split: **val** (297 B-scans, 9 volumes); the test split stays locked.
> All numbers are measured by this evaluation; no threshold in this report is approved for use.

## 1. Model confidence is not clinical certainty

- MC-dropout uncertainty measures how much **this model's** predictions vary when dropout is re-sampled. It reflects model (epistemic) variability and ambiguity it has learned from training labels.
- It is **not** the probability that a layer boundary, a measurement, or any diagnosis is correct. A low-uncertainty region can still be wrong, especially on images unlike the training data (other devices, pathologies, artefacts).
- It does not capture all sources of error (label noise, calibration of the reference standard, acquisition problems) and has not been validated clinically.
- Any use for flagging must go through validation on independent data and clinical governance (ADR-0007). This report only characterises behaviour on validation data.

## 2. Setup

| Item | Value |
|---|---|
| Checkpoint | `checkpoints/oct5k-unet-baseline-20261120T202307Z-0f9925f1/best.json` (`sha256:9f45e1a7362c0826b28c39777cbeacad4eaa4b6308470fbdba88e0f9e2591e74`) |
| Model | unet, dropout p=0.1 (dropout layers sampled; normalisation layers frozen in eval mode) |
| Data | `oct5k@333023d671fd` / split `1452ba0402a2` / `val` |
| MC samples T | 20 (seed 0); see §7 for sensitivity to T |
| Pixel populations | `all` = every labelled pixel; `roi` = reference or prediction in classes [1, 2, 3, 4] (retinal bands) |
| Reference | each usable grading counted separately (pixel x grading observations) |
| Scores (normalised to [0,1]) | entropy / ln C; mutual information / ln C; 4 x variance of predicted-class probability; (1 - max prob)/(1 - 1/C) |

## 3. Calibration

| Probabilities | Population | ECE | MCE | Brier | NLL | Accuracy | Mean confidence |
|---|---|---|---|---|---|---|---|
| MC mean | all | 0.0029 | 0.0749 | 0.0149 | 0.0268 | 0.9901 | 0.9930 |
| MC mean | roi | 0.0262 | 0.1630 | 0.0858 | 0.1520 | 0.9408 | 0.9671 |
| single deterministic pass | all | 0.0040 | 0.1165 | 0.0148 | 0.0274 | 0.9903 | 0.9943 |
| single deterministic pass | roi | 0.0300 | 0.1747 | 0.0875 | 0.1603 | 0.9411 | 0.9710 |

ECE uses 15 equal-width confidence bins. `all`-pixel figures are dominated by easy background and look better than the `roi` figures.

![reliability](reliability.png)

## 4. Error detection (does uncertainty point at wrong pixels?)

| Score | Population | AUROC | Average precision | Error rate | AURC | Oracle AURC | E-AURC |
|---|---|---|---|---|---|---|---|
| predictive entropy | all | 0.986 | 0.376 | 0.0099 | 0.00020 | 0.00005 | 0.00016 |
| predictive entropy | roi | 0.940 | 0.451 | 0.0592 | 0.00569 | 0.00179 | 0.00390 |
| mutual information | all | 0.961 | 0.269 | 0.0099 | 0.00068 | 0.00005 | 0.00063 |
| mutual information | roi | 0.919 | 0.410 | 0.0592 | 0.00856 | 0.00179 | 0.00677 |
| predictive variance (pred. class) | all | 0.932 | 0.285 | 0.0099 | 0.00132 | 0.00005 | 0.00127 |
| predictive variance (pred. class) | roi | 0.896 | 0.409 | 0.0592 | 0.01206 | 0.00179 | 0.01027 |
| 1 - max mean probability | all | 0.983 | 0.375 | 0.0099 | 0.00026 | 0.00005 | 0.00022 |
| 1 - max mean probability | roi | 0.938 | 0.444 | 0.0592 | 0.00603 | 0.00179 | 0.00424 |

AUROC 0.5 = no better than chance; average precision should be compared with the error rate (its chance level). AURC = area under the risk-coverage curve (lower is better); E-AURC = excess over an oracle that ranks every error last. Histogram-based with 1,000 score bins.

![risk coverage](risk_coverage_roc.png)

### Does model uncertainty coincide with where human graders disagree?

| Score | AUROC for inter-grader disagreement pixels (ROI) | Average precision | Disagreement rate |
|---|---|---|---|
| predictive entropy | 0.937 | 0.545 | 0.1015 |
| mutual information | 0.907 | 0.486 | 0.1015 |
| predictive variance (pred. class) | 0.874 | 0.478 | 0.1015 |
| 1 - max mean probability | 0.934 | 0.549 | 0.1015 |

## 5. Image-level uncertainty vs segmentation error

Spearman correlation across B-scans; 95% CI from a volume-cluster bootstrap (B-scans of one volume are not independent).

| Uncertainty score vs error | rho | CI | images / volumes | Interpretation |
|---|---|---|---|---|
| entropy_retina_mean vs error_1_minus_dice_fg | 0.733 | 95% CI 0.571 to 0.834 | 297 / 9 | positive association |
| entropy_retina_mean vs boundary_mae_px | 0.769 | 95% CI 0.617 to 0.842 | 297 / 9 | positive association |
| entropy_boundary_zone_mean vs error_1_minus_dice_fg | 0.735 | 95% CI 0.567 to 0.840 | 297 / 9 | positive association |
| entropy_boundary_zone_mean vs boundary_mae_px | 0.843 | 95% CI 0.739 to 0.893 | 297 / 9 | positive association |
| mutual_information_retina_mean vs error_1_minus_dice_fg | 0.768 | 95% CI 0.632 to 0.862 | 297 / 9 | positive association |
| mutual_information_retina_mean vs boundary_mae_px | 0.764 | 95% CI 0.600 to 0.852 | 297 / 9 | positive association |
| mutual_information_boundary_zone_mean vs error_1_minus_dice_fg | 0.732 | 95% CI 0.553 to 0.854 | 297 / 9 | positive association |
| mutual_information_boundary_zone_mean vs boundary_mae_px | 0.856 | 95% CI 0.771 to 0.901 | 297 / 9 | positive association |

## 6. Threshold validation (selection half -> held-out half of volumes)

Thresholds are **chosen on one half of the validation volumes and measured on the other half**. They illustrate the trade-off; none is adopted. An operating point must be chosen by clinical governance on independent data.

| Target coverage (selection) | Threshold (norm. entropy) | Selection: coverage / risk | Hold-out: coverage / risk kept / error rate flagged | Hold-out baseline risk |
|---|---|---|---|---|
| 0.95 | 0.344 | 0.950 / 0.0437 | 0.960 / 0.0359 / 0.4902 | 0.0539 |
| 0.90 | 0.217 | 0.900 / 0.0271 | 0.916 / 0.0213 / 0.4101 | 0.0539 |
| 0.80 | 0.056 | 0.801 / 0.0100 | 0.829 / 0.0067 / 0.2834 | 0.0539 |

| Target review fraction (images) | Threshold (retina mean entropy) | Hold-out flagged fraction | Hold-out mean (1-Dice fg): flagged / kept |
|---|---|---|---|
| 0.10 | 0.0644 | 0.000 | n/a / 0.0650 |
| 0.20 | 0.0537 | 0.045 | 0.0776 / 0.0644 |

## 7. Sensitivity to the number of MC samples

| T | AUROC (entropy, ROI) | ECE (ROI) | Pixels whose prediction differs from max T |
|---|---|---|---|
| 2 | 0.938 | 0.0316 | 0.00198 |
| 5 | 0.939 | 0.0304 | 0.00117 |
| 10 | 0.940 | 0.0298 | 0.00072 |
| 20 | 0.940 | 0.0296 | 0.00037 |
| 30 | 0.940 | 0.0295 | 0.00000 |

![convergence](convergence.png)

## 8. Outputs

- Pixel maps (prediction, mean probabilities, entropy, mutual information, variance; float16 NPZ, research-only, git-ignored): `checkpoints/oct5k-unet-baseline-20261120T202307Z-0f9925f1/uncertainty/mc20-val-20261121T065233Z/maps/`
- Region-level scores per B-scan (per predicted band, retina, boundary zone, per-A-scan profile): `checkpoints/oct5k-unet-baseline-20261120T202307Z-0f9925f1/uncertainty/mc20-val-20261121T065233Z/per_image.json`
- Visualisations (6; original / prediction / heatmap / overlay / side-by-side / profile; git-ignored): `checkpoints/oct5k-unet-baseline-20261120T202307Z-0f9925f1/uncertainty/mc20-val-20261121T065233Z/figures/`
- Machine-readable summary: `uncertainty_summary.json` (this folder).

## 9. Limitations

- One model, one split (9 volumes); threshold transfer is measured across only two halves of these volumes.
- The validation set was also used to select the checkpoint epoch.
- MC dropout with a model trained at p=0.1 is one approximation of epistemic uncertainty; deep ensembles or test-time augmentation may behave differently.
- Pixel observations within an image are highly correlated; pixel-level AUROC/ECE have no meaningful pixel-count-based CI.
- Not evaluated: out-of-distribution data (other devices/pathologies), which is where uncertainty matters most.
