# Incremental-learning research report: oct5k-dme-incremental

> RESEARCH USE ONLY - NOT FOR CLINICAL USE. No regulatory clearance.
> **Simulation.** No expert corrections from the platform exist yet. Existing OCT5k manual
> gradings of a held-back diagnosis group stand in for corrections. They are complete manual
> gradings, not edits of model output. Research-only data, not for commercial use.
> Evaluated once on the locked test split after all training finished.
> Dice and calibration describe agreement with graders and the model's own probabilities.
> They are not clinical certainty and support no clinical claim.

## 1. Question and protocol

How do three ways of learning from newly annotated samples compare: full retraining, incremental fine-tuning, and fine-tuning with experience replay? Measures: performance on new and old samples, forgetting, generalisation, annotation efficiency, and improvement across rounds.

| Item | Value |
|---|---|
| Protocol file | `configs/continual/oct5k-dme-incremental.yaml` (`sha256:2657fd3ce0a507a62e0f24f4f3cccf2cd90111b8d47be8ab0c5bcc340654a1bf`) |
| Protocol hash | `sha256:d580a3fb5db0c35305b87fbf51a0ae4e15db41693c54bd5ebf887acbc80f024d` (ADR-0020 §6) |
| Dataset / split | `oct5k@333023d671fd` / `1452ba0402a2` |
| Old domain / new domain | Normal, AMD / DME |
| Rounds | 3 (volume-level arrival, round seed 20261121) |
| Base and full-retraining recipe | {'learning_rate': 0.0003, 'max_epochs': 100, 'iterations_per_epoch': None, 'warmup_epochs': 3, 'min_learning_rate': 1e-06, 'early_stopping_patience': 20} |
| Fine-tuning recipe | {'learning_rate': 0.0001, 'max_epochs': 30, 'iterations_per_epoch': 40, 'warmup_epochs': 0, 'min_learning_rate': 1e-06, 'early_stopping_patience': 8} |
| Replay | buffer 128 B-scans, 50% of each batch |
| Model selection | mean foreground Dice over old and new validation images (base: old only) |
| Seeds | planned [20261121, 20261122, 20261123]; completed [20261121, 20261122, 20261123] |
| Started / evaluated | 2026-11-21T09:44:12.486197+00:00 / 2026-11-23T16:01:00.908389+00:00 |
| Protocol deviations | 2026-11-21T11:36:28+00:00: implementation fix before any full-retraining run completed. The mixture sampler used fixed per-batch counts, which under-/over-sampled small sources in the full-retraining arm (found by code review). Fixed (per-row sampling within groups; exact replay share kept). Aborted, discarded run folder(s): ['full-r1-20261121T103656Z']. Base model unaffected (single source) and reused. Test split not accessed.; 2026-11-21T12:20:28+00:00: infrastructure crash, no protocol change. Seed 20261121 full-retraining round 1 failed at epoch 27 (2026-11-21T11:53:05Z) with 'cuDNN error: CUDNN_STATUS_EXECUTION_FAILED_CUDART' in the backward pass, while the operator's test suite was also using the GPU (an empty CUDA_VISIBLE_DEVICES did not hide the GPU on this Windows machine). The hung process was stopped. Discarded, incomplete run folder: ['full-r1-20261121T113750Z']. Base model unaffected and reused (weights hash verified on resume). Test split not accessed. Epoch times of runs made between 11:36Z and 11:53Z are confounded by GPU sharing. Resumed with the identical pre-registered protocol. |

### Data

| Set | Volumes | B-scans |
|---|---|---|
| Old-domain training | 29 | 819 |
| New-domain round 1 | 5 | 95 |
| New-domain round 2 | 4 | 76 |
| New-domain round 3 | 4 | 118 |
| Old / new validation | 6 / 3 | 240 / 57 |
| Evaluation (test), AMD | 3 | 99 |
| Evaluation (test), DME | 3 | 57 |
| Evaluation (test), Normal | 3 | 111 |

