# Experiment Report: oct5k-rls-unet-s20261123-20261126T145615Z-849e1c8a

> RESEARCH USE ONLY - NOT FOR CLINICAL USE. No regulatory clearance.
> **Research-only data** (image licence not granted). Results below are validation-set
> measurements of this single run. They are **not** clinical performance claims and **not**
> test-set results: the test split was not used.

## 1. Run identity

| Field | Value |
|---|---|
| MLflow run ID | `849e1c8a17c340c78d6ce130685a87fa` (experiment `rls-attention-comparison`) |
| Config | `oct5k-rls-unet-s20261123`, hash `sha256:3e6bb6c17d2aabca604a717e1de28a233befc3b0730d549d1a1be486c90d8554` |
| Dataset / split | `oct5k@333023d671fd` / `1452ba0402a2` (ontology 0.2.0-draft) |
| Code | git `aa6fcf79ad22a42a91edb42e345e2100f9deb2ea` (dirty), engine 0.1.0.dev0 |
| Device | NVIDIA GeForce RTX 4060 Laptop GPU; torch 2.14.1+cu130, MONAI 1.6.1 |
| Model | rls_unet, channels [32, 64, 128, 256, 512], strides [2, 2, 2, 2], res units 2, norm batch, dropout 0.1, 7,762,630 parameters |
| Data | 297 validation B-scans; train patches [256, 256], batch 8, label strategy `random_grading` |
| Training | adamw lr 0.0003, cosine (warm-up 3), Dice x1.0 + CE x1.0, AMP True, deterministic True, seed 20261123 |

## 2. Outcome

- Epochs run: **79** / 150 (early stopping, patience 20)
- Best epoch (max validation foreground Dice): **59**
- Total training time: **59.0 min**; mean epoch 44.8 s
- GPU utilisation (nvidia-smi samples, epoch means): mean 95 %, range 91-98 %
- Peak GPU memory allocated by PyTorch: 1174 MiB

### Validation metrics at best epoch (foreground classes = [1, 2, 3, 4])

- Foreground Dice **0.9270**, IoU **0.8680**; all-class Dice 0.9494; validation loss 0.0975
- Human inter-grader reference on the same validation scans: foreground Dice **0.9211** (891 grading pairs). Model metrics average over all usable gradings per scan.

| Class | Label | Val Dice | Val IoU | Inter-grader Dice (same val scans) |
|---|---|---|---|---|
| 0 | vitreous | 0.9928 | 0.9859 | 0.9964 |
| 1 | ilm_opl | 0.9679 | 0.9386 | 0.9640 |
| 2 | opl_isos | 0.9609 | 0.9253 | 0.9554 |
| 3 | os | 0.9074 | 0.8321 | 0.8962 |
| 4 | rpe | 0.8720 | 0.7762 | 0.8690 |
| 5 | sub_rpe | 0.9952 | 0.9906 | 0.9980 |

> **Comparability caveat:** model scores average agreement with *each* usable grading, whereas the inter-grader column compares graders *with each other*. A model trained on all gradings tends towards their average, which agrees with each individual grader more than graders agree with one another. Model > inter-grader therefore does **not** imply better-than-human accuracy. It is context only.

## 3. Curves

![training_curves](training_curves.png)
![validation_curves](validation_curves.png)

## 4. Per-epoch history (subsampled)

| Epoch | Train loss | Val loss | Val Dice fg | Val IoU fg | LR | Epoch s | GPU util % |
|---|---|---|---|---|---|---|---|
| 1 | 2.1163 | 1.6740 | 0.8233 | 0.7124 | 7.50e-05 | 44.9 | 94 |
| 6 | 0.3597 | 0.2631 | 0.9184 | 0.8535 | 3.00e-04 | 44.9 | 93 |
| 11 | 0.2102 | 0.2016 | 0.9046 | 0.8325 | 2.98e-04 | 44.9 | 95 |
| 16 | 0.1613 | 0.1708 | 0.9027 | 0.8295 | 2.95e-04 | 44.9 | 96 |
| 21 | 0.1647 | 0.1189 | 0.9216 | 0.8592 | 2.90e-04 | 44.8 | 97 |
| 26 | 0.1406 | 0.1213 | 0.9195 | 0.8559 | 2.84e-04 | 44.8 | 95 |
| 31 | 0.1379 | 0.1043 | 0.9205 | 0.8574 | 2.76e-04 | 44.8 | 96 |
| 36 | 0.1538 | 0.1068 | 0.9201 | 0.8569 | 2.66e-04 | 44.8 | 97 |
| 41 | 0.1271 | 0.1131 | 0.9192 | 0.8558 | 2.56e-04 | 44.7 | 97 |
| 46 | 0.1439 | 0.1118 | 0.9162 | 0.8512 | 2.44e-04 | 44.7 | 93 |
| 51 | 0.1202 | 0.0978 | 0.9246 | 0.8642 | 2.31e-04 | 44.8 | 97 |
| 56 | 0.1205 | 0.0979 | 0.9217 | 0.8590 | 2.17e-04 | 44.8 | 97 |
| 61 | 0.1075 | 0.1332 | 0.9156 | 0.8504 | 2.02e-04 | 44.8 | 98 |
| 66 | 0.1147 | 0.0945 | 0.9252 | 0.8650 | 1.87e-04 | 44.9 | 97 |
| 71 | 0.1265 | 0.1093 | 0.9246 | 0.8641 | 1.71e-04 | 44.8 | 97 |
| 76 | 0.1150 | 0.0902 | 0.9264 | 0.8672 | 1.55e-04 | 44.5 | 93 |
| 79 | 0.1133 | 0.0897 | 0.9269 | 0.8680 | 1.46e-04 | 44.7 | 96 |

## 5. Artefacts

- Best checkpoint: `checkpoints/oct5k-rls-unet-s20261123-20261126T145615Z-849e1c8a/best.pt` (epoch 59, `sha256:1d5c325708cc9ab887f3a174ca8ad2e66bc90017b8da287ea3d48de635fe894a`)
- Last checkpoint: `checkpoints/oct5k-rls-unet-s20261123-20261126T145615Z-849e1c8a/last.pt` (epoch 79, `sha256:c1e45c3f1940654d2adb1d630e8498158b8ac2874d0221cdfbae48da145711d9`)
- Segmentation visualisations (6, contain research-only images, git-ignored): `checkpoints/oct5k-rls-unet-s20261123-20261126T145615Z-849e1c8a/visualizations/`
- All metrics per epoch: MLflow run above and `history.json` in the run directory.

## 6. Limitations

- Single run, single seed; validation set is 297 B-scans from a handful of volumes, so metrics have wide, unquantified uncertainty.
- Labels are model-assisted manual gradings; three graders' boundaries differ (see inter-grader column).
- Overlap metrics only; boundary-distance metrics, calibration and uncertainty are not yet evaluated (later WPs).
- Spatial calibration unverified, so no micrometre measurements.
- Seeded, but not bit-reproducible on GPU: PyTorch's CUDA cross-entropy kernel (nll_loss2d) has no deterministic implementation (warned at run time).
- Research-only images; not usable for any commercial or clinical claim.
