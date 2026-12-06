# ADR-0020: Controlled incremental and continual learning (champion–challenger)

- **Status:** Accepted
- **Approved:** 2026-11-21. The project owner approved:
  - the champion–challenger lifecycle with a second-person approval;
  - the diagnosis-incremental simulation protocol (§6);
  - a single, pre-registered use of the locked test split;
  - running the GPU study after the attention comparison finishes.
- **Date:** 2026-11-21
- **Related:** ADR-0007 (governed continual learning), ADR-0009 (dataset versions and splits),
  ADR-0010 (model registry), ADR-0018 (platform), ADR-0019 (learning queue)

## Context

ADR-0007 decided that learning is offline, gated and approved by people. ADR-0019 produces a
queue of approved, quality-checked, pseudonymised corrections. Nothing yet turns that queue into
a model. In addition, the platform lets anyone with `model:manage` activate any registered model,
with no evidence that it is at least as good as the model it replaces.

The owner asked for:
- ingestion, validation, incremental fine-tuning, experience replay;
- checkpoint management, candidate models, validation gates, comparison, approval and rollback;
- a study comparing full retraining, fine-tuning, and fine-tuning with replay.

## Decision

### 1. Lifecycle (champion–challenger)

- The **champion** is the single active model. It stays active until a person activates an
  approved challenger. **Nothing is deployed automatically.**
- A model moves through: `candidate` → (gates) → `validated` or `gates_failed` → (second
  person) `approved` or `rejected` → `active` → `superseded` / `retired`.
- Every transition is an append-only **model event** with the actor, a statement and details.
  The `models.status` column is a convenience copy of the latest event.
- **Activation** requires an `approved` model.
  - Approval requires a gate report that **passed** against the **current** champion.
  - If the champion changes, earlier gate reports no longer count.
- **Approval** needs the new permission `model:approve`, held by the clinical reviewer role.
  Administrators do not hold it: approval is a clinical and quality decision, not an IT one.
  - The approver must differ from whoever requested the training and from whoever registered
    the model.
  - The approver must give a statement of at least 10 characters.
  - The approver must acknowledge the gate policy's status (see §4).
- **Rollback** re-activates a previously approved model (one that has been active before) with
  a reason. No new gates are needed, because that model was approved. It is recorded as a
  `rolled_back` event.
- Models already active before this ADR keep working. They are recorded as **"activated before
  ADR-0020 gates"**.

### 2. Ingestion and training-data validation

- A learning run takes a **snapshot of the queued entries** (ADR-0019) and exports, per entry:
  - the image volume;
  - the approved label volume;
  - the provenance.
- The engine converts the export into an immutable **correction set**:
  - a content-addressed directory under `data/processed/corrections/<version>/`;
  - a manifest listing the queue entry, annotation, image hash, pseudonym, criteria version and
    quality status of every sample.
- Validation refuses a set, with reasons, if:
  - label values are outside `0..n_bands`;
  - shapes differ from the image;
  - a B-scan is empty, or the layer order is broken in more than the allowed share of columns;
  - an entry is not approved, or its queue status is not `queued`;
  - a pseudonym is missing.
- **Leakage check:** every B-scan is compared with the evaluation images of the registered
  dataset (validation and test splits). The comparison uses exact pixel hashes and the
  near-duplicate features of `retinaseg.data.duplicates`, including a mirrored copy. A match
  removes the B-scan from training and records why.
- Corrections are split into training and **holdout** subsets by **pseudonym**: one subject is
  never on both sides. The holdout measures performance on new samples in the gates.

### 3. Learning methods and checkpoints

- **Full retraining:** from scratch, with the champion's recipe, on the original training split
  plus the correction set.
- **Incremental fine-tuning:** starts from the champion's verified weights and trains on the new
  data only. It uses a lower learning rate, a short schedule and early stopping.
- **Fine-tuning with experience replay:** as above, but every batch mixes new samples with a
  fixed-size **replay buffer** of earlier training data.
  - The buffer is stratified by source and diagnosis group, with a fixed seed.
  - Its exact contents are recorded.
- Model selection uses the validation images of every data source seen so far, weighted equally
  per source. The same rule applies to all three methods.
- A candidate checkpoint is create-only and hash-verified (ADR-0010). Its manifest has a
  **lineage** block:
  - parent model (weights hash);
  - method and fine-tuning recipe;
  - dataset version and split;
  - correction-set version and manifest hash;
  - replay-buffer hash;
  - queue entries used;
  - seed, git commit and config hash.

### 4. Validation gates, regression tests and comparison

