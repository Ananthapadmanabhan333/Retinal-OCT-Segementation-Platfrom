# Experiment Report: oct5k-unet-baseline-20261120T202307Z-0f9925f1

> RESEARCH USE ONLY - NOT FOR CLINICAL USE. No regulatory clearance.
> **Research-only data** (image licence not granted). Results below are validation-set
> measurements of this single run. They are **not** clinical performance claims and **not**
> test-set results: the test split was not used.

## 1. Run identity

| Field | Value |
|---|---|
| MLflow run ID | `0f9925f1e8da466891531c9717d9e764` (experiment `rls-baselines`) |
| Config | `oct5k-unet-baseline`, hash `sha256:dacca6fdebb94e7b24ade090252e209a26354461d60d4bf6b13de1e724949d44` |
| Dataset / split | `oct5k@333023d671fd` / `1452ba0402a2` (ontology 0.2.0-draft) |
| Code | git `149ef9d2dfa8109b3b911e756fd43db4cca50196` (dirty), engine 0.1.0.dev0 |
| Device | NVIDIA GeForce RTX 4060 Laptop GPU; torch 2.14.1+cu130, MONAI 1.6.1 |
| Model | unet, channels [32, 64, 128, 256, 512], strides [2, 2, 2, 2], res units 2, norm batch, dropout 0.1, 6,502,797 parameters |
| Data | 297 validation B-scans; train patches [256, 256], batch 8, label strategy `random_grading` |
| Training | adamw lr 0.0003, cosine (warm-up 3), Dice x1.0 + CE x1.0, AMP True, deterministic True, seed 20261121 |

## 2. Outcome

- Epochs run: **150** / 150
- Best epoch (max validation foreground Dice): **134**
- Total training time: **21.0 min**; mean epoch 8.3 s
- GPU utilisation (nvidia-smi samples, epoch means): mean 65 %, range 53-71 %
- Peak GPU memory allocated by PyTorch: 451 MiB

### Validation metrics at best epoch (foreground classes = [1, 2, 3, 4])

- Foreground Dice **0.9313**, IoU **0.8751**; all-class Dice 0.9531; validation loss 0.0814
- Human inter-grader reference on the same validation scans: foreground Dice **0.9211** (891 grading pairs). Model metrics average over all usable gradings per scan.

| Class | Label | Val Dice | Val IoU | Inter-grader Dice (same val scans) |
|---|---|---|---|---|
| 0 | vitreous | 0.9954 | 0.9912 | 0.9964 |
| 1 | ilm_opl | 0.9703 | 0.9429 | 0.9640 |
| 2 | opl_isos | 0.9637 | 0.9303 | 0.9554 |
| 3 | os | 0.9104 | 0.8372 | 0.8962 |
| 4 | rpe | 0.8808 | 0.7899 | 0.8690 |
| 5 | sub_rpe | 0.9977 | 0.9954 | 0.9980 |

## 3. Curves

![training_curves](training_curves.png)
![validation_curves](validation_curves.png)

## 4. Per-epoch history (subsampled)

| Epoch | Train loss | Val loss | Val Dice fg | Val IoU fg | LR | Epoch s | GPU util % |
|---|---|---|---|---|---|---|---|
| 1 | 2.0216 | 1.3560 | 0.6808 | 0.5579 | 7.50e-05 | 9.3 | 64 |
| 11 | 0.1911 | 0.1360 | 0.9024 | 0.8299 | 2.98e-04 | 8.4 | 60 |
| 21 | 0.1590 | 0.1095 | 0.9213 | 0.8589 | 2.90e-04 | 8.3 | 66 |
| 31 | 0.1332 | 0.0993 | 0.9200 | 0.8569 | 2.76e-04 | 8.3 | 67 |
| 41 | 0.1116 | 0.1104 | 0.9116 | 0.8435 | 2.56e-04 | 8.3 | 68 |
| 51 | 0.1210 | 0.0942 | 0.9247 | 0.8646 | 2.31e-04 | 8.2 | 67 |
| 61 | 0.1124 | 0.0901 | 0.9272 | 0.8682 | 2.02e-04 | 8.3 | 66 |
| 71 | 0.1099 | 0.0899 | 0.9276 | 0.8691 | 1.71e-04 | 8.4 | 62 |
| 81 | 0.1056 | 0.0890 | 0.9275 | 0.8689 | 1.39e-04 | 8.4 | 62 |
| 91 | 0.1097 | 0.0835 | 0.9292 | 0.8717 | 1.08e-04 | 8.5 | 66 |
| 101 | 0.1061 | 0.0863 | 0.9303 | 0.8733 | 7.85e-05 | 8.4 | 66 |
| 111 | 0.0963 | 0.0846 | 0.9298 | 0.8726 | 5.24e-05 | 8.6 | 61 |
| 121 | 0.1013 | 0.0830 | 0.9302 | 0.8732 | 3.07e-05 | 8.3 | 66 |
| 131 | 0.0947 | 0.0822 | 0.9310 | 0.8746 | 1.44e-05 | 8.3 | 64 |
| 141 | 0.0950 | 0.0838 | 0.9309 | 0.8743 | 4.40e-06 | 8.2 | 67 |
| 150 | 0.0945 | 0.0827 | 0.9309 | 0.8744 | 1.03e-06 | 8.4 | 62 |

## 5. Artefacts

- Best checkpoint: `checkpoints/oct5k-unet-baseline-20261120T202307Z-0f9925f1/best.pt` (epoch 134, `sha256:9f45e1a7362c0826b28c39777cbeacad4eaa4b6308470fbdba88e0f9e2591e74`)
- Last checkpoint: `checkpoints/oct5k-unet-baseline-20261120T202307Z-0f9925f1/last.pt` (epoch 150, `sha256:7644bba273126169e564fd437a05571c5cf3c81ee02b3c44d73fabb8bf4060fc`)
- Segmentation visualisations (6, contain research-only images, git-ignored): `checkpoints/oct5k-unet-baseline-20261120T202307Z-0f9925f1/visualizations/`
- All metrics per epoch: MLflow run above and `history.json` in the run directory.

## 6. Limitations

- Single run, single seed; validation set is 297 B-scans from a handful of volumes, so metrics have wide, unquantified uncertainty.
- Labels are model-assisted manual gradings; three graders' boundaries differ (see inter-grader column).
- Overlap metrics only; boundary-distance metrics, calibration and uncertainty are not yet evaluated (later WPs).
- Spatial calibration unverified, so no micrometre measurements.
- Seeded, but not bit-reproducible on GPU: PyTorch's CUDA cross-entropy kernel (nll_loss2d) has no deterministic implementation (warned at run time).
- Research-only images; not usable for any commercial or clinical claim.

---

## Addendum (2026-11-21, reviewer note: added after generation, not by the generator)

> **Comparability caveat:** model scores average agreement with *each* usable grading, whereas the inter-grader column compares graders *with each other*. A model trained on all gradings tends towards their average, which agrees with each individual grader more than graders agree with one another. Model > inter-grader therefore does **not** imply better-than-human accuracy. It is context only.

The generator now includes this caveat in every report. No numbers above were changed.
