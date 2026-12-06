# Incremental-learning research report: oct5k-dme-incremental

> RESEARCH USE ONLY - NOT FOR CLINICAL USE. No regulatory clearance.
> **SMOKE RUN.** Two-epoch models on a few volumes, evaluated on the validation split.
> It checks that the pipeline works. **These numbers are not results.**
> **Simulation.** No expert corrections from the platform exist yet. Existing OCT5k manual
> gradings of a held-back diagnosis group stand in for corrections. They are complete manual
> gradings, not edits of model output. Research-only data, not for commercial use.
> Evaluated once on the locked validation split after all training finished.
> Dice and calibration describe agreement with graders and the model's own probabilities.
> They are not clinical certainty and support no clinical claim.

## 1. Question and protocol

How do three ways of learning from newly annotated samples compare: full retraining, incremental fine-tuning, and fine-tuning with experience replay? Measures: performance on new and old samples, forgetting, generalisation, annotation efficiency, and improvement across rounds.

| Item | Value |
|---|---|
| Protocol file | `configs/continual/oct5k-dme-incremental.yaml` (`sha256:2657fd3ce0a507a62e0f24f4f3cccf2cd90111b8d47be8ab0c5bcc340654a1bf`) |
| Protocol hash | `sha256:2b3dff158dec98c0eb28d739712e75bfa859f6be853632d133e86d3001cf1383` (ADR-0020 §6) |
| Dataset / split | `oct5k@333023d671fd` / `1452ba0402a2` |
| Old domain / new domain | Normal, AMD / DME |
| Rounds | 3 (volume-level arrival, round seed 20261121) |
| Base and full-retraining recipe | {'learning_rate': 0.0003, 'max_epochs': 100, 'iterations_per_epoch': None, 'warmup_epochs': 3, 'min_learning_rate': 1e-06, 'early_stopping_patience': 20} |
| Fine-tuning recipe | {'learning_rate': 0.0001, 'max_epochs': 30, 'iterations_per_epoch': 40, 'warmup_epochs': 0, 'min_learning_rate': 1e-06, 'early_stopping_patience': 8} |
| Replay | buffer 128 B-scans, 50% of each batch |
| Model selection | mean foreground Dice over old and new validation images (base: old only) |
| Seeds | planned [20261121]; completed [20261121] |
| Started / evaluated | 2026-11-21T09:29:47.691364+00:00 / smoke: validation split |
| Protocol deviations | none recorded |

### Data

| Set | Volumes | B-scans |
|---|---|---|
| Old-domain training | 3 | 12 |
| New-domain round 1 | 1 | 4 |
| New-domain round 2 | 1 | 4 |
| New-domain round 3 | 1 | 4 |
| Old / new validation | 3 / 3 | 12 / 12 |
| Evaluation (validation), AMD | 3 | 12 |
| Evaluation (validation), DME | 3 | 12 |

## 2. Results by round

Mean ± SD over 1 seed(s). Foreground Dice = mean over retinal layers [1, 2, 3, 4].
Forgetting = base model's old-sample Dice minus this model's (positive = forgot).
Backward transfer = change in old-sample Dice since the same method's previous round.

| Method | Round | New B-scans | New-sample Dice | Old-sample Dice | All test Dice | Forgetting | Backward transfer | ECE | Cumulative minutes |
|---|---|---|---|---|---|---|---|---|---|
| Base model | 0 | 0 | 0.0078 | 0.0078 | 0.0078 | 0.0000 | n/a | 0.1751 | 0.4 |
| Full retraining | 1 | 4 | 0.0078 | 0.0078 | 0.0078 | 0.0000 | -0.0000 | 0.1751 | 0.9 |
| Full retraining | 2 | 8 | 0.0078 | 0.0078 | 0.0078 | 0.0000 | 0.0000 | 0.1752 | 1.5 |
| Full retraining | 3 | 12 | 0.0078 | 0.0078 | 0.0078 | 0.0000 | -0.0000 | 0.1752 | 2.0 |
| Incremental fine-tuning | 1 | 4 | 0.0570 | 0.0549 | 0.0559 | -0.0471 | 0.0471 | 0.1572 | 0.9 |
| Incremental fine-tuning | 2 | 8 | 0.0500 | 0.0513 | 0.0506 | -0.0434 | -0.0036 | 0.1441 | 1.4 |
| Incremental fine-tuning | 3 | 12 | 0.0862 | 0.1071 | 0.0966 | -0.0993 | 0.0558 | 0.1302 | 2.0 |
| Fine-tuning with experience replay | 1 | 4 | 0.0571 | 0.0555 | 0.0563 | -0.0476 | 0.0476 | 0.1541 | 0.9 |
| Fine-tuning with experience replay | 2 | 8 | 0.0481 | 0.0513 | 0.0497 | -0.0435 | -0.0042 | 0.1381 | 1.4 |
| Fine-tuning with experience replay | 3 | 12 | 0.1458 | 0.1649 | 0.1554 | -0.1570 | 0.1136 | 0.0466 | 2.0 |

