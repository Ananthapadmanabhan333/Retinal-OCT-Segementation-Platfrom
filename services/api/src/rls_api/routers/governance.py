"""Champion-challenger governance (ADR-0020): learning runs, gates, comparison, approval.

Learning and gate runs are GPU jobs executed by the worker. They register candidates and
store gate reports; they never approve or activate. Approval is a separate person's decision
(``model:approve``); activation and rollback are in the catalog router (``model:manage``).
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from rls_api.db import audit
from rls_api.db.models import GateReport, Job, Model, User, new_id
from rls_api.routers.catalog import model_out
from rls_api.routers.jobs import job_out
from rls_api.security.deps import Principal, client_ip, ctx, require
from rls_api.security.rbac import Perm
from rls_api.services import model_lifecycle as lifecycle

router = APIRouter(tags=["governance"])


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class LearningRunCreate(Strict):
    method: Literal["full", "finetune", "replay"]
    seed: int = Field(default=0, ge=0, le=2**31 - 1)
    note: str = Field(default="", max_length=500)


class Decision(Strict):
    statement: str = Field(min_length=10, max_length=2000)
    acknowledge_policy: bool = False


def _names(s: Any, ids: set[str | None]) -> dict[str, str]:
    ids.discard(None)
    if not ids:
        return {}
    rows = s.execute(select(User.id, User.username).where(User.id.in_(ids))).all()
    return {r[0]: r[1] for r in rows}


def gate_out(g: GateReport, full: bool = False) -> dict[str, Any]:
    out = {
        "id": g.id,
        "model_id": g.model_id,
        "champion_id": g.champion_id,
        "job_id": g.job_id,
        "passed": g.passed,
        "policy_version": g.policy_version,
        "policy_status": g.policy_status,
        "policy_hash": g.policy_hash,
        "gate_set_uses": g.gate_set_uses,
        "created_at": g.created_at,
        "gates": [
            {k: x[k] for k in ("key", "title", "passed", "evaluable", "detail")}
            for x in g.report.get("gates", [])
        ],
        "summary": g.report.get("summary"),
        "policy_note": (g.report.get("policy") or {}).get("status_note", ""),
    }
    if full:
        out["report"] = g.report
    return out


@router.post("/learning-runs", status_code=201)
def start_learning_run(
    body: LearningRunCreate, request: Request, p: Principal = require(Perm.LEARNING_MANAGE)
) -> dict[str, Any]:
    """Snapshot the learning queue and queue a job that trains ONE candidate."""
    c = ctx(request)
    with c.db.session() as s:
        current = lifecycle.champion(s)
        if current is None:
            raise HTTPException(409, "no active model: a learning run starts from the champion")
        entries = lifecycle.queued_entries(s)
        if not entries:
            raise HTTPException(409, "the learning queue has no queued entries")
        snapshot_id = new_id("snap")
        job = Job(
            kind="learn",
            params={
                "method": body.method,
                "seed": body.seed,
                "note": body.note,
                "champion_id": current.id,
                "champion_version": current.version,
                "snapshot_id": snapshot_id,
                "entry_ids": [e.id for e in entries],
            },
            created_by=p.user_id,
            message="queued",
        )
        s.add(job)
        s.flush()
        audit.record(
            s,
            p.actor,
            "learning_run.requested",
            "job",
            job.id,
            {
                "method": body.method,
                "champion_id": current.id,
                "snapshot_id": snapshot_id,
                "entries": len(entries),
            },
            client_ip(request),
        )
        return job_out(job, p.username)


@router.post("/models/{model_id}/gates", status_code=201)
def run_gates(
    model_id: str, request: Request, p: Principal = require(Perm.MODEL_MANAGE)
) -> dict[str, Any]:
    """Queue a gate run of this model (challenger) against the current champion."""
    c = ctx(request)
    with c.db.session() as s:
        m = s.get(Model, model_id)
        if m is None:
            raise HTTPException(404, "model not found")
        current = lifecycle.champion(s)
        if current is None:
            raise HTTPException(409, "no active model to compare against")
        if current.id == m.id:
            raise HTTPException(409, "the champion cannot be gated against itself")
        if m.status not in lifecycle.CANDIDATE_STATES:
            raise HTTPException(409, f"a model that is {m.status} is not a challenger")
        job = Job(
            kind="gates",
            params={
                "model_id": m.id,
                "model_version": m.version,
                "champion_id": current.id,
                "champion_version": current.version,
            },
            created_by=p.user_id,
            message="queued",
        )
        s.add(job)
        s.flush()
        audit.record(
            s,
            p.actor,
            "gates.requested",
            "model",
            m.id,
            {"job_id": job.id, "champion_id": current.id},
            client_ip(request),
        )
        return job_out(job, p.username)


@router.get("/models/{model_id}/lifecycle")
def model_lifecycle(
    model_id: str, request: Request, p: Principal = require(Perm.MODEL_READ)
) -> dict[str, Any]:
    """Model, lineage, events, gate reports and what still blocks approval or activation."""
    with ctx(request).db.session() as s:
        m = s.get(Model, model_id)
        if m is None:
            raise HTTPException(404, "model not found")
        events = lifecycle.events(s, m.id)
        reports = (
            s.execute(
                select(GateReport)
                .where(GateReport.model_id == m.id)
                .order_by(GateReport.created_at.desc())
            )
            .scalars()
            .all()
        )
        current = lifecycle.champion(s)
        parent = s.get(Model, m.parent_model_id) if m.parent_model_id else None
        names = _names(s, {e.actor_id for e in events} | {m.registered_by})
        requester = lifecycle.requester_of(s, m)
        blockers: list[str] = []
        latest = lifecycle.latest_gate_report(s, m.id, current.id) if current else None
        if m.status in ("active", "superseded", "retired", "rejected", "approved"):
            blockers.append(f"the model is {m.status}")
        elif current is not None and current.id != m.id:
            if latest is None:
                blockers.append("no gate report against the current champion")
            elif not latest.passed:
                blockers.append("the latest gate report against the champion did not pass")
        if p.user_id in (m.registered_by, requester):
            blockers.append("you registered this model or requested its training")
        return {
            "model": model_out(m, names.get(m.registered_by)),
            "lineage": m.lineage or {},
            "parent": model_out(parent) if parent else None,
            "champion": model_out(current) if current else None,
            "is_champion": current is not None and current.id == m.id,
            "events": [
                {
                    "seq": e.seq,
                    "event": e.event,
                    "status": e.status,
                    "actor": names.get(e.actor_id or "", e.actor_name),
                    "statement": e.statement,
                    "details": e.details,
                    "at": e.created_at,
                }
                for e in events
            ],
            "gate_reports": [gate_out(g) for g in reports],
            "latest_against_champion": gate_out(latest) if latest else None,
            "approval_blockers": blockers,
            "was_active": lifecycle.was_active(s, m.id),
            "requested_by": names.get(requester or "") if requester else None,
        }


@router.get("/gate-reports/{report_id}")
def gate_report(
    report_id: str, request: Request, _: Principal = require(Perm.MODEL_READ)
) -> dict[str, Any]:
    with ctx(request).db.session() as s:
        g = s.get(GateReport, report_id)
        if g is None:
            raise HTTPException(404, "gate report not found")
        return gate_out(g, full=True)


def _decide(
    model_id: str, body: Decision, request: Request, p: Principal, approve: bool
) -> dict[str, Any]:
    c = ctx(request)
    with c.db.session() as s:
        q = select(Model).where(Model.id == model_id).with_for_update()
        m = s.execute(q).scalar_one_or_none()
        if m is None:
            raise HTTPException(404, "model not found")
        try:
            ev = (
                lifecycle.approve(s, m, p.actor, body.statement, body.acknowledge_policy)
                if approve
                else lifecycle.reject(s, m, p.actor, body.statement)
            )
        except lifecycle.LifecycleError as exc:
            raise HTTPException(exc.status, str(exc)) from exc
        audit.record(
            s,
            p.actor,
            "model.approved" if approve else "model.rejected",
            "model",
            m.id,
            {"version": m.version, "statement": body.statement, **ev.details},
            client_ip(request),
        )
        return model_out(m)


@router.post("/models/{model_id}/approve")
def approve_model(
    model_id: str, body: Decision, request: Request, p: Principal = require(Perm.MODEL_APPROVE)
) -> dict[str, Any]:
    """Second-person approval. Requires passed gates against the current champion."""
    return _decide(model_id, body, request, p, approve=True)


@router.post("/models/{model_id}/reject")
def reject_model(
    model_id: str, body: Decision, request: Request, p: Principal = require(Perm.MODEL_APPROVE)
) -> dict[str, Any]:
    return _decide(model_id, body, request, p, approve=False)
