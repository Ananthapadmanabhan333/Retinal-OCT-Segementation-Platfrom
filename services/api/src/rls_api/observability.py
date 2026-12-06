"""Observability: metrics, structured logs, request ids, error tracking (ADR-0021).

* **Metrics** in the Prometheus text exposition format, implemented here (no extra SOUP).
  Labels never contain personal data: route *templates* (``/api/v1/images/{image_id}``),
  methods, status classes, model versions.
* **Logs** are JSON lines on stdout (containers) with a request id; no request bodies, no
  query strings, no user names (user ids are opaque).
* **Error tracking**: unhandled exceptions are grouped by a fingerprint (exception type +
  code locations) into the ``error_events`` table. Only file/line/function of each frame and a
  truncated message are kept: no local variables, no request data. Nothing leaves the host.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import sys
import threading
import time
import traceback
import uuid
from collections.abc import Callable, Iterable
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from fastapi import FastAPI

REQUEST_ID: ContextVar[str] = ContextVar("request_id", default="-")


# --- metrics ------------------------------------------------------------------------------------


def _fmt_labels(labels: tuple[tuple[str, str], ...]) -> str:
    if not labels:
        return ""
    inner = ",".join(
        f'{k}="{v.replace(chr(92), chr(92) * 2).replace(chr(34), chr(92) + chr(34))}"'
        for k, v in labels
    )
    return "{" + inner + "}"


class _Metric:
    kind = "untyped"

    def __init__(self, name: str, help_text: str) -> None:
        self.name, self.help = name, help_text
        self._lock = threading.Lock()

    def header(self) -> list[str]:
        return [f"# HELP {self.name} {self.help}", f"# TYPE {self.name} {self.kind}"]


class Counter(_Metric):
    kind = "counter"

    def __init__(self, name: str, help_text: str) -> None:
        super().__init__(name, help_text)
        self._values: dict[tuple[tuple[str, str], ...], float] = {}

    def inc(self, amount: float = 1.0, **labels: str) -> None:
        key = tuple(sorted(labels.items()))
        with self._lock:
            self._values[key] = self._values.get(key, 0.0) + amount

    def render(self) -> list[str]:
        with self._lock:
            items = sorted(self._values.items())
        return self.header() + [f"{self.name}{_fmt_labels(k)} {v}" for k, v in items]


class Gauge(_Metric):
    kind = "gauge"

    def __init__(self, name: str, help_text: str) -> None:
        super().__init__(name, help_text)
        self._values: dict[tuple[tuple[str, str], ...], float] = {}

    def set(self, value: float, **labels: str) -> None:
        with self._lock:
            self._values[tuple(sorted(labels.items()))] = float(value)

    def clear(self) -> None:
        with self._lock:
            self._values.clear()

    def render(self) -> list[str]:
        with self._lock:
            items = sorted(self._values.items())
        return self.header() + [f"{self.name}{_fmt_labels(k)} {v}" for k, v in items]


class Histogram(_Metric):
    kind = "histogram"

    def __init__(self, name: str, help_text: str, buckets: Iterable[float]) -> None:
        super().__init__(name, help_text)
        self.buckets = tuple(sorted(buckets))
        self._data: dict[tuple[tuple[str, str], ...], list[float]] = {}

    def observe(self, value: float, **labels: str) -> None:
        key = tuple(sorted(labels.items()))
        with self._lock:
            row = self._data.setdefault(key, [0.0] * (len(self.buckets) + 2))
            for i, b in enumerate(self.buckets):
                if value <= b:
                    row[i] += 1
            row[-2] += value  # sum
            row[-1] += 1  # count

    def render(self) -> list[str]:
        out = self.header()
        with self._lock:
            items = sorted((k, list(v)) for k, v in self._data.items())
        for key, row in items:
            for i, b in enumerate(self.buckets):
                out.append(f"{self.name}_bucket{_fmt_labels((*key, ('le', repr(b))))} {row[i]}")
            out.append(f"{self.name}_bucket{_fmt_labels((*key, ('le', '+Inf')))} {row[-1]}")
            out.append(f"{self.name}_sum{_fmt_labels(key)} {row[-2]}")
            out.append(f"{self.name}_count{_fmt_labels(key)} {row[-1]}")
        return out


class Registry:
    def __init__(self) -> None:
        self.metrics: list[_Metric] = []
        self.collectors: list[Callable[[], None]] = []

    def add(self, metric: Any) -> Any:
        self.metrics.append(metric)
        return metric

    def render(self) -> str:
        for collect in self.collectors:
            try:
                collect()
            except Exception:
                logging.getLogger("rls.metrics").exception("metrics collector failed")
        lines: list[str] = []
        for m in self.metrics:
            lines += m.render()  # type: ignore[attr-defined]
        return "\n".join(lines) + "\n"


REGISTRY = Registry()
HTTP_REQUESTS = REGISTRY.add(
    Counter("rls_http_requests_total", "HTTP requests by method, route template and status")
)
HTTP_LATENCY = REGISTRY.add(
    Histogram(
        "rls_http_request_duration_seconds",
        "HTTP request duration by route template",
        (0.01, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 120),
    )
)
ERRORS = REGISTRY.add(Counter("rls_errors_total", "Unhandled exceptions by component"))
AUTH_EVENTS = REGISTRY.add(
    Counter("rls_auth_events_total", "Authentication outcomes (login, mfa, rate_limited ...)")
)
INFERENCES = REGISTRY.add(Counter("rls_inference_total", "Inference requests by outcome"))
INFERENCE_SECONDS = REGISTRY.add(
    Histogram(
        "rls_inference_seconds",
        "Model inference time per volume",
        (1, 2, 5, 10, 20, 40, 60, 120, 300, 900),
    )
)
INFO = REGISTRY.add(Gauge("rls_build_info", "Component and version (value 1)"))
GPU = REGISTRY.add(Gauge("rls_gpu", "GPU state from nvidia-smi (fallback when DCGM is absent)"))
INFERENCE_REMOTE = REGISTRY.add(
    Gauge("rls_inference_remote_configured", "1 when the API uses the separate inference service")
)


def gpu_collector() -> None:
    from rls_api.services.jobs import gpu_status

    GPU.clear()
    g = gpu_status()
    if not g.get("available"):
        GPU.set(0, metric="available")
        return
    GPU.set(1, metric="available", name=str(g["name"]))
    GPU.set(g["utilization_pct"], metric="utilization_pct")
    GPU.set(g["memory_used_mib"], metric="memory_used_mib")
    GPU.set(g["memory_total_mib"], metric="memory_total_mib")
    GPU.set(g["temperature_c"], metric="temperature_c")


# --- logging ------------------------------------------------------------------------------------


class JsonFormatter(logging.Formatter):
    def __init__(self, component: str) -> None:
        super().__init__()
        self.component = component

    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, Any] = {
            "ts": datetime.now(UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname.lower(),
            "component": self.component,
            "logger": record.name,
            "msg": record.getMessage(),
            "request_id": REQUEST_ID.get(),
        }
        for key in ("route", "method", "status", "duration_ms", "user_id", "fingerprint"):
            if hasattr(record, key):
                entry[key] = getattr(record, key)
        if record.exc_info and record.exc_info[0] is not None:
            entry["error"] = record.exc_info[0].__name__
            entry["frames"] = frames(record.exc_info[2])
        return json.dumps(entry, default=str)


def configure_logging(component: str, level: str = "INFO") -> None:
    """JSON logs on stdout; uvicorn's plain access log is replaced by ours."""
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter(component))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)
    for name in ("uvicorn", "uvicorn.error"):
        logging.getLogger(name).handlers[:] = []
        logging.getLogger(name).propagate = True
    logging.getLogger("uvicorn.access").disabled = True
    INFO.set(1, component=component, version=_version())


