"""Metrics exposition, log format and error grouping (ADR-0021)."""

from __future__ import annotations

import json
import logging

from rls_api.observability import (
    Counter,
    Gauge,
    Histogram,
    JsonFormatter,
    fingerprint,
    frames,
    scrub,
)


def test_prometheus_text_format() -> None:
    c = Counter("t_total", "help")
    c.inc(method="GET", route='/a/"b"')
    c.inc(2, method="GET", route='/a/"b"')
    assert c.render()[-1] == 't_total{method="GET",route="/a/\\"b\\""} 3.0'
    g = Gauge("t_gauge", "help")
    g.set(5, metric="x")
    assert g.render()[2] == 't_gauge{metric="x"} 5.0'
    h = Histogram("t_seconds", "help", (0.1, 1.0))
    for v in (0.05, 0.5, 5.0):
        h.observe(v, route="/r")
    lines = h.render()
    assert 't_seconds_bucket{route="/r",le="0.1"} 1.0' in lines
    assert 't_seconds_bucket{route="/r",le="1.0"} 2.0' in lines
    assert 't_seconds_bucket{route="/r",le="+Inf"} 3.0' in lines
    assert 't_seconds_count{route="/r"} 3.0' in lines


def test_error_messages_are_scrubbed_and_fingerprints_stable() -> None:
    msg = scrub("no image for subject 1234567 at 'C:/Users/someone/Desktop/patient-file.nrrd'")
    assert "1234567" not in msg and "patient-file" not in msg
    a = fingerprint("ValueError", ["rls_api/routers/x.py:10:f", "rls_api/services/y.py:20:g"])
    b = fingerprint("ValueError", ["rls_api/routers/x.py:10:f", "rls_api/services/y.py:20:g"])
    c = fingerprint("KeyError", ["rls_api/routers/x.py:10:f", "rls_api/services/y.py:20:g"])
    assert a == b != c and len(a) == 16


def test_tracebacks_keep_only_code_locations() -> None:
    def inner(secret_value: str) -> None:
        raise RuntimeError("boom")

    try:
        inner("SUBJ-0042 personal value")
    except RuntimeError as exc:
        stack = frames(exc.__traceback__)
    assert stack and all(s.count(":") >= 2 for s in stack)
    assert not any("SUBJ-0042" in s for s in stack)


def test_json_log_lines_carry_no_free_text_fields_beyond_the_message() -> None:
    record = logging.LogRecord("rls.test", logging.INFO, __file__, 1, "request", None, None)
    record.route = "/api/v1/images/{image_id}"
    record.status = 200
    entry = json.loads(JsonFormatter("api").format(record))
    assert entry["component"] == "api" and entry["route"] == "/api/v1/images/{image_id}"
    assert set(entry) <= {
        "ts",
        "level",
        "component",
        "logger",
        "msg",
        "request_id",
        "route",
        "method",
        "status",
        "duration_ms",
        "user_id",
        "fingerprint",
    }


def test_database_errors_are_stored_without_row_values() -> None:
    """Review M3: ``DETAIL: Key (pseudonym)=(SUBJ-123)`` must not reach error_events."""
    from sqlalchemy.exc import IntegrityError

    from rls_api.observability import safe_message

    exc = IntegrityError(
        "INSERT ...", {"p": "SUBJ-0001"}, Exception("DETAIL: Key (pseudonym)=(SUBJ-0001)")
    )
    msg = safe_message(exc)
    assert "SUBJ-0001" not in msg and msg.startswith("IntegrityError")
    assert safe_message(ValueError("bad 1234567 'a long quoted value here'")) == "bad # '…'"


def test_rate_limiter_drops_idle_keys_when_it_grows() -> None:
    """Review L1: a flood of distinct keys must not grow memory without bound."""
    from rls_api.security.ratelimit import RateLimiter

    lim = RateLimiter(limit=5, window_seconds=0.0)
    for i in range(50_002):
        lim.hit(f"k{i}")
    assert len(lim._hits) < 50_002
