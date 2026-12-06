"""Health, dashboard summary, audit log and system settings."""

from __future__ import annotations

import csv
import io
from datetime import datetime, timedelta
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select, text

from rls_api import API_VERSION
from rls_api.context import DEFAULT_SYSTEM_SETTINGS
from rls_api.db import audit
from rls_api.db.models import (
    Annotation,
    AnnotationEvent,
    AuditRecord,
    Image,
    Job,
    Model,
    Prediction,
    SystemSetting,
    utcnow,
)
from rls_api.security.deps import Auth, Principal, client_ip, ctx, require
from rls_api.security.rbac import Perm

router = APIRouter(tags=["system"])
SETTING_RULES: dict[str, tuple[type, Any, Any]] = {
    "inference.default_mc_samples": (int, 2, 50),
    "inference.max_mc_samples": (int, 2, 50),
    "security.require_mfa_for_admins": (bool, None, None),
    "uploads.max_size_mib": (int, 1, 2048),
}


class SettingsBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    values: dict[str, Any]


@router.get("/health")
def health(request: Request) -> dict[str, Any]:
    c = ctx(request)
    try:
        with c.db.session() as s:
            s.execute(text("SELECT 1"))
        db_ok = True
    except Exception:  # health must never raise
        db_ok = False
    return {
        "status": "ok" if db_ok else "degraded",
        "database": db_ok,
        "api_version": API_VERSION,
        "research_only": True,
    }


def _latest_status_subquery() -> Any:
    return (
        select(AnnotationEvent.annotation_id, AnnotationEvent.status)
        .distinct(AnnotationEvent.annotation_id)
        .order_by(AnnotationEvent.annotation_id, AnnotationEvent.seq.desc())
        .subquery()
    )


@router.get("/dashboard")
def dashboard(p: Auth, request: Request) -> dict[str, Any]:
    c = ctx(request)
    day = utcnow() - timedelta(days=1)
    with c.db.session() as s:
        latest = _latest_status_subquery()
        status_counts: dict[str, int] = dict(
            s.execute(select(latest.c.status, func.count()).group_by(latest.c.status)).all()
        )
        my_drafts = s.execute(
            select(func.count())
            .select_from(Annotation)
            .join(latest, latest.c.annotation_id == Annotation.id)
            .where(Annotation.author_id == p.user_id, latest.c.status == "draft")
        ).scalar_one()
        active = s.execute(select(Model).where(Model.status == "active")).scalar_one_or_none()
        jobs = dict(
            s.execute(
                select(Job.status, func.count())
                .where(Job.status.in_(["queued", "running"]))
                .group_by(Job.status)
            ).all()
        )
        activity_q = select(AuditRecord).order_by(AuditRecord.seq.desc()).limit(10)
        if not p.can(Perm.AUDIT_READ):
            activity_q = activity_q.where(AuditRecord.actor_id == p.user_id)
        activity = [
            {
                "seq": r.seq,
                "ts": r.ts,
                "actor": r.actor_name,
                "action": r.action,
                "object_type": r.object_type,
                "object_id": r.object_id,
            }
            for r in s.execute(activity_q).scalars()
        ]
        recent_images = [
            {
                "image_id": i.id,
                "case_label": i.case_label,
                "created_at": i.created_at,
                "shape": [i.n_bscans, i.rows, i.cols],
            }
            for i in s.execute(select(Image).order_by(Image.created_at.desc()).limit(6)).scalars()
        ]
        return {
            "counts": {
                "images": s.execute(select(func.count()).select_from(Image)).scalar_one(),
                "predictions_24h": s.execute(
                    select(func.count()).select_from(Prediction).where(Prediction.created_at >= day)
                ).scalar_one(),
                "awaiting_review": status_counts.get("submitted", 0),
                "approved": status_counts.get("approved", 0),
                "my_drafts": my_drafts,
                "jobs_running": jobs.get("running", 0),
                "jobs_queued": jobs.get("queued", 0),
                "audit_records": s.execute(
                    select(func.count()).select_from(AuditRecord)
                ).scalar_one(),
            },
            "active_model": None
            if active is None
            else {
                "id": active.id,
                "version": active.version,
                "architecture": active.architecture,
                "dataset_version": active.dataset_version,
                "metrics": active.metrics,
                "status_changed_at": active.status_changed_at,
                "research_only": active.research_only,
            },
            "recent_images": recent_images,
            "activity": activity,
        }


