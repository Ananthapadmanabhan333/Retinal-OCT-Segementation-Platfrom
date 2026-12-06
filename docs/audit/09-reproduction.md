# Reproduction commands

Part of the audit RLS-AUD-001 ([index](README.md)). Run every command from the repository root.
Commands are listed in the order they were used. Each one writes its outputs to the stated
place; nothing here is a substitute for reading the generated reports.

> **Windows note:** to hide the GPU from a process, set `CUDA_VISIBLE_DEVICES=-1`. An empty
> value does **not** hide it on this machine.

## 1. Environment

```bash
uv sync --locked
```

```bash
uv run python scripts/verify_gpu.py
```

```bash
uv run python scripts/environment_audit.py
```

PostgreSQL 17 on localhost. Set `RLS_DATABASE_URL` and `RLS_TEST_DATABASE_URL` in `.env` (see
`.env.example`). Never commit `.env`.

## 2. Dataset (OCT5k, research-only images)

Acquiring the data needs a manual download step; see `docs/datasets/oct5k.md`. Then:

```bash
uv run retinaseg dataset oct5k-build --seed 20261121
```

Expected identifiers: dataset `oct5k@333023d671fd`, split `1452ba0402a2`.

## 3. Models

```bash
uv run retinaseg train configs/oct5k_unet_baseline.yaml
```

```bash
uv run retinaseg compare configs/compare/oct5k-rls-unet.yaml configs/compare/oct5k-rls-attention-unet.yaml --seed 20261121 --seed 20261122 --seed 20261123
```

```bash
uv run retinaseg uncertainty checkpoints/oct5k-unet-baseline-20261120T202307Z-0f9925f1/best.json
```

GPU runs are not bit-reproducible (non-deterministic CUDA cross-entropy). Expect small
differences.

## 4. Continual-learning study (pre-registered, ADR-0020)

```bash
uv run retinaseg learn study configs/continual/oct5k-dme-incremental.yaml
```

- The study resumes from `checkpoints/continual/oct5k-dme-incremental/study_state.json`.
- After all runs it evaluates the test split once and writes the report under
  `reports/continual_learning/`.
- It refuses to train once the test split has been opened.

## 5. Audit measurements (validation split only)

```bash
CUDA_VISIBLE_DEVICES=-1 uv run python scripts/audit_validation_metrics.py --device cpu
```

```bash
uv run python scripts/audit_validation_metrics.py --device cuda --benchmark-only
```

Output: `reports/audit/validation_metrics.json` (CPU) and
`reports/audit/inference_benchmark_cuda.json` (GPU, **not run yet**).

## 6. Tests

```bash
uv run pytest tests --cov=retinaseg --cov=rls_api --cov-report=term --cov-report=json:reports/audit/coverage.json
```

```bash
uv run ruff check src services/api/src tests scripts deploy/scripts interfaces/slicer_extension
```

```bash
uv run ruff format --check src services/api/src tests scripts deploy/scripts interfaces/slicer_extension
```

```bash
uv run mypy src services/api/src scripts deploy/scripts
```

```bash
uv run mypy tests
```

```bash
uv run pre-commit run detect-secrets --all-files
```

Web application, from `interfaces/web_app`:

```bash
npm ci
```

```bash
npx tsc --noEmit
```

```bash
npx vitest run
```

```bash
npm run build
```

3D Slicer 5.12.4 functional tests. **Do not run them at the same time as pytest**, because
both reset the test database:

```bash
uv run python interfaces/slicer_extension/scripts/run_slicer_tests.py
```

## 7. Local platform (development)

```bash
uv run python -m rls_api migrate
```

```bash
uv run python -m rls_api create-admin --username admin --display-name "Administrator"
```

```bash
uv run python -m rls_api serve
```

The API package lives in `services/api/src`. If `rls_api` is not importable, set
`PYTHONPATH=services/api/src`. Web development server: `npm run dev` in `interfaces/web_app`.

## 8. Container deployment (ADR-0021)

```bash
uv run python deploy/scripts/init_secrets.py
```

```bash
cp deploy/.env.example deploy/.env
```

```bash
docker compose -f deploy/compose.yaml --env-file deploy/.env build
```

```bash
docker compose -f deploy/compose.yaml --env-file deploy/.env up -d --wait
```

```bash
uv run python deploy/scripts/stack_smoke_test.py --checkpoint oct5k-unet-baseline-20261120T202307Z-0f9925f1/best.json
```

To test in a separate, fresh stack (its own volumes):

```bash
docker compose -p rls-verify -f deploy/compose.yaml --env-file deploy/.env up -d --wait
```

```bash
uv run python deploy/scripts/stack_smoke_test.py --project rls-verify --checkpoint oct5k-unet-baseline-20261120T202307Z-0f9925f1/best.json
```

GPU services (after the GPU is free):

```bash
docker compose -f deploy/compose.yaml --env-file deploy/.env --profile gpu up -d --wait
```

Backup and verification:

```bash
docker compose -f deploy/compose.yaml --env-file deploy/.env --profile ops run --rm backup
```

```bash
docker compose -f deploy/compose.yaml --env-file deploy/.env --profile ops run --rm backup verify-backup /backups/<folder>
```
