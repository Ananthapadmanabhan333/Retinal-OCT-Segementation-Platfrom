# Experiment Report: oct5k-rls-unet-s20261121-20261120T210151Z-01970010

> RESEARCH USE ONLY - NOT FOR CLINICAL USE. No regulatory clearance.
> **Research-only data** (image licence not granted). Results below are validation-set
> measurements of this single run. They are **not** clinical performance claims and **not**
> test-set results: the test split was not used.

## 1. Run identity

| Field | Value |
|---|---|
| MLflow run ID | `019700103bf2456ea44b0e6a47f4b2ab` (experiment `rls-attention-comparison`) |
| Config | `oct5k-rls-unet-s20261121`, hash `sha256:51b0e1695562b3bd7d00a9c34b52943b2c0ba76b4c6934b3b233291f97365ffd` |
| Dataset / split | `oct5k@333023d671fd` / `1452ba0402a2` (ontology 0.2.0-draft) |
| Code | git `149ef9d2dfa8109b3b911e756fd43db4cca50196` (dirty), engine 0.1.0.dev0 |
| Device | NVIDIA GeForce RTX 4060 Laptop GPU; torch 2.14.1+cu130, MONAI 1.6.1 |
| Model | rls_unet, channels [32, 64, 128, 256, 512], strides [2, 2, 2, 2], res units 2, norm batch, dropout 0.1, 7,762,630 parameters |
| Data | 297 validation B-scans; train patches [256, 256], batch 8, label strategy `random_grading` |
| Training | adamw lr 0.0003, cosine (warm-up 3), Dice x1.0 + CE x1.0, AMP True, deterministic True, seed 20261121 |

## 2. Outcome

- Epochs run: **102** / 150 (early stopping, patience 20)
- Best epoch (max validation foreground Dice): **82**
- Total training time: **583.0 min**; mean epoch 342.9 s
- GPU utilisation (nvidia-smi samples, epoch means): mean 85 %, range 77-89 %
- Peak GPU memory allocated by PyTorch: 1356 MiB

### Validation metrics at best epoch (foreground classes = [1, 2, 3, 4])

- Foreground Dice **0.9293**, IoU **0.8717**; all-class Dice 0.9516; validation loss 0.0872
- Human inter-grader reference on the same validation scans: foreground Dice **0.9211** (891 grading pairs). Model metrics average over all usable gradings per scan.

| Class | Label | Val Dice | Val IoU | Inter-grader Dice (same val scans) |
|---|---|---|---|---|
| 0 | vitreous | 0.9951 | 0.9904 | 0.9964 |
| 1 | ilm_opl | 0.9690 | 0.9402 | 0.9640 |
| 2 | opl_isos | 0.9616 | 0.9264 | 0.9554 |
| 3 | os | 0.9093 | 0.8352 | 0.8962 |
| 4 | rpe | 0.8776 | 0.7850 | 0.8690 |
| 5 | sub_rpe | 0.9969 | 0.9938 | 0.9980 |

> **Comparability caveat:** model scores average agreement with *each* usable grading, whereas the inter-grader column compares graders *with each other*. A model trained on all gradings tends towards their average, which agrees with each individual grader more than graders agree with one another. Model > inter-grader therefore does **not** imply better-than-human accuracy. It is context only.

## 3. Curves

![training_curves](training_curves.png)
![validation_curves](validation_curves.png)

## 4. Per-epoch history (subsampled)

| Epoch | Train loss | Val loss | Val Dice fg | Val IoU fg | LR | Epoch s | GPU util % |
|---|---|---|---|---|---|---|---|
| 1 | 1.9775 | 1.5684 | 0.8161 | 0.7094 | 7.50e-05 | 16.9 | 89 |
| 7 | 0.3033 | 0.2314 | 0.9170 | 0.8509 | 3.00e-04 | 15.7 | 89 |
| 13 | 0.1803 | 0.1291 | 0.9189 | 0.8542 | 2.97e-04 | 15.7 | 87 |
| 19 | 0.1660 | 0.1191 | 0.9205 | 0.8570 | 2.92e-04 | 15.9 | 87 |
| 25 | 0.1419 | 0.1038 | 0.9223 | 0.8604 | 2.85e-04 | 15.9 | 86 |
| 31 | 0.1402 | 0.1243 | 0.9231 | 0.8614 | 2.76e-04 | 16.1 | 87 |
| 37 | 0.1467 | 0.1274 | 0.9227 | 0.8610 | 2.64e-04 | 16.2 | 80 |
| 43 | 0.1218 | 0.1016 | 0.9255 | 0.8655 | 2.51e-04 | 16.4 | 85 |
| 49 | 0.1458 | 0.1084 | 0.9226 | 0.8610 | 2.36e-04 | 16.3 | 87 |
| 55 | 0.1227 | 0.0975 | 0.9251 | 0.8649 | 2.20e-04 | 16.3 | n/a |
| 61 | 0.1140 | 0.1013 | 0.9264 | 0.8669 | 2.02e-04 | 16.1 | n/a |
| 67 | 0.1188 | 0.0896 | 0.9271 | 0.8680 | 1.84e-04 | 16.7 | n/a |
| 73 | 0.1158 | 0.0913 | 0.9266 | 0.8674 | 1.65e-04 | 14.9 | n/a |
| 79 | 0.1055 | 0.0951 | 0.9261 | 0.8666 | 1.46e-04 | 15.0 | n/a |
| 85 | 0.1073 | 0.0898 | 0.9283 | 0.8699 | 1.27e-04 | 14.9 | n/a |
| 91 | 0.1087 | 0.0857 | 0.9288 | 0.8709 | 1.08e-04 | 15.1 | n/a |
| 97 | 0.1005 | 0.0870 | 0.9270 | 0.8683 | 9.00e-05 | 19.7 | n/a |
| 102 | 0.1004 | 0.0883 | 0.9275 | 0.8684 | 7.58e-05 | 20.4 | n/a |

## 5. Artefacts

- Best checkpoint: `checkpoints/oct5k-rls-unet-s20261121-20261120T210151Z-01970010/best.pt` (epoch 82, `sha256:04ea98965357458828cd46616f97d8dbe493c2d99806039c75cebd7cdb93400d`)
- Last checkpoint: `checkpoints/oct5k-rls-unet-s20261121-20261120T210151Z-01970010/last.pt` (epoch 102, `sha256:8903f5920968d6dfdff99fbf52d69a0c56603fc87f357e0bf9ac7b1753c58d2f`)
- Segmentation visualisations (6, contain research-only images, git-ignored): `checkpoints/oct5k-rls-unet-s20261121-20261120T210151Z-01970010/visualizations/`
- All metrics per epoch: MLflow run above and `history.json` in the run directory.

## 6. Limitations

- Single run, single seed; validation set is 297 B-scans from a handful of volumes, so metrics have wide, unquantified uncertainty.
- Labels are model-assisted manual gradings; three graders' boundaries differ (see inter-grader column).
- Overlap metrics only; boundary-distance metrics, calibration and uncertainty are not yet evaluated (later WPs).
- Spatial calibration unverified, so no micrometre measurements.
- Seeded, but not bit-reproducible on GPU: PyTorch's CUDA cross-entropy kernel (nll_loss2d) has no deterministic implementation (warned at run time).
- Research-only images; not usable for any commercial or clinical claim.
