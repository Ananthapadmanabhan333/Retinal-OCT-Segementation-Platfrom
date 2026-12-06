"""Internal GPU inference service (``rls_api inference``), ADR-0021.

Runs on the GPU host, reachable only on the internal network. Every request must carry the
shared inference token, and names the model it expects; the service checks in the database
that this model is the **approved champion** with matching weights before using it. It never
chooses a model itself and never serves a candidate.

Request: ``POST /v1/predict`` with an NPZ body (``volume``) and headers ``X-Model-Id``,
``X-Weights-SHA256``, ``X-MC-Samples``, ``X-Seed``. Response: NPZ with ``labels``,
``entropy``, ``mutual_information`` and ``meta`` (JSON).
"""

from __future__ import annotations

import json
import time
from typing import Any

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool

from rls_api.db import Database
from rls_api.observability import (
    INFERENCE_SECONDS,
    INFERENCES,
    REGISTRY,
    gpu_collector,
    install_http_observability,
)
from rls_api.security.crypto import constant_eq
from rls_api.services.inference import ModelRegistryCache
from rls_api.services.inference_backend import (
    LocalInference,
    ModelRef,
    NotDeployableError,
    check_deployable,
    from_npz,
    to_npz,
)
from rls_api.settings import Settings

MAX_SAMPLES = 50


def create_inference_app(settings: Settings, db: Database | None = None) -> FastAPI:
    if not settings.inference_token:
        raise RuntimeError("RLS_INFERENCE_TOKEN is required for the inference service")
    database = db or settings.database()
    backend = LocalInference(ModelRegistryCache(settings.device))
    app = FastAPI(title="RLS inference (internal)", docs_url=None, openapi_url=None, redoc_url=None)
    install_http_observability(app, "inference", database)
    if gpu_collector not in REGISTRY.collectors:
        REGISTRY.collectors.append(gpu_collector)
    token = settings.inference_token

    def authorised(request: Request, expected: str | None) -> bool:
        return bool(expected) and constant_eq(
            request.headers.get("authorization", ""), f"Bearer {expected}"
        )

    @app.get("/health")
    def health() -> dict[str, Any]:
        loaded = backend.cache._loaded
        return {"status": "ok", "model_loaded": loaded[0] if loaded else None}

    @app.get("/metrics")
    def metrics(request: Request) -> Response:
        if not authorised(request, settings.metrics_token):
            raise HTTPException(404, "not found")
        return Response(REGISTRY.render(), media_type="text/plain; version=0.0.4")

    @app.post("/v1/predict")
    async def predict(request: Request) -> Response:
        if not authorised(request, token):
            raise HTTPException(401, "invalid inference token")
        length = int(request.headers.get("content-length") or 0)
        if length <= 0 or length > settings.max_upload_size:
            raise HTTPException(413, "volume missing or too large")
        model_id = request.headers.get("x-model-id", "")
        weights = request.headers.get("x-weights-sha256", "")
        try:
            n_samples = int(request.headers.get("x-mc-samples", "10"))
            seed = int(request.headers.get("x-seed", "0"))
        except ValueError as exc:
            raise HTTPException(422, "invalid sample count or seed") from exc
        if not 1 <= n_samples <= MAX_SAMPLES:
            raise HTTPException(422, f"MC samples must be 1..{MAX_SAMPLES}")

        def _check() -> ModelRef:
            with database.session() as s:
                m = check_deployable(s, model_id, weights)
                return ModelRef(m.id, settings.repo_root / m.manifest_path, m.weights_sha256)

        try:
            ref = await run_in_threadpool(_check)
        except NotDeployableError as exc:
            INFERENCES.inc(outcome="refused")
            raise HTTPException(409, str(exc)) from exc
        arrays = from_npz(await request.body())
        volume = arrays.get("volume")
        if volume is None or volume.ndim != 3:
            raise HTTPException(422, "body must be an NPZ with a 3-D 'volume'")
        start = time.perf_counter()
        try:  # off the event loop: /health and /metrics stay responsive during inference
            result = await run_in_threadpool(backend.predict, ref, volume, n_samples, seed)
        except Exception:
            INFERENCES.inc(outcome="error")
            raise
        INFERENCE_SECONDS.observe(time.perf_counter() - start)
        INFERENCES.inc(outcome="ok")
        meta = {
            "info": result.info,
            "version": result.version,
            "device": result.device,
            "foreground": result.foreground,
            "per_bscan": result.prediction.per_bscan,
            "seconds": result.prediction.seconds,
        }
        body = to_npz(
            labels=result.prediction.labels,
            entropy=result.prediction.entropy,
            mutual_information=result.prediction.mutual_information,
            meta=json.dumps(meta, default=str),
        )
        return Response(body, media_type="application/octet-stream")

    return app