## 2. Results by round

Mean ± SD over 3 seed(s). Foreground Dice = mean over retinal layers [1, 2, 3, 4].
Forgetting = base model's old-sample Dice minus this model's (positive = forgot).
Backward transfer = change in old-sample Dice since the same method's previous round.

| Method | Round | New B-scans | New-sample Dice | Old-sample Dice | All test Dice | Forgetting | Backward transfer | ECE | Cumulative minutes |
|---|---|---|---|---|---|---|---|---|---|
| Base model | 0 | 0 | 0.8902 ± 0.0004 | 0.9229 ± 0.0026 | 0.9159 ± 0.0021 | 0.0000 ± 0.0000 | n/a | 0.0074 ± 0.0013 | 204.3 ± 263.9 |
| Full retraining | 1 | 95 | 0.9161 ± 0.0008 | 0.9238 ± 0.0003 | 0.9221 ± 0.0003 | -0.0009 ± 0.0023 | 0.0009 ± 0.0023 | 0.0055 ± 0.0003 | 263.5 ± 269.4 |
| Full retraining | 2 | 171 | 0.9172 ± 0.0007 | 0.9231 ± 0.0008 | 0.9218 ± 0.0007 | -0.0002 ± 0.0022 | -0.0007 ± 0.0006 | 0.0052 ± 0.0003 | 811.0 ± 741.5 |
| Full retraining | 3 | 289 | 0.9167 ± 0.0004 | 0.9239 ± 0.0005 | 0.9224 ± 0.0003 | -0.0011 ± 0.0028 | 0.0008 ± 0.0013 | 0.0055 ± 0.0006 | 908.4 ± 790.0 |
| Incremental fine-tuning | 1 | 95 | 0.9013 ± 0.0119 | 0.8961 ± 0.0064 | 0.8972 ± 0.0075 | 0.0267 ± 0.0039 | -0.0267 ± 0.0039 | 0.0100 ± 0.0058 | 207.5 ± 263.9 |
| Incremental fine-tuning | 2 | 171 | 0.9051 ± 0.0062 | 0.9009 ± 0.0052 | 0.9018 ± 0.0048 | 0.0219 ± 0.0040 | 0.0048 ± 0.0037 | 0.0131 ± 0.0024 | 213.4 ± 261.6 |
| Incremental fine-tuning | 3 | 289 | 0.9038 ± 0.0063 | 0.8997 ± 0.0057 | 0.9006 ± 0.0055 | 0.0231 ± 0.0042 | -0.0012 ± 0.0009 | 0.0196 ± 0.0026 | 312.5 ± 229.6 |
| Fine-tuning with experience replay | 1 | 95 | 0.9122 ± 0.0048 | 0.9174 ± 0.0024 | 0.9163 ± 0.0027 | 0.0055 ± 0.0017 | -0.0055 ± 0.0017 | 0.0055 ± 0.0031 | 211.7 ± 262.0 |
| Fine-tuning with experience replay | 2 | 171 | 0.9122 ± 0.0030 | 0.9186 ± 0.0020 | 0.9172 ± 0.0021 | 0.0042 ± 0.0008 | 0.0012 ± 0.0011 | 0.0069 ± 0.0017 | 218.6 ± 263.0 |
| Fine-tuning with experience replay | 3 | 289 | 0.9126 ± 0.0024 | 0.9191 ± 0.0020 | 0.9177 ± 0.0021 | 0.0038 ± 0.0007 | 0.0004 ± 0.0000 | 0.0080 ± 0.0027 | 224.4 ± 264.6 |

![Rounds](rounds.png)

## 3. Method comparisons at the last round

Paired per-image differences, averaged over seeds per image, then over volumes; 95 % percentile bootstrap over volumes. Descriptive only: no hypothesis test was pre-specified, and several comparisons are shown.