# --- audit --------------------------------------------------------------------------------
def _audit_query(
    actor: str,
    action: str,
    object_type: str,
    object_id: str,
    since: datetime | None,
    until: datetime | None,
) -> Any:
    q = select(AuditRecord)
    if actor:
        q = q.where(AuditRecord.actor_name.ilike(f"%{actor}%"))
    if action:
        q = q.where(AuditRecord.action.ilike(f"{action}%"))
    if object_type:
        q = q.where(AuditRecord.object_type == object_type)
    if object_id:
        q = q.where(AuditRecord.object_id == object_id)
    if since:
        q = q.where(AuditRecord.ts >= since)
    if until:
        q = q.where(AuditRecord.ts <= until)
    return q


def audit_out(r: AuditRecord) -> dict[str, Any]:
    return {
        "seq": r.seq,
        "ts": r.ts,
        "actor_id": r.actor_id,
        "actor": r.actor_name,
        "action": r.action,
        "object_type": r.object_type,
        "object_id": r.object_id,
        "details": r.details,
        "ip": r.ip,
        "hash": r.hash,
        "prev_hash": r.prev_hash,
    }


@router.get("/audit")
def list_audit(
    request: Request,
    actor: str = Query(default="", max_length=64),
    action: str = Query(default="", max_length=64),
    object_type: str = Query(default="", max_length=32),
    object_id: str = Query(default="", max_length=80),
    since: datetime | None = None,
    until: datetime | None = None,
    before_seq: int | None = Query(default=None, ge=1),
    limit: int = Query(default=50, ge=1, le=500),
    _: Principal = require(Perm.AUDIT_READ),
) -> dict[str, Any]:
    with ctx(request).db.session() as s:
        q = _audit_query(actor, action, object_type, object_id, since, until)
        if before_seq:
            q = q.where(AuditRecord.seq < before_seq)
        rows = s.execute(q.order_by(AuditRecord.seq.desc()).limit(limit + 1)).scalars().all()
        items = [audit_out(r) for r in rows[:limit]]
        return {"items": items, "next_before_seq": items[-1]["seq"] if len(rows) > limit else None}


@router.get("/audit/verify")
def verify_audit(request: Request, _: Principal = require(Perm.AUDIT_READ)) -> dict[str, Any]:
    with ctx(request).db.session() as s:
        return audit.verify(s) | {"verified_at": utcnow()}