def _version() -> str:
    try:
        from rls_api import __version__

        return str(__version__)
    except ImportError:
        return "unknown"


# --- error tracking -----------------------------------------------------------------------------

_DIGITS = re.compile(r"\d{4,}")
_QUOTED = re.compile(r"'[^']{24,}'|\"[^\"]{24,}\"")


def frames(tb: Any) -> list[str]:
    """``file:line:function`` of each frame (paths relative to the package), no locals."""
    out = []
    for f in traceback.extract_tb(tb):
        path = f.filename.replace("\\", "/")
        for marker in ("/rls_api/", "/retinaseg/", "/site-packages/"):
            if marker in path:
                path = marker.strip("/") + "/" + path.split(marker, 1)[1]
                break
        else:
            path = path.rsplit("/", 1)[-1]
        out.append(f"{path}:{f.lineno}:{f.name}")
    return out[-25:]


def scrub(message: str) -> str:
    """Error messages may echo input; drop long digit runs and long quoted values."""
    return _QUOTED.sub("'…'", _DIGITS.sub("#", message))[:500]


def safe_message(exc: BaseException) -> str:
    """Database errors can quote row values (``DETAIL: Key (x)=(...)``): keep only the type."""
    module = type(exc).__module__ or ""
    if module.startswith(("sqlalchemy", "psycopg")):
        return f"{type(exc).__name__} (database error; details withheld)"
    return scrub(str(exc))


