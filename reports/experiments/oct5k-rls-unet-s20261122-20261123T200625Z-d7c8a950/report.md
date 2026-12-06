# Experiment Report: oct5k-rls-unet-s20261122-20261123T200625Z-d7c8a950

> RESEARCH USE ONLY - NOT FOR CLINICAL USE. No regulatory clearance.
> **Research-only data** (image licence not granted). Results below are validation-set
> measurements of this single run. They are **not** clinical performance claims and **not**
> test-set results: the test split was not used.

## 1. Run identity

| Field | Value |
|---|---|
| MLflow run ID | `d7c8a950b2b54bc6a9b9380c7cf15b5a` (experiment `rls-attention-comparison`) |
| Config | `oct5k-rls-unet-s20261122`, hash `sha256:11161496d2eb47e785a0278090e4efff96313b4b7ccca2b57b5a5e3d5ebe3374` |
| Dataset / split | `oct5k@333023d671fd` / `1452ba0402a2` (ontology 0.2.0-draft) |
| Code | git `aa6fcf79ad22a42a91edb42e345e2100f9deb2ea` (dirty), engine 0.1.0.dev0 |
| Device | NVIDIA GeForce RTX 4060 Laptop GPU; torch 2.14.1+cu130, MONAI 1.6.1 |
| Model | rls_unet, channels [32, 64, 128, 256, 512], strides [2, 2, 2, 2], res units 2, norm batch, dropout 0.1, 7,762,630 parameters |
| Data | 297 validation B-scans; train patches [256, 256], batch 8, label strategy `random_grading` |
| Training | adamw lr 0.0003, cosine (warm-up 3), Dice x1.0 + CE x1.0, AMP True, deterministic True, seed 20261122 |

## 2. Outcome

- Epochs run: **149** / 150 (early stopping, patience 20)
- Best epoch (max validation foreground Dice): **129**
- Total training time: **4008.4 min**; mean epoch 1614.1 s
- GPU utilisation (nvidia-smi samples, epoch means): mean 91 %, range 85-93 %
- Peak GPU memory allocated by PyTorch: 1174 MiB

### Validation metrics at best epoch (foreground classes = [1, 2, 3, 4])

- Foreground Dice **0.9310**, IoU **0.8745**; all-class Dice 0.9530; validation loss 0.0817
- Human inter-grader reference on the same validation scans: foreground Dice **0.9211** (891 grading pairs). Model metrics average over all usable gradings per scan.

| Class | Label | Val Dice | Val IoU | Inter-grader Dice (same val scans) |
|---|---|---|---|---|
| 0 | vitreous | 0.9964 | 0.9928 | 0.9964 |
| 1 | ilm_opl | 0.9704 | 0.9430 | 0.9640 |
| 2 | opl_isos | 0.9631 | 0.9292 | 0.9554 |
| 3 | os | 0.9107 | 0.8376 | 0.8962 |
| 4 | rpe | 0.8798 | 0.7883 | 0.8690 |
| 5 | sub_rpe | 0.9977 | 0.9954 | 0.9980 |

> **Comparability caveat:** model scores average agreement with *each* usable grading, whereas the inter-grader column compares graders *with each other*. A model trained on all gradings tends towards their average, which agrees with each individual grader more than graders agree with one another. Model > inter-grader therefore does **not** imply better-than-human accuracy. It is context only.

## 3. Curves

![training_curves](training_curves.png)
![validation_curves](validation_curves.png)

## 4. Per-epoch history (subsampled)

| Epoch | Train loss | Val loss | Val Dice fg | Val IoU fg | LR | Epoch s | GPU util % |
|---|---|---|---|---|---|---|---|
| 1 | 1.8147 | 1.2994 | 0.8324 | 0.7343 | 7.50e-05 | 41.6 | 92 |
| 10 | 0.2395 | 0.1698 | 0.9118 | 0.8435 | 2.99e-04 | 234496.8 | 85 |
| 19 | 0.1689 | 0.1206 | 0.9191 | 0.8550 | 2.92e-04 | 39.2 | n/a |
| 28 | 0.1475 | 0.1105 | 0.9227 | 0.8607 | 2.81e-04 | 38.4 | n/a |
| 37 | 0.1385 | 0.1210 | 0.9217 | 0.8588 | 2.64e-04 | 40.4 | n/a |
| 46 | 0.1410 | 0.1486 | 0.9255 | 0.8656 | 2.44e-04 | 40.5 | n/a |
| 55 | 0.1205 | 0.1008 | 0.9264 | 0.8668 | 2.20e-04 | 40.5 | n/a |
| 64 | 0.1127 | 0.0940 | 0.9242 | 0.8636 | 1.93e-04 | 40.8 | n/a |
| 73 | 0.1219 | 0.1013 | 0.9271 | 0.8683 | 1.65e-04 | 40.5 | n/a |
| 82 | 0.1060 | 0.0879 | 0.9277 | 0.8692 | 1.36e-04 | 40.6 | n/a |
| 91 | 0.1006 | 0.0866 | 0.9294 | 0.8718 | 1.08e-04 | 40.5 | n/a |
| 100 | 0.1091 | 0.0885 | 0.9293 | 0.8717 | 8.14e-05 | 40.9 | n/a |
| 109 | 0.1021 | 0.0843 | 0.9297 | 0.8725 | 5.73e-05 | 40.8 | n/a |
| 118 | 0.0979 | 0.0837 | 0.9298 | 0.8727 | 3.67e-05 | 40.7 | n/a |
| 127 | 0.0965 | 0.0827 | 0.9304 | 0.8736 | 2.02e-05 | 41.1 | n/a |
| 136 | 0.1019 | 0.0828 | 0.9302 | 0.8733 | 8.62e-06 | 40.9 | n/a |
| 145 | 0.0995 | 0.0822 | 0.9308 | 0.8741 | 2.23e-06 | 40.8 | n/a |
| 149 | 0.0938 | 0.0829 | 0.9307 | 0.8740 | 1.14e-06 | 40.7 | n/a |

## 5. Artefacts

- Best checkpoint: `checkpoints/oct5k-rls-unet-s20261122-20261123T200625Z-d7c8a950/best.pt` (epoch 129, `sha256:959dd417f502f596d9ec92bd6062f3777aa37ffee5a0246f48e5d6025abae88c`)
- Last checkpoint: `checkpoints/oct5k-rls-unet-s20261122-20261123T200625Z-d7c8a950/last.pt` (epoch 149, `sha256:1d6a43396f712be8b50bb78f99175aa5f38cba115b633ff0d6485d864ad6fdc9`)
- Segmentation visualisations (6, contain research-only images, git-ignored): `checkpoints/oct5k-rls-unet-s20261122-20261123T200625Z-d7c8a950/visualizations/`
- All metrics per epoch: MLflow run above and `history.json` in the run directory.

## 6. Limitations

- Single run, single seed; validation set is 297 B-scans from a handful of volumes, so metrics have wide, unquantified uncertainty.
- Labels are model-assisted manual gradings; three graders' boundaries differ (see inter-grader column).
- Overlap metrics only; boundary-distance metrics, calibration and uncertainty are not yet evaluated (later WPs).
- Spatial calibration unverified, so no micrometre measurements.
- Seeded, but not bit-reproducible on GPU: PyTorch's CUDA cross-entropy kernel (nll_loss2d) has no deterministic implementation (warned at run time).
- Research-only images; not usable for any commercial or clinical claim.