- Fine-tuning with experience replay - Incremental fine-tuning, new samples: +0.0089 (95% CI +0.0042 to +0.0173, 3 volumes); the interval excludes 0: favours **Fine-tuning with experience replay**.
- Fine-tuning with experience replay - Incremental fine-tuning, old samples: +0.0286 (95% CI +0.0091 to +0.0596, 6 volumes); the interval excludes 0: favours **Fine-tuning with experience replay**.
- Fine-tuning with experience replay - Incremental fine-tuning, all samples: +0.0220 (95% CI +0.0082 to +0.0436, 9 volumes); the interval excludes 0: favours **Fine-tuning with experience replay**.
- Fine-tuning with experience replay - Full retraining, new samples: -0.0040 (95% CI -0.0079 to -0.0011, 3 volumes); the interval excludes 0: favours **Full retraining**.
- Fine-tuning with experience replay - Full retraining, old samples: -0.0063 (95% CI -0.0125 to -0.0028, 6 volumes); the interval excludes 0: favours **Full retraining**.
- Fine-tuning with experience replay - Full retraining, all samples: -0.0055 (95% CI -0.0098 to -0.0027, 9 volumes); the interval excludes 0: favours **Full retraining**.
- Incremental fine-tuning - Full retraining, new samples: -0.0129 (95% CI -0.0253 to -0.0062, 3 volumes); the interval excludes 0: favours **Full retraining**.
- Incremental fine-tuning - Full retraining, old samples: -0.0349 (95% CI -0.0722 to -0.0120, 6 volumes); the interval excludes 0: favours **Full retraining**.
- Incremental fine-tuning - Full retraining, all samples: -0.0275 (95% CI -0.0533 to -0.0112, 9 volumes); the interval excludes 0: favours **Full retraining**.
- Full retraining - Base model, new samples: +0.0265 (95% CI +0.0142 to +0.0449, 3 volumes); the interval excludes 0: favours **Full retraining**.
- Full retraining - Base model, old samples: +0.0006 (95% CI -0.0022 to +0.0029, 6 volumes); the interval includes 0: no reliable difference at this sample size.
- Full retraining - Base model, all samples: +0.0092 (95% CI +0.0012 to +0.0200, 9 volumes); the interval excludes 0: favours **Full retraining**.
- Incremental fine-tuning - Base model, new samples: +0.0136 (95% CI -0.0049 to +0.0387, 3 volumes); the interval includes 0: no reliable difference at this sample size.
- Incremental fine-tuning - Base model, old samples: -0.0342 (95% CI -0.0737 to -0.0108, 6 volumes); the interval excludes 0: favours **Base model**.
- Incremental fine-tuning - Base model, all samples: -0.0183 (95% CI -0.0500 to +0.0055, 9 volumes); the interval includes 0: no reliable difference at this sample size.
- Fine-tuning with experience replay - Base model, new samples: +0.0225 (95% CI +0.0111 to +0.0438, 3 volumes); the interval excludes 0: favours **Fine-tuning with experience replay**.
- Fine-tuning with experience replay - Base model, old samples: -0.0057 (95% CI -0.0144 to -0.0007, 6 volumes); the interval excludes 0: favours **Base model**.
- Fine-tuning with experience replay - Base model, all samples: +0.0037 (95% CI -0.0070 to +0.0163, 9 volumes); the interval includes 0: no reliable difference at this sample size.

### Per layer (last round, mean over seeds)

