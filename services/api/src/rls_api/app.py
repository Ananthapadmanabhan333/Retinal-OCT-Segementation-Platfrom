"""FastAPI application factory (platform backend, ADR-0018)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from rls_api import API_PREFIX, API_VERSION
from rls_api.context import AppContext
from rls_api.db import Database
from rls_api.observability import install_http_observability
from rls_api.routers import (
    auth,
    catalog,
    governance,
    hitl,
    images,
    jobs,
    predictions,
    system,
    users,
)
from rls_api.security.crypto import constant_eq
from rls_api.settings import Settings

REASONS = {
    400: "bad_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    409: "conflict",
    413: "too_large",
    422: "invalid",
    423: "locked",
    503: "unavailable",
}
CSP = (
    "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; "
    # 'wasm-unsafe-eval': upload hashing uses WebAssembly (hash-wasm); it does not allow eval()
    "script-src 'self' 'wasm-unsafe-eval'; connect-src 'self'; font-src 'self' data:; "
    "object-src 'none'; "
    "base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
)


def install_metrics(app: FastAPI, token: str | None, db: Database) -> None:
    """``GET /metrics`` for Prometheus: bearer-token protected; absent without a token."""
    if not token:
        return
    from rls_api.observability import REGISTRY, gpu_collector

    def platform_collector() -> None:
        collect_platform_metrics(db)

    if platform_collector not in REGISTRY.collectors:
        REGISTRY.collectors[:] = [platform_collector]

    @app.get("/metrics", include_in_schema=False)
    def metrics(request: Request) -> Response:
        sent = request.headers.get("authorization", "")
        if not constant_eq(sent, f"Bearer {token}"):
            raise HTTPException(404, "not found")
        return Response(REGISTRY.render(), media_type="text/plain; version=0.0.4")

    _ = gpu_collector  # GPU gauges come from the inference service / worker, not the API


def collect_platform_metrics(db: Database) -> None:
    """Gauges read from the database at scrape time (no personal data)."""
    from sqlalchemy import func, select

    from rls_api.db.models import AuditRecord, ErrorEvent, Job, Model, SystemSetting, utcnow
    from rls_api.observability import REGISTRY

    g = _gauge(REGISTRY, "rls_platform", "Platform state from the database")
    g.clear()
    with db.session() as s:
        for status, n in s.execute(select(Job.status, func.count()).group_by(Job.status)):
            g.set(n, metric="jobs", status=status)
        for status, n in s.execute(select(Model.status, func.count()).group_by(Model.status)):
            g.set(n, metric="models", status=status)
        champion = s.execute(select(Model).where(Model.status == "active")).scalars().first()
        g.set(1 if champion else 0, metric="champion_present")
        if champion:
            g.set(1, metric="champion", version=champion.version)
        hb = s.get(SystemSetting, "worker.heartbeat")
        if hb is not None:
            at = hb.value.get("v", {}).get("ts")
            if at:
                from datetime import datetime

                age = (utcnow() - datetime.fromisoformat(at)).total_seconds()
                g.set(age, metric="worker_heartbeat_age_seconds")
                g.set(1, metric="worker_state", state=str(hb.value["v"].get("state")))
        last_backup = s.execute(
            select(AuditRecord.ts)
            .where(AuditRecord.action == "backup.created")
            .order_by(AuditRecord.seq.desc())
            .limit(1)
        ).scalar()
        if last_backup is not None:
            g.set((utcnow() - last_backup).total_seconds(), metric="last_backup_age_seconds")
        else:
            g.set(float("inf"), metric="last_backup_age_seconds")
        open_errors = s.execute(select(func.coalesce(func.sum(ErrorEvent.count), 0))).scalar()
        g.set(float(open_errors or 0), metric="error_events_total")


def _gauge(registry: Any, name: str, help_text: str) -> Any:
    from rls_api.observability import Gauge

    for m in registry.metrics:
        if m.name == name:
            return m
    return registry.add(Gauge(name, help_text))


def create_app(settings: Settings, db: Database | None = None) -> FastAPI:
    database = db or settings.database()
    context = AppContext(settings=settings, db=database)
    app = FastAPI(
        title="RLS Research Platform API",
        version=API_VERSION,
        docs_url=None if settings.allow_remote or settings.behind_proxy else f"{API_PREFIX}/docs",
        openapi_url=(
            None if settings.allow_remote or settings.behind_proxy else f"{API_PREFIX}/openapi.json"
        ),
        redoc_url=None,
    )
    app.state.ctx = context
    install_http_observability(app, "api", database)
    from rls_api.observability import INFERENCE_REMOTE

    INFERENCE_REMOTE.set(1 if settings.inference_url else 0)
    install_metrics(app, settings.metrics_token, database)

    @app.exception_handler(HTTPException)
    async def _http_error(_: Request, exc: HTTPException) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            headers=exc.headers,
            content={"error": REASONS.get(exc.status_code, "error"), "detail": exc.detail},
        )

    @app.exception_handler(RequestValidationError)
    async def _validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        fields = [
            {
                "field": ".".join(str(x) for x in e.get("loc", ())[1:]) or "body",
                "message": str(e.get("msg", "invalid")),
            }
            for e in exc.errors()
        ]
        summary = "; ".join(f"{f['field']}: {f['message']}" for f in fields[:5])
        return JSONResponse(
            status_code=422, content={"error": "invalid", "detail": summary, "fields": fields}
        )

    @app.exception_handler(Exception)
    async def _unexpected(_: Request, exc: Exception) -> JSONResponse:
        return JSONResponse(
            status_code=500,
            content={
                "error": "internal_error",
                "detail": "Unexpected server error. It has been logged.",
            },
        )

    @app.middleware("http")
    async def _security_headers(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("X-Frame-Options", "DENY")
        if settings.tls:
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
            )
        response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        response.headers.setdefault(
            "Permissions-Policy", "camera=(), microphone=(), geolocation=()"
        )
        if request.url.path.startswith(API_PREFIX):
            response.headers.setdefault("Cache-Control", "no-store")
        else:
            response.headers.setdefault("Content-Security-Policy", CSP)
        return response

    for module in (system, auth, users, images, predictions, hitl, catalog, jobs, governance):
        app.include_router(module.router, prefix=API_PREFIX)

    if settings.serve_web_dir and (settings.serve_web_dir / "index.html").is_file():
        _mount_spa(app, settings.serve_web_dir)
    return app


def _mount_spa(app: FastAPI, web_dir: Path) -> None:
    """Serve the built web application same-origin (history-API routes fall back to index.html)."""
    assets = web_dir / "assets"
    if assets.is_dir():
        app.mount("/assets", StaticFiles(directory=assets), name="assets")
    index = web_dir / "index.html"

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str) -> Any:
        if path.startswith(API_PREFIX.strip("/")):
            raise HTTPException(404, "not found")
        candidate = (web_dir / path).resolve()
        if path and candidate.is_file() and candidate.is_relative_to(web_dir.resolve()):
            return FileResponse(candidate)
        return FileResponse(index, headers={"Cache-Control": "no-cache"})