![Rounds](rounds.png)

## 3. Method comparisons at the last round

Paired per-image differences, averaged over seeds per image, then over volumes; 95 % percentile bootstrap over volumes. Descriptive only: no hypothesis test was pre-specified, and several comparisons are shown.

- Fine-tuning with experience replay - Incremental fine-tuning, new samples: +0.0597 (95% CI +0.0454 to +0.0743, 3 volumes); the interval excludes 0: favours **Fine-tuning with experience replay**.
- Fine-tuning with experience replay - Incremental fine-tuning, old samples: +0.0578 (95% CI +0.0484 to +0.0634, 3 volumes); the interval excludes 0: favours **Fine-tuning with experience replay**.
- Fine-tuning with experience replay - Incremental fine-tuning, all samples: +0.0587 (95% CI +0.0512 to +0.0664, 6 volumes); the interval excludes 0: favours **Fine-tuning with experience replay**.
- Fine-tuning with experience replay - Full retraining, new samples: +0.1380 (95% CI +0.1081 to +0.1551, 3 volumes); the interval excludes 0: favours **Fine-tuning with experience replay**.
- Fine-tuning with experience replay - Full retraining, old samples: +0.1570 (95% CI +0.1419 to +0.1694, 3 volumes); the interval excludes 0: favours **Fine-tuning with experience replay**.
- Fine-tuning with experience replay - Full retraining, all samples: +0.1475 (95% CI +0.1302 to +0.1607, 6 volumes); the interval excludes 0: favours **Fine-tuning with experience replay**.
- Incremental fine-tuning - Full retraining, new samples: +0.0784 (95% CI +0.0628 to +0.0916, 3 volumes); the interval excludes 0: favours **Incremental fine-tuning**.
- Incremental fine-tuning - Full retraining, old samples: +0.0993 (95% CI +0.0935 to +0.1080, 3 volumes); the interval excludes 0: favours **Incremental fine-tuning**.
- Incremental fine-tuning - Full retraining, all samples: +0.0888 (95% CI +0.0766 to +0.0991, 6 volumes); the interval excludes 0: favours **Incremental fine-tuning**.
- Full retraining - Base model, new samples: -0.0000 (95% CI -0.0000 to +0.0000, 3 volumes); the interval includes 0: no reliable difference at this sample size.
- Full retraining - Base model, old samples: -0.0000 (95% CI -0.0000 to +0.0000, 3 volumes); the interval includes 0: no reliable difference at this sample size.
- Full retraining - Base model, all samples: -0.0000 (95% CI -0.0000 to -0.0000, 6 volumes); the interval excludes 0: favours **Base model**.
- Incremental fine-tuning - Base model, new samples: +0.0784 (95% CI +0.0628 to +0.0916, 3 volumes); the interval excludes 0: favours **Incremental fine-tuning**.
- Incremental fine-tuning - Base model, old samples: +0.0993 (95% CI +0.0935 to +0.1080, 3 volumes); the interval excludes 0: favours **Incremental fine-tuning**.
- Incremental fine-tuning - Base model, all samples: +0.0888 (95% CI +0.0766 to +0.0991, 6 volumes); the interval excludes 0: favours **Incremental fine-tuning**.
- Fine-tuning with experience replay - Base model, new samples: +0.1380 (95% CI +0.1081 to +0.1551, 3 volumes); the interval excludes 0: favours **Fine-tuning with experience replay**.
- Fine-tuning with experience replay - Base model, old samples: +0.1570 (95% CI +0.1419 to +0.1694, 3 volumes); the interval excludes 0: favours **Fine-tuning with experience replay**.
- Fine-tuning with experience replay - Base model, all samples: +0.1475 (95% CI +0.1302 to +0.1607, 6 volumes); the interval excludes 0: favours **Fine-tuning with experience replay**.

### Per layer (last round, mean over seeds)

| Method | New L1 | New L2 | New L3 | New L4 | Old L1 | Old L2 | Old L3 | Old L4 |
|---|---|---|---|---|---|---|---|---|
| Base model | 0.0000 | 0.0000 | 0.0000 | 0.0312 | 0.0000 | 0.0000 | 0.0000 | 0.0314 |
| Full retraining | 0.0000 | 0.0000 | 0.0000 | 0.0312 | 0.0000 | 0.0000 | 0.0000 | 0.0314 |
| Incremental fine-tuning | 0.1601 | 0.1845 | 0.0000 | 0.0001 | 0.2361 | 0.1922 | 0.0000 | 0.0001 |
| Fine-tuning with experience replay | 0.3674 | 0.2158 | 0.0000 | 0.0001 | 0.4204 | 0.2389 | 0.0000 | 0.0001 |

## 4. Generalisation

All validation subjects are unseen in training. Spread across diagnosis groups and the validation-to-test gap indicate how well performance carries over. With one device and one site, **out-of-distribution generalisation cannot be measured here.**