def fingerprint(exc_type: str, stack: list[str]) -> str:
    own = [s for s in stack if s.startswith(("rls_api/", "retinaseg/"))] or stack
    key = (
        exc_type + "|" + "|".join(s.rsplit(":", 2)[0] + ":" + s.rsplit(":", 1)[1] for s in own[-5:])
    )
    return hashlib.sha256(key.encode()).hexdigest()[:16]


def record_error(db: Any, component: str, exc: BaseException, route: str) -> str:
    """Store or update the error group; never raises."""
    stack = frames(exc.__traceback__)
    fp = fingerprint(type(exc).__name__, stack)
    ERRORS.inc(component=component, error=type(exc).__name__)
    try:
        from sqlalchemy import select

        from rls_api.db.models import ErrorEvent, utcnow

        with db.session() as s:
            row = s.execute(
                select(ErrorEvent).where(ErrorEvent.fingerprint == fp).with_for_update()
            ).scalar_one_or_none()
            now = utcnow()
            if row is None:
                s.add(
                    ErrorEvent(
                        fingerprint=fp,
                        component=component,
                        error_type=type(exc).__name__,
                        message=safe_message(exc),
                        frames=stack,
                        route=route,
                        count=1,
                        first_seen=now,
                        last_seen=now,
                        last_request_id=REQUEST_ID.get(),
                    )
                )
            else:
                row.count += 1
                row.last_seen = now
                row.last_request_id = REQUEST_ID.get()
                row.message = safe_message(exc)
    except Exception:
        logging.getLogger("rls.errors").exception("could not store error event")
    return fp


# --- HTTP middleware ----------------------------------------------------------------------------


MOUNT_PREFIXES = ("/api/v1",)


def route_template(request: Any) -> str:
    """The matched route's template (never the concrete path, which can contain ids)."""
    route = request.scope.get("route")
    path = getattr(route, "path", None)
    if not path:
        return "unmatched"
    actual = request.url.path
    for prefix in MOUNT_PREFIXES:  # routers included with a prefix report it separately
        if actual.startswith(prefix) and not str(path).startswith(prefix):
            return prefix + str(path)
    return str(path)


def install_http_observability(app: FastAPI, component: str, db: Any | None) -> None:
    """Request ids, access logs, latency metrics, and error capture for a FastAPI app."""
    from fastapi.responses import JSONResponse

    log = logging.getLogger(f"rls.{component}.access")

    @app.middleware("http")
    async def observe(request: Any, call_next: Callable[[Any], Any]) -> Any:
        incoming = request.headers.get("x-request-id", "")
        rid = incoming if re.fullmatch(r"[A-Za-z0-9-]{8,64}", incoming or "") else uuid.uuid4().hex
        token = REQUEST_ID.set(rid)
        start = time.perf_counter()
        status = 500
        try:
            try:
                response = await call_next(request)
                status = response.status_code
            except Exception as exc:
                route = route_template(request)
                fp = record_error(db, component, exc, route) if db is not None else "-"
                logging.getLogger(f"rls.{component}.errors").error(
                    "unhandled error", exc_info=exc, extra={"route": route, "fingerprint": fp}
                )
                response = JSONResponse(
                    {"error": "internal", "detail": "Internal error.", "request_id": rid},
                    status_code=500,
                )
            response.headers["X-Request-ID"] = rid
            return response
        finally:
            elapsed = time.perf_counter() - start
            route = route_template(request)
            HTTP_REQUESTS.inc(method=request.method, route=route, status=f"{status // 100}xx")
            HTTP_LATENCY.observe(elapsed, route=route)
            if route != "/metrics" and not route.endswith("/health"):
                log.info(
                    "request",
                    extra={
                        "route": route,
                        "method": request.method,
                        "status": status,
                        "duration_ms": round(elapsed * 1000, 1),
                    },
                )
            REQUEST_ID.reset(token)