@router.get("/audit/export.csv")
def export_audit(
    request: Request,
    actor: str = Query(default="", max_length=64),
    action: str = Query(default="", max_length=64),
    object_type: str = Query(default="", max_length=32),
    since: datetime | None = None,
    until: datetime | None = None,
    p: Principal = require(Perm.AUDIT_READ),
) -> StreamingResponse:
    with ctx(request).db.session() as s:
        rows = (
            s.execute(
                _audit_query(actor, action, object_type, "", since, until)
                .order_by(AuditRecord.seq)
                .limit(50_000)
            )
            .scalars()
            .all()
        )
        audit.record(
            s, p.actor, "audit.exported", "audit", "-", {"rows": len(rows)}, client_ip(request)
        )
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(
            [
                "seq",
                "ts",
                "actor",
                "action",
                "object_type",
                "object_id",
                "details",
                "hash",
                "prev_hash",
            ]
        )
        for r in rows:
            writer.writerow(
                [
                    r.seq,
                    r.ts.isoformat(),
                    _csv_safe(r.actor_name),
                    r.action,
                    r.object_type,
                    _csv_safe(r.object_id),
                    _csv_safe(str(r.details)),
                    r.hash,
                    r.prev_hash,
                ]
            )
    return StreamingResponse(
        iter([buffer.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=rls-audit.csv"},
    )


def _csv_safe(value: str) -> str:
    """Neutralise spreadsheet formula injection."""
    return "'" + value if value[:1] in ("=", "+", "-", "@", "\t", "\r") else value


# --- system settings -------------------------------------------------------------------------
@router.get("/settings/system")
def get_settings(p: Auth, request: Request) -> dict[str, Any]:
    c = ctx(request)
    return {
        "values": c.all_system_settings(),
        "defaults": DEFAULT_SYSTEM_SETTINGS,
        "editable": p.can(Perm.SETTINGS_MANAGE),
        "server": {
            "session_idle_minutes": c.settings.session_idle_minutes,
            "session_absolute_hours": c.settings.session_absolute_hours,
            "max_failed_logins": c.settings.max_failed_logins,
            "lockout_minutes": c.settings.lockout_minutes,
            "device": c.settings.device,
        },
    }


@router.put("/settings/system")
def put_settings(
    body: SettingsBody, request: Request, p: Principal = require(Perm.SETTINGS_MANAGE)
) -> dict[str, Any]:
    c = ctx(request)
    clean: dict[str, Any] = {}
    for key, value in body.values.items():
        if key not in SETTING_RULES:
            raise HTTPException(422, f"unknown setting {key}")
        kind, lo, hi = SETTING_RULES[key]
        if kind is bool and not isinstance(value, bool):
            raise HTTPException(422, f"{key} must be true or false")
        if kind is int and (
            isinstance(value, bool) or not isinstance(value, int) or not lo <= value <= hi
        ):
            raise HTTPException(422, f"{key} must be an integer in {lo}..{hi}")
        clean[key] = value
    merged = c.all_system_settings() | clean
    if merged["inference.default_mc_samples"] > merged["inference.max_mc_samples"]:
        raise HTTPException(422, "default MC samples cannot exceed the maximum")
    with c.db.session() as s:
        for key, value in clean.items():
            row = s.get(SystemSetting, key)
            if row is None:
                s.add(SystemSetting(key=key, value={"v": value}, updated_by=p.user_id))
            else:
                row.value, row.updated_by, row.updated_at = {"v": value}, p.user_id, utcnow()
        audit.record(
            s, p.actor, "settings.updated", "settings", "system", clean, client_ip(request)
        )
    return c.all_system_settings()


# --- operations (ADR-0021) ----------------------------------------------------------------------
@router.get("/system/operations")
def operations(request: Request, _: Principal = require(Perm.JOB_READ)) -> dict[str, Any]:
    """Deployment health in one place: champion, inference, worker, GPU, jobs, errors, backups."""
    import json as _json
    import urllib.request

    from rls_api.db.migrate import current
    from rls_api.db.models import ErrorEvent, Job, Model
    from rls_api.services import model_lifecycle as lifecycle
    from rls_api.services.inference_backend import NotDeployableError, check_deployable
    from rls_api.services.jobs import HEARTBEAT_KEY, gpu_status

    c = ctx(request)
    out: dict[str, Any] = {"api_version": API_VERSION}
    with c.db.session() as s:
        champ = lifecycle.champion(s)
        champion: dict[str, Any] | None = None
        if champ is not None:
            try:
                check_deployable(s, champ.id, champ.weights_sha256)
                deployable, reason = True, None
            except NotDeployableError as exc:
                deployable, reason = False, str(exc)
            champion = {
                "id": champ.id,
                "version": champ.version,
                "since": champ.status_changed_at,
                "deployable": deployable,
                "reason": reason,
                "legacy": lifecycle.is_legacy(s, champ.id),
            }
        out["champion"] = champion
        out["models"] = dict(
            s.execute(select(Model.status, func.count()).group_by(Model.status)).all()
        )
        out["jobs"] = dict(s.execute(select(Job.status, func.count()).group_by(Job.status)).all())
        hb = s.get(SystemSetting, HEARTBEAT_KEY)
        out["worker"] = hb.value.get("v") if hb else None
        errors = (
            s.execute(select(ErrorEvent).order_by(ErrorEvent.last_seen.desc()).limit(20))
            .scalars()
            .all()
        )
        out["errors"] = [
            {
                "fingerprint": e.fingerprint,
                "component": e.component,
                "error_type": e.error_type,
                "message": e.message,
                "route": e.route,
                "count": e.count,
                "first_seen": e.first_seen,
                "last_seen": e.last_seen,
                "last_request_id": e.last_request_id,
                "frames": e.frames[-6:],
            }
            for e in errors
        ]
        last_backup = s.execute(
            select(AuditRecord.ts, AuditRecord.object_id)
            .where(AuditRecord.action == "backup.created")
            .order_by(AuditRecord.seq.desc())
            .limit(1)
        ).first()
        out["last_backup"] = {"at": last_backup[0], "name": last_backup[1]} if last_backup else None
    out["database_revision"] = current(c.db.engine)
    out["encryption_at_rest"] = c.store.encrypted
    out["tls"] = c.settings.tls or (c.settings.behind_proxy and c.settings.cookie_secure)
    if c.settings.inference_url:
        inference: dict[str, Any] = {"mode": "service", "url": c.settings.inference_url}
        try:
            with urllib.request.urlopen(  # noqa: S310 - internal URL from settings
                f"{c.settings.inference_url.rstrip('/')}/health", timeout=3
            ) as resp:
                inference["health"] = _json.loads(resp.read())
        except (OSError, ValueError) as exc:
            inference["health"] = {"status": "unreachable", "detail": str(exc)[:120]}
        out["inference"] = inference
        out["gpu"] = None  # the GPU belongs to the inference host (see Grafana)
    else:
        out["inference"] = {"mode": "in-process"}
        out["gpu"] = gpu_status()
    return out
