"""Dataset versions and the model registry (hash-verified checkpoints, one active model)."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as OrmSession

from retinaseg.models.checkpoint import CheckpointManifest
from retinaseg.provenance.hashing import sha256_file
from rls_api.db import audit
from rls_api.db.models import Dataset, Model, Prediction, User
from rls_api.security.deps import Principal, client_ip, ctx, require
from rls_api.security.rbac import Perm
from rls_api.services import model_lifecycle as lifecycle

router = APIRouter(tags=["catalog"])


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class RegisterPath(Strict):
    path: str = Field(min_length=3, max_length=400)
    notes: str = Field(default="", max_length=2000)


class StatusChange(Strict):
    statement: str = Field(min_length=10, max_length=2000)


def _inside(base: Path, relative: str) -> Path:
    """Resolve ``relative`` under ``base``; refuse traversal outside it."""
    target = (base / relative).resolve()
    if not target.is_relative_to(base.resolve()) or not target.is_file():
        raise HTTPException(422, f"'{relative}' is not a file inside {base.name}/")
    return target


# --- datasets ---------------------------------------------------------------------------------
def dataset_summary(index_path: Path, splits_root: Path) -> dict[str, Any]:
    index = json.loads(index_path.read_text(encoding="utf-8"))
    images = index.get("images", [])
    annotations = index.get("annotations", [])
    volumes = {i.get("volume_id") for i in images}
    groups = Counter(i.get("diagnosis_group") for i in images)
    splits = []
    split_dir = splits_root / index.get("dataset", "") / index_path.parent.name
    for manifest in sorted(split_dir.glob("*/manifest.json")):
        m = json.loads(manifest.read_text(encoding="utf-8"))
        splits.append(
            {
                "split_id": manifest.parent.name,
                "counts": m.get("counts"),
                "unit": m.get("unit"),
                "research_only": m.get("research_only"),
            }
        )
    return {
        "dataset": index.get("dataset"),
        "ontology_version": index.get("ontology_version"),
        "label_mapping": index.get("label_mapping"),
        "sources": index.get("sources", []),
        "n_bscans": len(images),
        "n_volumes": len(volumes),
        "n_subjects": len({i.get("subject_id") for i in images}),
        "diagnosis_groups": dict(groups),
        "devices": sorted({str(i.get("device")) for i in images}),
        "n_annotations": len(annotations),
        "n_annotations_excluded": sum(1 for a in annotations if a.get("exclusion_reason")),
        "research_only": any(i.get("research_only") for i in images),
        "splits": splits,
        "notes": index.get("notes", []),
    }


def dataset_out(d: Dataset, registrar: str | None = None) -> dict[str, Any]:
    return {
        "id": d.id,
        "version": d.version,
        "name": d.name,
        "index_path": d.index_path,
        "index_sha256": d.index_sha256,
        "summary": d.summary,
        "research_only": d.research_only,
        "status": d.status,
        "notes": d.notes,
        "registered_at": d.registered_at,
        "registered_by": registrar or d.registered_by,
    }


@router.get("/datasets")
def list_datasets(
    request: Request, _: Principal = require(Perm.DATASET_READ)
) -> list[dict[str, Any]]:
    with ctx(request).db.session() as s:
        rows = s.execute(
            select(Dataset, User.username)
            .join(User, User.id == Dataset.registered_by)
            .order_by(Dataset.registered_at.desc())
        ).all()
        return [dataset_out(d, u) for d, u in rows]


@router.get("/datasets/candidates")
def dataset_candidates(
    request: Request, _: Principal = require(Perm.DATASET_MANAGE)
) -> list[dict[str, Any]]:
    c = ctx(request)
    with c.db.session() as s:
        known = set(s.execute(select(Dataset.index_path)).scalars())
    out = []
    for path in sorted(c.settings.processed_dir.glob("*/*/index.json")):
        rel = path.relative_to(c.settings.processed_dir).as_posix()
        out.append(
            {
                "path": rel,
                "version": f"{path.parent.parent.name}@{path.parent.name}",
                "registered": rel in known,
            }
        )
    return out


@router.post("/datasets", status_code=201)
def register_dataset(
    body: RegisterPath, request: Request, p: Principal = require(Perm.DATASET_MANAGE)
) -> dict[str, Any]:
    c = ctx(request)
    path = _inside(c.settings.processed_dir, body.path)
    if path.name != "index.json":
        raise HTTPException(422, "register a dataset by its index.json")
    rel = path.relative_to(c.settings.processed_dir.resolve()).as_posix()
    summary = dataset_summary(path, c.settings.repo_root / "data" / "splits")
    version = f"{summary['dataset']}@{path.parent.name}"
    with c.db.session() as s:
        if s.execute(select(Dataset).where(Dataset.version == version)).first():
            raise HTTPException(409, f"{version} is already registered")
        d = Dataset(
            version=version,
            name=str(summary["dataset"]),
            index_path=rel,
            index_sha256=sha256_file(path),
            summary=summary,
            research_only=bool(summary["research_only"]),
            notes=body.notes,
            registered_by=p.user_id,
        )
        s.add(d)
        s.flush()
        audit.record(
            s,
            p.actor,
            "dataset.registered",
            "dataset",
            d.id,
            {"version": version, "index_sha256": d.index_sha256},
            client_ip(request),
        )
        return dataset_out(d, p.username)


@router.get("/datasets/{dataset_id}")
def get_dataset(
    dataset_id: str, request: Request, _: Principal = require(Perm.DATASET_READ)
) -> dict[str, Any]:
    c = ctx(request)
    with c.db.session() as s:
        d = s.get(Dataset, dataset_id)
        if d is None:
            raise HTTPException(404, "dataset not found")
        current = c.settings.processed_dir / d.index_path
        integrity = (
            "missing"
            if not current.is_file()
            else ("verified" if sha256_file(current) == d.index_sha256 else "changed")
        )
        return dataset_out(d) | {"integrity": integrity}


# --- models ------------------------------------------------------------------------------------
def model_out(
    m: Model, registrar: str | None = None, n_predictions: int | None = None
) -> dict[str, Any]:
    return {
        "id": m.id,
        "version": m.version,
        "architecture": m.architecture,
        "weights_sha256": m.weights_sha256,
        "manifest_path": m.manifest_path,
        "run_name": m.run_name,
        "dataset_version": m.dataset_version,
        "split_id": m.split_id,
        "ontology_version": m.ontology_version,
        "label_mapping": m.label_mapping,
        "metrics": m.metrics,
        "epoch": m.epoch,
        "dropout": m.dropout,
        "research_only": m.research_only,
        "status": m.status,
        "notes": m.notes,
        "registered_at": m.registered_at,
        "registered_by": registrar or m.registered_by,
        "status_changed_at": m.status_changed_at,
        "predictions": n_predictions,
        "parent_model_id": m.parent_model_id,
        "method": (m.lineage or {}).get("method"),
        "simulated": bool((m.lineage or {}).get("simulated")),
    }


@router.get("/models")
def list_models(request: Request, _: Principal = require(Perm.MODEL_READ)) -> list[dict[str, Any]]:
    from sqlalchemy import func

    with ctx(request).db.session() as s:
        counts = dict(
            s.execute(select(Prediction.model_id, func.count()).group_by(Prediction.model_id)).all()
        )
        rows = s.execute(
            select(Model, User.username)
            .join(User, User.id == Model.registered_by)
            .order_by(Model.registered_at.desc())
        ).all()
        return [model_out(m, u, counts.get(m.id, 0)) for m, u in rows]


@router.get("/models/active")
def get_active(request: Request, _: Principal = require(Perm.MODEL_READ)) -> dict[str, Any] | None:
    with ctx(request).db.session() as s:
        m = s.execute(select(Model).where(Model.status == "active")).scalar_one_or_none()
        return model_out(m) if m else None


@router.get("/models/candidates")
def model_candidates(
    request: Request, _: Principal = require(Perm.MODEL_MANAGE)
) -> list[dict[str, Any]]:
    c = ctx(request)
    with c.db.session() as s:
        known = set(s.execute(select(Model.manifest_path)).scalars())
    out = []
    for path in sorted(c.settings.checkpoints_dir.glob("*/best.json")):
        rel = path.relative_to(c.settings.repo_root).as_posix()
        try:
            m = CheckpointManifest.model_validate_json(path.read_text(encoding="utf-8"))
        except ValueError:
            continue
        out.append(
            {
                "path": path.relative_to(c.settings.checkpoints_dir).as_posix(),
                "run": path.parent.name,
                "architecture": m.model.architecture,
                "epoch": m.epoch,
                "metrics": m.metrics,
                "dataset_version": m.dataset_version,
                "registered": rel in known,
                "has_config": (path.parent / "config.json").is_file(),
            }
        )
    return out


@router.post("/models", status_code=201)
def register_model(
    body: RegisterPath, request: Request, p: Principal = require(Perm.MODEL_MANAGE)
) -> dict[str, Any]:
    c = ctx(request)
    path = _inside(c.settings.checkpoints_dir, body.path)
    with c.db.session() as s:
        try:
            m = lifecycle.register_checkpoint(
                s,
                repo_root=c.settings.repo_root,
                manifest_path=path,
                registered_by=p.user_id,
                actor=p.actor,
                notes=body.notes,
            )
        except lifecycle.LifecycleError as exc:
            raise HTTPException(exc.status, str(exc)) from exc
        audit.record(
            s,
            p.actor,
            "model.registered",
            "model",
            m.id,
            {"version": m.version, "weights_sha256": m.weights_sha256, "run": m.run_name},
            client_ip(request),
        )
        return model_out(m, p.username, 0)


def _model(s: OrmSession, model_id: str) -> Model:
    m = s.get(Model, model_id)
    if m is None:
        raise HTTPException(404, "model not found")
    return m


@router.post("/models/{model_id}/activate")
def activate_model(
    model_id: str, body: StatusChange, request: Request, p: Principal = require(Perm.MODEL_MANAGE)
) -> dict[str, Any]:
    """Make an **approved** model the champion (ADR-0020). Never automatic."""
    return _activate(model_id, body, request, p, rollback=False)


@router.post("/models/{model_id}/rollback")
def rollback_model(
    model_id: str, body: StatusChange, request: Request, p: Principal = require(Perm.MODEL_MANAGE)
) -> dict[str, Any]:
    """Re-activate a model that was approved and active before (ADR-0020)."""
    return _activate(model_id, body, request, p, rollback=True)


def _activate(
    model_id: str, body: StatusChange, request: Request, p: Principal, rollback: bool
) -> dict[str, Any]:
    c = ctx(request)
    with c.db.session() as s:
        m = s.execute(
            select(Model).where(Model.id == model_id).with_for_update()
        ).scalar_one_or_none()
        if m is None:
            raise HTTPException(404, "model not found")
        try:
            result = lifecycle.activate(s, m, p.actor, body.statement, rollback=rollback)
            s.flush()
        except lifecycle.LifecycleError as exc:
            raise HTTPException(exc.status, str(exc)) from exc
        except IntegrityError as exc:  # another activation won the race (single-active rule)
            raise HTTPException(409, "another model was activated at the same time") from exc
        audit.record(
            s,
            p.actor,
            "model.rolled_back" if rollback else "model.activated",
            "model",
            m.id,
            {"version": m.version, "previous": result["previous"], "statement": body.statement},
            client_ip(request),
        )
        out = model_out(m)
    c.models.unload()
    return out


@router.post("/models/{model_id}/retire")
def retire_model(
    model_id: str, body: StatusChange, request: Request, p: Principal = require(Perm.MODEL_MANAGE)
) -> dict[str, Any]:
    c = ctx(request)
    with c.db.session() as s:
        m = _model(s, model_id)
        try:
            lifecycle.retire(s, m, p.actor, body.statement)
        except lifecycle.LifecycleError as exc:
            raise HTTPException(exc.status, str(exc)) from exc
        audit.record(
            s,
            p.actor,
            "model.retired",
            "model",
            m.id,
            {"version": m.version, "statement": body.statement},
            client_ip(request),
        )
        out = model_out(m)
    c.models.unload()
    return out