| Method (last round) | Normal | AMD | DME | Validation Dice | Test Dice | Gap (val - test) |
|---|---|---|---|---|---|---|
| Base model | n/a | 0.0078 | 0.0078 | 0.0078 | 0.0078 | 0.0000 |
| Full retraining | n/a | 0.0078 | 0.0078 | 0.0078 | 0.0078 | 0.0000 |
| Incremental fine-tuning | n/a | 0.1071 | 0.0862 | 0.0966 | 0.0966 | 0.0000 |
| Fine-tuning with experience replay | n/a | 0.1649 | 0.1458 | 0.1554 | 0.1554 | 0.0000 |

## 5. Annotation efficiency

New-sample Dice gained over the base model per 100 newly annotated B-scans. Annotation effort is approximated by the B-scan count; real correction effort (editing model output) is likely lower per B-scan and is not measured by this simulation.

| Method | Round 1 | Round 2 | Round 3 |
|---|---|---|---|
| Full retraining | -0.0000 | -0.0000 | -0.0000 |
| Incremental fine-tuning | 1.2293 | 0.5273 | 0.6531 |
| Fine-tuning with experience replay | 1.2333 | 0.5042 | 1.1503 |

![Efficiency](efficiency.png)

## 6. Would the gates have accepted these models?

Illustration with gate policy **gp-0.1 (provisional)**: each last-round model is the challenger and the seed's base model the champion. Gate set = old-domain images, holdout = new-domain images, both from the single evaluation above (no further access to the test split). Calibration and functional checks are not part of this illustration. Engineering placeholders pending agreement by the Clinical and ML leads (ADR-0007). Not validated clinical limits.

| Seed | Method | All illustrated gates passed | Failed gates |
|---|---|---|---|
| 20261121 | Full retraining | no | New samples (correction holdout) non-inferior or better |
| 20261121 | Incremental fine-tuning | no | Layer 4 non-inferior (gate set); New samples (correction holdout) non-inferior or better |
| 20261121 | Fine-tuning with experience replay | no | Layer 4 non-inferior (gate set); New samples (correction holdout) non-inferior or better |

## 7. Context: agreement between human graders

Foreground Dice between pairs of OCT5k gradings of the same evaluation images. This is context for the scale of differences, not a target.

- old samples: 0.9174 (36 grading pairs)
- new samples: 0.9174 (36 grading pairs)

## 8. Limitations

- Simulation with complete manual gradings, not expert corrections of model output.
- One dataset, one device type, one site; diagnosis groups as the only shift.
- 1 seed(s); differences smaller than the seed spread are not interpretable.
- Few volumes per group in the evaluation split, so confidence intervals are wide.
- Wall-clock training times depend on other GPU load at the time (see the run logs).
- Recipes (learning rate, epochs, replay ratio and buffer size) were fixed in advance, not tuned; another setting could change the ranking.
- Gate margins are provisional placeholders, not clinically agreed limits.

## 9. Provenance

- Git commit `aa6fcf79ad22a42a91edb42e345e2100f9deb2ea` (dirty: True)
- Evaluation file `checkpoints/continual/oct5k-dme-incremental-smoke/evaluation-val.json`
- Device: n/a; torch 2.14.1+cu130

| Seed | Method | Round | Epochs | Weights SHA-256 |
|---|---|---|---|---|
| 20261121 | base | 0 | 2 | `sha256:676f88f8a7cedfbbf7a7e806da76acb32f439925e4f151a06a35b887176a0219` |
| 20261121 | full | 1 | 2 | `sha256:a95810cd262120fc14b53d8a13afc5719ac8e92c167e17890ea2a049819c4fe2` |
| 20261121 | full | 2 | 2 | `sha256:c8c0df7b44727eee8627732a2770fafe047df61c09af136457760957de6e13cc` |
| 20261121 | full | 3 | 2 | `sha256:928e917e6fedcaf5d6ea176d151190a430f63f7c18b9af9ae25b8d6301c3232c` |
| 20261121 | finetune | 1 | 2 | `sha256:a7e823f86f85c4d63eaf7c356ac36d6ff7eee4e3d682f37d9b52e4a2f55870cf` |
| 20261121 | finetune | 2 | 2 | `sha256:b85cd15321f6979d2e60c9cbe068e305e27d7c418a550cc0c5072033bc23ae2a` |
| 20261121 | finetune | 3 | 2 | `sha256:b9f37cb6c1bb89d9bbdf21ca39074605861897d90be7d315b450a49f4926dedf` |
| 20261121 | replay | 1 | 2 | `sha256:5ad6834106dccacf0aa085d7d2dc72655b909c175a72a037c84f00a9c34677aa` |
| 20261121 | replay | 2 | 2 | `sha256:fa7004626552c1191cc28c48d7ffb2d7b834f1d8bb8292a6110a668f9b1df38d` |
| 20261121 | replay | 3 | 2 | `sha256:e725ad16fb4c0bcc3f4f1f5a55e18a977a5fe09ea359a88e65b6c0db810fbdaf` |