| Method | New L1 | New L2 | New L3 | New L4 | Old L1 | Old L2 | Old L3 | Old L4 |
|---|---|---|---|---|---|---|---|---|
| Base model | 0.9299 ± 0.0014 | 0.8815 ± 0.0057 | 0.8639 ± 0.0025 | 0.8854 ± 0.0054 | 0.9593 ± 0.0048 | 0.9519 ± 0.0016 | 0.9020 ± 0.0006 | 0.8782 ± 0.0034 |
| Full retraining | 0.9617 ± 0.0005 | 0.9437 ± 0.0005 | 0.8659 ± 0.0007 | 0.8954 ± 0.0002 | 0.9614 ± 0.0010 | 0.9515 ± 0.0006 | 0.9030 ± 0.0007 | 0.8798 ± 0.0005 |
| Incremental fine-tuning | 0.9528 ± 0.0044 | 0.9254 ± 0.0085 | 0.8445 ± 0.0086 | 0.8925 ± 0.0039 | 0.9360 ± 0.0118 | 0.8955 ± 0.0103 | 0.8937 ± 0.0014 | 0.8737 ± 0.0031 |
| Fine-tuning with experience replay | 0.9586 ± 0.0008 | 0.9391 ± 0.0019 | 0.8606 ± 0.0043 | 0.8922 ± 0.0028 | 0.9550 ± 0.0011 | 0.9421 ± 0.0031 | 0.9005 ± 0.0019 | 0.8786 ± 0.0027 |

## 4. Generalisation

All test subjects are unseen in training. Spread across diagnosis groups and the validation-to-test gap indicate how well performance carries over. With one device and one site, **out-of-distribution generalisation cannot be measured here.**

| Method (last round) | Normal | AMD | DME | Validation Dice | Test Dice | Gap (val - test) |
|---|---|---|---|---|---|---|
| Base model | 0.9120 ± 0.0032 | 0.9350 ± 0.0020 | 0.8902 ± 0.0004 | 0.9263 ± 0.0026 | 0.9159 ± 0.0021 | 0.0104 ± 0.0007 |
| Full retraining | 0.9146 ± 0.0007 | 0.9344 ± 0.0007 | 0.9167 ± 0.0004 | 0.9292 ± 0.0008 | 0.9224 ± 0.0003 | 0.0069 ± 0.0004 |
| Incremental fine-tuning | 0.8989 ± 0.0028 | 0.9007 ± 0.0108 | 0.9038 ± 0.0063 | 0.9126 ± 0.0066 | 0.9006 ± 0.0055 | 0.0121 ± 0.0017 |
| Fine-tuning with experience replay | 0.9112 ± 0.0024 | 0.9278 ± 0.0016 | 0.9126 ± 0.0024 | 0.9251 ± 0.0026 | 0.9177 ± 0.0021 | 0.0075 ± 0.0006 |

## 5. Annotation efficiency

New-sample Dice gained over the base model per 100 newly annotated B-scans. Annotation effort is approximated by the B-scan count; real correction effort (editing model output) is likely lower per B-scan and is not measured by this simulation.

| Method | Round 1 | Round 2 | Round 3 |
|---|---|---|---|
| Full retraining | 0.0273 ± 0.0012 | 0.0158 ± 0.0003 | 0.0092 ± 0.0002 |
| Incremental fine-tuning | 0.0117 ± 0.0123 | 0.0087 ± 0.0034 | 0.0047 ± 0.0021 |
| Fine-tuning with experience replay | 0.0232 ± 0.0048 | 0.0129 ± 0.0015 | 0.0078 ± 0.0007 |

![Efficiency](efficiency.png)

## 6. Would the gates have accepted these models?

Illustration with gate policy **gp-0.1 (provisional)**: each last-round model is the challenger and the seed's base model the champion. Gate set = old-domain images, holdout = new-domain images, both from the single evaluation above (no further access to the test split). Calibration and functional checks are not part of this illustration. Engineering placeholders pending agreement by the Clinical and ML leads (ADR-0007). Not validated clinical limits.

