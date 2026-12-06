"""Human-in-the-loop annotation (ADR-0019): history, comparison, quality, review regions,
ground truth and the learning queue."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session as OrmSession

from rls_api.db import audit
from rls_api.db.locks import lock_record
from rls_api.db.models import (
    Annotation,
    AnnotationEvent,
    Image,
    LearningQueueEntry,
    LearningQueueEvent,
    Model,
    Prediction,
    User,
)
from rls_api.routers.images import get_image
from rls_api.routers.predictions import annotation_out
from rls_api.security.deps import Principal, client_ip, ctx, require
from rls_api.security.rbac import Perm
from rls_api.services import annotation_qc
from rls_api.services.annotations import (
    ground_truth_id,
    lineage,
    queue_status,
    status_of,
    subject_of,
)

router = APIRouter(tags=["annotation workflow"])
GROUND_TRUTH_RULE = (
    "Ground truth is the most recently approved version of an image. Drafts, submitted "
    "versions and versions with requested changes are never ground truth."
)


class WithdrawBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    reason: str = Field(min_length=10, max_length=1000)


def _annotation(s: OrmSession, aid: str) -> Annotation:
    a = s.get(Annotation, aid)
    if a is None:
        raise HTTPException(404, "annotation not found")
    return a


def _n_bands(s: OrmSession, a: Annotation) -> int:
    root_id = a.root_prediction_id or a.parent_prediction_id
    pred = s.get(Prediction, root_id) if root_id else None
    model = s.get(Model, pred.model_id) if pred else None
    return len(model.label_mapping) if model else int(a.summary.get("n_bands", 6))


def _root_id(s: OrmSession, a: Annotation) -> str | None:
    chain = lineage(s, a)
    return chain[0].root_prediction_id or chain[0].parent_prediction_id


# --- history ----------------------------------------------------------------------------------
@router.get("/annotations/{aid}/history")
def history(aid: str, request: Request, _: Principal = require(Perm.IMAGE_READ)) -> dict[str, Any]:
    """Revision history: original prediction, every ancestor version, later versions."""
    with ctx(request).db.session() as s:
        a = _annotation(s, aid)
        chain = lineage(s, a)
        root_id = chain[0].root_prediction_id or chain[0].parent_prediction_id
        root = s.get(Prediction, root_id) if root_id else None
        children = (
            s.execute(
                select(Annotation)
                .where(Annotation.parent_annotation_id == aid)
                .order_by(Annotation.created_at)
            )
            .scalars()
            .all()
        )
        return {
            "annotation_id": aid,
            "original_prediction": None
            if root is None
            else {
                "prediction_id": root.id,
                "model_version": root.model_version,
                "created_at": root.created_at,
                "n_samples": root.n_samples,
                "labels_blob": root.labels_blob,
            },
            "revisions": [annotation_out(s, x) | {"is_selected": x.id == aid} for x in chain],
            "later_revisions": [annotation_out(s, x) for x in children],
            "ground_truth_annotation_id": ground_truth_id(s, a.image_id),
            "ground_truth_rule": GROUND_TRUTH_RULE,
        }


# --- comparison and quality -------------------------------------------------------------------
@router.get("/annotations/{aid}/comparison")
def comparison(
    aid: str,
    request: Request,
    against: str = Query(default="original", pattern="^(original|parent)$"),
    _: Principal = require(Perm.IMAGE_READ),
) -> dict[str, Any]:
    """Compare a version with the original prediction or with its direct parent."""
    c = ctx(request)
    with c.db.session() as s:
        a = _annotation(s, aid)
        n_bands = _n_bands(s, a)
        if against == "parent" and a.parent_annotation_id:
            parent = _annotation(s, a.parent_annotation_id)
            base_blob, base = parent.labels_blob, {"kind": "annotation", "id": parent.id}
        else:
            root_id = _root_id(s, a)
            pred = s.get(Prediction, root_id) if root_id else None
            if pred is None:
                raise HTTPException(409, "this version has no original prediction to compare with")
            base_blob, base = pred.labels_blob, {"kind": "prediction", "id": pred.id}
        labels_blob = a.labels_blob
    result = annotation_qc.compare(
        c.array(base_blob, "nrrd"), c.array(labels_blob, "nrrd"), n_bands
    )
    return {"annotation_id": aid, "against": base, **result}


@router.get("/annotations/{aid}/quality")
def quality(aid: str, request: Request, _: Principal = require(Perm.IMAGE_READ)) -> dict[str, Any]:
    c = ctx(request)
    with c.db.session() as s:
        a = _annotation(s, aid)
        stored, n_bands, blob = a.quality, _n_bands(s, a), a.labels_blob
    if stored is not None:
        return stored | {"stored": True}
    report = annotation_qc.quality_report(
        c.array(blob, "nrrd"), n_bands, list(range(1, n_bands - 1))
    )
    return report | {
        "stored": False,
        "note": "computed now: this version predates stored quality reports",
    }


@router.get("/annotations/{aid}/boundaries")
def boundaries(
    aid: str, request: Request, _: Principal = require(Perm.IMAGE_READ)
) -> dict[str, Any]:
    c = ctx(request)
    with c.db.session() as s:
        a = _annotation(s, aid)
        blob, labels_blob, n_bands = a.boundaries_blob, a.labels_blob, _n_bands(s, a)
        root_id = _root_id(s, a)
        pred = s.get(Prediction, root_id) if root_id else None
        model = s.get(Model, pred.model_id) if pred else None
        mapping = dict(model.label_mapping) if model else {}
    if blob:
        return dict(json.loads(c.store.read_bytes(blob).decode("utf-8")))
    return annotation_qc.boundaries_json(c.array(labels_blob, "nrrd"), n_bands, mapping)


@router.get("/predictions/{pid}/review-regions")
def review_regions(
    pid: str,
    request: Request,
    top: int = Query(default=10, ge=1, le=50),
    segment: int = Query(default=16, ge=4, le=128),
    kind: str = Query(default="entropy", pattern="^(entropy|mutual_information)$"),
    _: Principal = require(Perm.IMAGE_READ),
) -> dict[str, Any]:
    """Regions to review: rule-based anatomical findings plus an uncertainty ranking (ADR-0019)."""
    c = ctx(request)
    with c.db.session() as s:
        pred = s.get(Prediction, pid)
        if pred is None:
            raise HTTPException(404, "prediction not found")
        model = s.get(Model, pred.model_id)
        n_bands = len(model.label_mapping) if model else 6
        labels_blob, unc_blob = (
            pred.labels_blob,
            pred.entropy_blob if kind == "entropy" else pred.mi_blob,
        )
    out = annotation_qc.review_regions(
        c.array(labels_blob, "nrrd"),
        c.array(unc_blob, "nrrd"),
        n_bands,
        list(range(1, n_bands - 1)),
        segment=segment,
        top=top,
    )
    return {"prediction_id": pid, "uncertainty_kind": kind, **out}


# --- ground truth -----------------------------------------------------------------------------
@router.get("/images/{image_id}/ground-truth")
def ground_truth(
    image_id: str, request: Request, _: Principal = require(Perm.IMAGE_READ)
) -> dict[str, Any]:
    with ctx(request).db.session() as s:
        get_image(s, image_id)
        gt = ground_truth_id(s, image_id)
        return {
            "image_id": image_id,
            "rule": GROUND_TRUTH_RULE,
            "annotation": annotation_out(s, _annotation(s, gt)) if gt else None,
        }


# --- learning queue ---------------------------------------------------------------------------
def _entry_out(s: OrmSession, e: LearningQueueEntry) -> dict[str, Any]:
    events = (
        s.execute(
            select(LearningQueueEvent)
            .where(LearningQueueEvent.entry_id == e.id)
            .order_by(LearningQueueEvent.seq)
        )
        .scalars()
        .all()
    )
    a = s.get(Annotation, e.annotation_id)
    img = s.get(Image, e.image_id)
    author = s.get(User, a.author_id) if a else None
    return {
        "id": e.id,
        "annotation_id": e.annotation_id,
        "image_id": e.image_id,
        "case_label": img.case_label if img else None,
        "eligible": e.eligible,
        "reasons": list(e.reasons),
        "provenance": e.provenance,
        "criteria_version": e.criteria_version,
        "created_at": e.created_at,
        "status": events[-1].status if events else "ineligible",
        "author": author.username if author else None,
        "annotation_status": status_of(s, e.annotation_id),
        "events": [
            {"status": ev.status, "actor": ev.actor_name, "reason": ev.reason, "at": ev.created_at}
            for ev in events
        ],
    }


@router.get("/learning-queue")
def learning_queue(
    request: Request,
    status: str = Query(default="", pattern="^(|queued|ineligible|superseded|withdrawn)$"),
    _: Principal = require(Perm.LEARNING_READ),
) -> dict[str, Any]:
    with ctx(request).db.session() as s:
        entries = (
            s.execute(select(LearningQueueEntry).order_by(LearningQueueEntry.created_at.desc()))
            .scalars()
            .all()
        )
        items = [_entry_out(s, e) for e in entries]
        counts: dict[str, int] = {}
        for item in items:
            counts[item["status"]] = counts.get(item["status"], 0) + 1
        return {
            "items": [i for i in items if not status or i["status"] == status],
            "counts": counts,
            "criteria": [
                "approved by a reviewer other than the author",
                "no blocking quality issues",
                "quality warnings acknowledged at submission",
                "the image has a patient pseudonym",
                "the version is the image's current ground truth",
            ],
        }


@router.post("/learning-queue/{entry_id}/withdraw")
def withdraw(
    entry_id: str,
    body: WithdrawBody,
    request: Request,
    p: Principal = require(Perm.LEARNING_MANAGE),
) -> dict[str, Any]:
    with ctx(request).db.session() as s:
        lock_record(s, "learning_queue_entry", entry_id)  # append-only table: no row lock
        e = s.get(LearningQueueEntry, entry_id)
        if e is None:
            raise HTTPException(404, "queue entry not found")
        if queue_status(s, e.id) != "queued":
            raise HTTPException(409, f"entry is {queue_status(s, e.id)}, not queued")
        s.add(
            LearningQueueEvent(
                entry_id=e.id,
                status="withdrawn",
                actor_id=p.user_id,
                actor_name=p.username,
                reason=body.reason,
            )
        )
        audit.record(
            s,
            p.actor,
            "learning_queue.withdrawn",
            "learning_queue_entry",
            e.id,
            {"annotation_id": e.annotation_id, "reason": body.reason[:200]},
            client_ip(request),
        )
        s.flush()
        return _entry_out(s, e)


@router.get("/learning-queue/manifest")
def manifest(request: Request, p: Principal = require(Perm.LEARNING_READ)) -> dict[str, Any]:
    """Queued, approved versions for a future learning run (ADR-0019, ADR-0020)."""
    with ctx(request).db.session() as s:
        entries = (
            s.execute(select(LearningQueueEntry).order_by(LearningQueueEntry.created_at))
            .scalars()
            .all()
        )
        rows = []
        for e in entries:
            if queue_status(s, e.id) != "queued" or status_of(s, e.annotation_id) != "approved":
                continue  # defensive: only approved versions can ever leave in a manifest
            rows.append(
                {
                    "entry_id": e.id,
                    "annotation_id": e.annotation_id,
                    "image_id": e.image_id,
                    "subject_pseudonym": subject_of(s, e.image_id),
                    **e.provenance,
                }
            )
        audit.record(
            s,
            p.actor,
            "learning_queue.manifest_exported",
            "learning_queue",
            "-",
            {"entries": len(rows)},
            client_ip(request),
        )
        return {
            "criteria_version": "learning-v1",
            "label_encoding": "value = band + 1; 0 = unlabelled",
            "entries": rows,
            "note": (
                "Approved, quality-checked versions only. Research use; commercial use not assumed."
            ),
        }


@router.get("/annotations/{aid}/events")
def events(
    aid: str, request: Request, _: Principal = require(Perm.IMAGE_READ)
) -> list[dict[str, Any]]:
    with ctx(request).db.session() as s:
        _annotation(s, aid)
        rows = s.execute(
            select(AnnotationEvent, User.username)
            .join(User, User.id == AnnotationEvent.actor_id)
            .where(AnnotationEvent.annotation_id == aid)
            .order_by(AnnotationEvent.seq)
        ).all()
        return [
            {
                "status": e.status,
                "actor": u,
                "statement": e.statement,
                "details": e.details,
                "at": e.created_at,
            }
            for e, u in rows
        ]
