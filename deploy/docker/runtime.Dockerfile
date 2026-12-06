# syntax=docker/dockerfile:1.7
# RLS runtime image (ADR-0021): API, GPU inference service and training/learning workers.
# One image, built from the same uv.lock as development, so every service runs exactly the
# locked engine and backend. The CUDA-enabled PyTorch wheels carry their CUDA libraries; the
# NVIDIA driver comes from the host through the NVIDIA Container Toolkit (GPU services only).
#
# Build (from the repository root):  docker build -f deploy/docker/runtime.Dockerfile -t rls-runtime:<version> .

ARG PYTHON_IMAGE=python:3.11.9-slim-bookworm
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.11.21

FROM ${UV_IMAGE} AS uv

FROM ${PYTHON_IMAGE} AS build
COPY --from=uv /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/venv
WORKDIR /src
# 1) dependencies only (cached layer): lockfile and project metadata
COPY pyproject.toml uv.lock README.md ./
COPY services/api/pyproject.toml services/api/pyproject.toml
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --all-packages --no-install-workspace
# 2) the code
COPY src ./src
COPY services/api/src services/api/src
COPY services/api/README.md services/api/README.md
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --all-packages --no-editable

FROM ${PYTHON_IMAGE} AS runtime
# PostgreSQL 17 client (pg_dump/pg_restore for backups) from the PostgreSQL project's repository.
RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates curl gnupg tini \
 && install -d /usr/share/postgresql-common/pgdg \
 && curl -fsSL -o /usr/share/postgresql-common/pgdg/apt.postgresql.org.asc \
      https://www.postgresql.org/media/keys/ACCC4CF8.asc \
 && echo "deb [signed-by=/usr/share/postgresql-common/pgdg/apt.postgresql.org.asc] https://apt.postgresql.org/pub/repos/apt bookworm-pgdg main" \
      > /etc/apt/sources.list.d/pgdg.list \
 && apt-get update \
 && apt-get install -y --no-install-recommends postgresql-client-17 \
 && apt-get purge -y curl gnupg && apt-get autoremove -y \
 && rm -rf /var/lib/apt/lists/*
RUN groupadd --system --gid 10001 rls && useradd --system --uid 10001 --gid rls --home /app rls
COPY --from=build /opt/venv /opt/venv
WORKDIR /app
# configs are part of the release (protocols, gate and retention policies, experiment configs)
COPY --chown=root:root configs ./configs
ENV PATH=/opt/venv/bin:$PATH PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    RLS_PG_BIN=/usr/lib/postgresql/17/bin MLFLOW_DISABLE_AGENT_HINT=1 \
    RLS_REPO_ROOT=/app
# writable state lives only in volumes: /var/lib/rls (RLS_API_DATA_DIR: blobs, jobs, learning),
# /app/checkpoints, /app/mlruns, /app/reports, /backups. A new named volume copies the owner of
# the image folder it is mounted on, so these must belong to the rls user here.
RUN mkdir -p /var/lib/rls /app/data /app/checkpoints /app/mlruns /app/reports /backups \
 && chown -R rls:rls /var/lib/rls /app/data /app/checkpoints /app/mlruns /app/reports /backups \
 && chmod 0700 /var/lib/rls
USER rls
LABEL org.opencontainers.image.title="rls-runtime" \
      org.opencontainers.image.description="RLS research platform runtime (Research Use Only)" \
      org.opencontainers.image.licenses="Proprietary"
ENTRYPOINT ["/usr/bin/tini", "--", "python", "-m", "rls_api"]
CMD ["serve"]