| Seed | Method | All illustrated gates passed | Failed gates |
|---|---|---|---|
| 20261121 | Full retraining | yes | — |
| 20261121 | Incremental fine-tuning | no | No forgetting on the original data (gate set); Layer 1 non-inferior (gate set); Layer 2 non-inferior (gate set); Subgroup AMD non-inferior (gate set); Subgroup Normal non-inferior (gate set); Overall non-inferiority (gate set and holdout); No single image regresses beyond the limit |
| 20261121 | Fine-tuning with experience replay | no | No forgetting on the original data (gate set); Layer 2 non-inferior (gate set); Subgroup AMD non-inferior (gate set) |
| 20261122 | Full retraining | no | Layer 1 non-inferior (gate set) |
| 20261122 | Incremental fine-tuning | no | No forgetting on the original data (gate set); Layer 1 non-inferior (gate set); Layer 2 non-inferior (gate set); Subgroup AMD non-inferior (gate set); Subgroup Normal non-inferior (gate set); Overall non-inferiority (gate set and holdout); No single image regresses beyond the limit |
| 20261122 | Fine-tuning with experience replay | no | No forgetting on the original data (gate set); Layer 1 non-inferior (gate set); Layer 2 non-inferior (gate set); Subgroup AMD non-inferior (gate set); No single image regresses beyond the limit |
| 20261123 | Full retraining | yes | — |
| 20261123 | Incremental fine-tuning | no | No forgetting on the original data (gate set); Layer 1 non-inferior (gate set); Layer 2 non-inferior (gate set); Subgroup AMD non-inferior (gate set); Subgroup Normal non-inferior (gate set); Overall non-inferiority (gate set and holdout); No single image regresses beyond the limit |
| 20261123 | Fine-tuning with experience replay | no | No forgetting on the original data (gate set); Layer 2 non-inferior (gate set); Subgroup AMD non-inferior (gate set); No single image regresses beyond the limit |

## 7. Context: agreement between human graders

Foreground Dice between pairs of OCT5k gradings of the same evaluation images. This is context for the scale of differences, not a target.

- old samples: 0.9236 (626 grading pairs)
- new samples: 0.9055 (171 grading pairs)

## 8. Limitations

- Simulation with complete manual gradings, not expert corrections of model output.
- One dataset, one device type, one site; diagnosis groups as the only shift.
- 3 seed(s); differences smaller than the seed spread are not interpretable.
- Few volumes per group in the evaluation split, so confidence intervals are wide.
- Wall-clock training times depend on other GPU load at the time (see the run logs).
- Recipes (learning rate, epochs, replay ratio and buffer size) were fixed in advance, not tuned; another setting could change the ranking.
- Gate margins are provisional placeholders, not clinically agreed limits.

## 9. Provenance

- Git commit `aa6fcf79ad22a42a91edb42e345e2100f9deb2ea` (dirty: True)
- Evaluation file `checkpoints/continual/oct5k-dme-incremental/evaluation-test.json`
- Device: n/a; torch 2.14.1+cu130