- A gate run evaluates the champion and the challenger on the same images:
  - the locked **gate set** (the dataset's test split), overall and per diagnosis group;
  - the correction **holdout**.
- It compares the two models with **paired per-image differences** and percentile-bootstrap
  confidence intervals:
  - foreground Dice per layer;
  - foreground Dice overall;
  - expected calibration error of the softmax output.
- **Gates:**
  1. Non-inferiority on the gate set: the lower confidence bound of the difference is above
     −margin, overall and per layer.
  2. Forgetting: the same test on the original (pre-correction) data.
  3. Improvement or non-inferiority on the holdout. A holdout smaller than the policy minimum is
     **not evaluable**, which fails the gate.
  4. Subgroups: non-inferiority per diagnosis group.
  5. Calibration: not worse than the champion by more than the margin.
  6. Per-image regression: no image may lose more Dice than the policy allows.
  7. Functional regression tests:
     - the weights hash verifies;
     - the label set and ontology match the champion;
     - output shapes are correct;
     - predictions are deterministic;
     - there are no non-finite outputs;
     - inference time is within a factor of the champion's.
- Margins and minimums live in a versioned **gate policy** (`configs/governance/gate_policy.yaml`).
  - ADR-0007 assigns these values to the Clinical and ML leads.
  - Until they set them, the policy is marked **`provisional`**. Its values are engineering
    placeholders, not validated clinical limits.
  - The gate report, the approval dialog and the research report state this.
- The gate set is reused for every candidate, so the risk of adaptive overfitting grows with
  each use. Only aggregate metrics are shown, and the number of gate runs is recorded in every
  report.

### 5. Platform

- Migration `0003`:
  - `model_events` (append-only);
  - `gate_reports` (append-only);
  - `models.parent_model_id`, `models.lineage`;
  - job kinds `learn` and `gates`.
- The job worker exports the queue snapshot, runs `retinaseg learn run` or
  `retinaseg learn gates`, and registers the outputs.
  - A finished learning job registers a **candidate**; it never activates it.
  - A finished gate job stores the report and records `validated` or `gates_failed`.
- Endpoints: start a learning run, lineage, gate runs and reports, champion–challenger
  comparison, approve, reject, activate (approved only) and rollback.

### 6. Pre-registered research protocol (simulation)

There are no expert corrections made on this platform yet. The study therefore simulates
arriving annotations with **existing OCT5k manual gradings**. Every report states that it is a
simulation.

- **Data:**
  - dataset `oct5k@333023d671fd`, split `1452ba0402a2` (70/15/15, group-disjoint, stratified);
  - old domain: Normal and AMD;
  - new domain: DME;
  - the DME training volumes arrive in **3 rounds** (volume-level, fixed seed, cumulative).
- **Base model:** `rls_unet` with the recipe of `configs/compare/oct5k-rls-unet.yaml`, trained
  from scratch on old-domain training data and selected on old-domain validation data.
  `max_epochs` is 100 and early-stopping patience is 20 (applies to full retraining too).
- **Methods per round:**
  - full retraining on all training data seen so far;
  - fine-tuning on the round's data, starting from the same method's previous-round model;
  - fine-tuning with replay: 50 % replay batches, a buffer of 128 B-scans drawn from the
    previous rounds' training data.
- **Fine-tuning recipe:** learning rate 1e-4, cosine schedule, 30 epochs of 40 iterations,
  early-stopping patience 8, no warm-up.
- **Seeds:** 20261121, 20261122, 20261123, run seed by seed.
- **Evaluation, once, at the end, on the test split:**
  - new-sample performance: DME test, foreground Dice, overall and per layer;
  - old-sample performance: Normal + AMD test;
  - catastrophic forgetting: old-sample Dice of the base model minus that of each later model,
    and backward transfer between rounds;
  - generalisation: all test subjects (all unseen), per-diagnosis spread, validation-to-test
    gap. With one device and one site, out-of-distribution generalisation **cannot** be
    measured here;
  - annotation efficiency: new-domain Dice against the cumulative number of new annotated
    B-scans, and GPU time per method;
  - improvement across rounds: every metric per round.
- **Statistics:** mean and SD across seeds, and paired per-image bootstrap 95 % CIs between
  methods. This is a descriptive study; no hypothesis test is planned.
- The protocol is fixed in `configs/continual/oct5k-dme-incremental.yaml`. Its hash is recorded
  in the report. Any deviation is reported as a deviation.

## Implementation

- Engine (`src/retinaseg/continual_learning/`):
  - `protocol.py`: recipes, gate policy and study protocol;
  - `data.py`: correction sets, subsets, rounds, mixture sampling;
  - `validation.py`: training-data validation and leakage;
  - `replay.py`: stratified replay buffer;
  - `learner.py`: shared learning step for all three methods;
  - `evaluation.py`: per-image Dice, calibration, paired volume bootstrap;
  - `gates.py`, `runs.py`, `study.py`, `report.py`.
- CLI: `retinaseg learn run | gates | study`.
- Configs:
  - `configs/continual/oct5k-dme-incremental.yaml` (pre-registered protocol);
  - `configs/continual/platform-learning.yaml`;
  - `configs/governance/gate_policy.yaml` (`gp-0.1`, provisional).
- Platform:
  - migration `0003`;
  - `services/model_lifecycle.py`;
  - `routers/governance.py`;
  - catalog activation, rollback and retirement through the lifecycle;
  - job worker kinds `learn` and `gates`.
- Web: Models page (lifecycle, gates, comparison, lineage, decisions); learning queue page
  (start a learning run).
- Tests:
  - `tests/unit/test_continual_learning.py`;
  - `tests/integration/test_model_governance.py`;
  - the platform test now goes through approval before activation.
- Infrastructure change on 2026-11-21: full-resolution validation and evaluation now run one
  B-scan at a time (`EVAL_BATCH_SIZE = 1`). Scores are per image, so results do not change. The
  attention comparison ran out of memory on the 8 GB GPU shared with desktop programs.

### Known deviations from the decision (phase-gate review, 2026-11-21)

- **Checkpoint selection in platform learning runs uses the original validation split only.**
  The decision above says "every data source seen so far". In a platform run, the expert
  corrections are split by subject into training and a **holdout**, and the holdout is reserved
  for the gates. Using it for selection as well would bias the gates in the candidate's favour.
  Consequence: early stopping and the best epoch follow the old data only, so a run can stop
  before the gain on the new data appears. The gates still measure the new data on the holdout.
  The pre-registered study is not affected: there, each round's new-disease validation images
  are a separate source, apart from the test split.
  Options are (a) a three-way split of the corrections (train / selection / gate) once the
  queue is large enough, or (b) a fixed epoch count without selection. Neither is chosen yet:
  it needs the size of real correction batches, which no partner data has shown yet.
- **Engine review findings closed before the study's first valid run:**
  - mixture sampler (per-row sampling, exact replay share);
  - non-finite per-image Dice now fails the per-image gate;
  - the calibration gate needs at least two volumes;
  - the inference-time gate uses a benchmark of both models, not evaluation wall time;
  - the gate job checks the candidate's lineage against the champion and correction set;
  - the study refuses training after the test split was opened, records the test access
    before evaluating, and checks every evaluation against the trained weights.
  The deviation is recorded in `study_state.json`.
- **GPU shared during the study (timing confound).** The phase-gate test runs on 2026-11-21
  used the GPU while the study trained, because an empty `CUDA_VISIBLE_DEVICES` does not hide
  the GPU on this Windows machine. The study's epoch and training times are therefore
  confounded; its accuracy results are not affected. The study report must say so. The
  running study writes `study_state.json`, so the note is recorded here, not there.
  At 11:53:05Z the study itself crashed (cuDNN execution failure in full-retraining round 1)
  while the GPU was shared. It was stopped, the crash was recorded in `study_state.json` as
  an infrastructure deviation, and the study resumed at 12:20Z with the identical protocol.

## Alternatives considered

| Option | Pros | Cons | Why not chosen |
|---|---|---|---|
| Auto-activate a candidate when gates pass | Fast | No accountable decision; gates cannot capture everything | Rejected (ADR-0007) |
| Regularisation only (EWC/LwF), no replay | No old data kept | More hyper-parameters; replay is the stronger, simpler baseline | Deferred: can be added as a method |
| Gates on the validation split | Test split untouched | Validation also drives model selection, so it is biased | Test split used as a locked gate set |
| Fixed clinical thresholds now | Simple | No clinical evidence for any value | Provisional policy until the leads set it |

## Consequences

- Positive:
  - Every active model has a traceable lineage and a recorded human decision.
  - Rollback is one audited step.
  - The study measures forgetting, not only accuracy.
- Negative:
  - Gating needs a large enough holdout. Small correction sets cannot pass, by design.
  - Repeated use of the gate set erodes its independence.
  - Simulated corrections are full manual gradings, not edits of model output, so annotation
    effort is approximated by the B-scan count.
- Follow-up:
  - Clinical and ML leads set the gate policy (RLS-REG-001 §13).
  - Repeat the study with real platform corrections when enough exist.

## Regulatory / safety impact

Research use only. The design implements ADR-0007 risk controls H-03 and S-05 (unvalidated
model change, catastrophic forgetting). Gate thresholds are safety-relevant configuration under
change control. Approval is a research decision, not a clinical sign-off or a regulatory change
notification. Models trained on OCT5k images stay research-only and are not for commercial use.
