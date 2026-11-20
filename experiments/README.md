# experiments/

Experiment definitions and notes (version-controlled): which config, which dataset version, what question the run answers.

- Run **outputs** (metrics, artefacts, checkpoints) go to MLflow and `checkpoints/`, not here.
- Every reported result must link to its MLflow run ID, dataset version ID, config hash and git commit (ADR-0010).
- Never record results that were not produced by a logged run.

No experiments have been run yet.