| Seed | Method | Round | Epochs | Weights SHA-256 |
|---|---|---|---|---|
| 20261121 | base | 0 | 100 | `sha256:c9f2225c58e02845aed3a38b7ec3c67725c306bf5f41a879bd1ea4ad3348f89e` |
| 20261121 | full | 1 | 100 | `sha256:457c4928f12bb235f3352b24da5b5a81b829cd01700b0d5fcecb86a86d1a598b` |
| 20261121 | full | 2 | 100 | `sha256:db2353f3bd3e9678c42bc66fcc2b6722b693d9b59b1347cf955f3c7e788b084a` |
| 20261121 | full | 3 | 100 | `sha256:8a98dd7f72fe8442643294ed8c8db70e05d717798b30ddeb301c20c986672728` |
| 20261121 | finetune | 1 | 9 | `sha256:254d91caf5c7e994bbd3358ad59faf68db4c59d0ad2e10d5077f8a3fe648d488` |
| 20261121 | finetune | 2 | 23 | `sha256:8da1b662a138c16c7f7321e7cc0e1c0940886efcebb5b44f8aa6e2c473d96d0a` |
| 20261121 | finetune | 3 | 9 | `sha256:36cc3b1d9cf8f7d02149db47b8a8322d5a74e54d2d19140b7910b8416ae90d96` |
| 20261121 | replay | 1 | 29 | `sha256:940643ac1a8a8427baec1c9cf6f3a87d78075ee0334463c2956b0caa66546cd2` |
| 20261121 | replay | 2 | 10 | `sha256:271b4d97637479489ba5917e17eb56f88c507c87967c7240bf0c2245cab2b6c3` |
| 20261121 | replay | 3 | 11 | `sha256:91934fd51295690c76384624bdc7aa80ebcb7796f7aabe478041aaff69561004` |
| 20261122 | base | 0 | 100 | `sha256:a3d4cb88793dea93a666eafc280ad48add709365bd93300fa4aa891bb587b159` |
| 20261122 | full | 1 | 100 | `sha256:3d5b66e9866c7ca4655326ab9020b719c2a7550180c1851f436e6bb3ed1293ee` |
| 20261122 | full | 2 | 100 | `sha256:a54d22931111b2234f5fb352f8845ceeb4f21578423e81bd5da943d761ce24b6` |
| 20261122 | full | 3 | 100 | `sha256:c5595f933f54c0ff3ef748fd3e7c6b1b530c76de70b7dac7e3b6b89ef8d73a34` |
| 20261122 | finetune | 1 | 13 | `sha256:c5863da5418fe8dbb8e31d1f07e2d3c074e9868c3060709a439cce915c5f34b9` |
| 20261122 | finetune | 2 | 20 | `sha256:5d0c919ab7dcef1100901993cd23fc81939b2835d87b41c498a00421e4a233be` |
| 20261122 | finetune | 3 | 15 | `sha256:8cbf0b4fa2c68d877eb4764124731848d847ec2632abd203a3a70cf2e6ade616` |
| 20261122 | replay | 1 | 30 | `sha256:f550e8c33b9c91eb6f6337bfc0912b43f4a594c555643fc671b747e965b78dea` |
| 20261122 | replay | 2 | 30 | `sha256:3afe07ff1bad28a60483cad66206aa864b1a8ca7d5ff6d098438e20fb25b8b16` |
| 20261122 | replay | 3 | 18 | `sha256:14ef7eddd5889b24ccff00eae47698739f1d1a10626adc2604864cfde3599d00` |
| 20261123 | base | 0 | 44 | `sha256:cc61fb4573144fac1673efbf4596a2fb4c5d36a570236a97f074b49a7f0b5ef0` |
| 20261123 | full | 1 | 100 | `sha256:55c1a78c89a0b97d3ebf46db87c09d430dfd81e9275989bc136dc822930a9142` |
| 20261123 | full | 2 | 100 | `sha256:0a0871be1a162a695b47573d32ed9d67f739fa2d748703d2b5efc4b4f2744b88` |
| 20261123 | full | 3 | 100 | `sha256:07695c2c7fc956c02788967cc6ae64258d90e02442eea57edcc0c788c9efb2bd` |
| 20261123 | finetune | 1 | 11 | `sha256:10b6a0be62611559b19ec1cb3449d5318d7cd0afc6ca4dd95e6ca701aba28493` |
| 20261123 | finetune | 2 | 11 | `sha256:d2b7f12335b80ea907c31dad991e74bf48c4514cc052b9f3e7910a528329c438` |
| 20261123 | finetune | 3 | 14 | `sha256:d039cd7657a426775a5af1e202410ba0ef02ab9114d6cdd3a311e07a9bb4323c` |
| 20261123 | replay | 1 | 18 | `sha256:3b478c5c01291c3888233c6c7e595d4340b27069991de6fcbf6b3c3895cb0587` |
| 20261123 | replay | 2 | 27 | `sha256:e8a501fb8166b9d88c51ae5fb5f23db83919dffc706201a0286c641119a9d448` |
| 20261123 | replay | 3 | 26 | `sha256:5925388b1cd3de11e36ab00b77665882c8b526ce9ff5adee01beb51e4ff770bd` |
