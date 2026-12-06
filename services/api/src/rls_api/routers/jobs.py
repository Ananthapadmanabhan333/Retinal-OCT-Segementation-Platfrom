"""Training / evaluation jobs and the experiment registry (run directories and reports)."""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session as OrmSession

from retinaseg.config.loader import load_experiment_config
from rls_api.db import audit
from rls_api.db.models import Job, Model, SystemSetting, User, utcnow
from rls_api.security.deps import Principal, client_ip, ctx, require
from rls_api.security.rbac import Perm
from rls_api.services.jobs import HEARTBEAT_KEY, gpu_status

router = APIRouter(tags=["jobs", "experiments"])
CONFIG_NAME = r"^[A-Za-z0-9_\-]+(/[A-Za-z0-9_\-]+)*\.ya?ml$"
RUN_NAME = re.compile(r"^[A-Za-z0-9._\-]{3,200}$")


class JobCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: str = Field(pattern=r"^(train|compare|uncertainty)$")
    config: str | None = Field(default=None, pattern=CONFIG_NAME)
    configs: list[str] | None = Field(default=None, min_length=2, max_length=4)
    seeds: list[int] | None = Field(default=None, min_length=1, max_length=5)
    model_id: str | None = Field(default=None, max_length=32)
    samples: int = Field(default=20, ge=2, le=50)
    seed: int = Field(default=0, ge=0, le=2**31 - 1)
    note: str = Field(default="", max_length=500)

    @model_validator(mode="after")
    def check_kind(self) -> JobCreate:
        if self.kind == "train" and not self.config:
            raise ValueError("train jobs need 'config'")
        if self.kind == "compare" and (not self.configs or not self.seeds):
            raise ValueError("compare jobs need 'configs' (2-4) and 'seeds'")
        if self.kind == "uncertainty" and not self.model_id:
            raise ValueError("uncertainty jobs need 'model_id'")
        for name in self.configs or []:
            if not re.match(CONFIG_NAME, name):
                raise ValueError(f"invalid config name {name!r}")
        return self


def _validate_config(base: Path, name: str) -> dict[str, Any]:
    path = (base / name).resolve()
    if not path.is_relative_to(base.resolve()) or not path.is_file():
        raise HTTPException(422, f"config '{name}' not found in configs/")
    try:
        cfg = load_experiment_config(path)
    except Exception as exc:  # pydantic / YAML errors -> 422 with first line only
        raise HTTPException(422, f"config '{name}' is invalid: {str(exc).splitlines()[0]}") from exc
    return {
        "name": cfg.name,
        "architecture": cfg.model.architecture,
        "epochs": cfg.training.max_epochs,
        "dataset_version": cfg.data.dataset_version,
        "split_id": cfg.data.split_id,
    }


def job_out(j: Job, author: str | None = None) -> dict[str, Any]:
    return {
        "id": j.id,
        "kind": j.kind,
        "params": j.params,
        "status": j.status,
        "progress": j.progress,
        "message": j.message,
        "created_at": j.created_at,
        "created_by": author or j.created_by,
        "started_at": j.started_at,
        "finished_at": j.finished_at,
        "exit_code": j.exit_code,
        "result": j.result,
        "cancel_requested": j.cancel_requested,
        "worker": j.worker,
    }


@router.get("/jobs/configs")
def list_configs(request: Request, _: Principal = require(Perm.JOB_READ)) -> list[dict[str, Any]]:
    base = ctx(request).settings.configs_dir
    out = []
    for path in sorted(base.rglob("*.yaml")):
        name = path.relative_to(base).as_posix()
        try:
            out.append({"path": name, "valid": True, **_validate_config(base, name)})
        except HTTPException as exc:
            out.append({"path": name, "valid": False, "error": exc.detail})
    return out


@router.get("/jobs")
def list_jobs(
    request: Request,
    limit: int = Query(default=50, ge=1, le=200),
    _: Principal = require(Perm.JOB_READ),
) -> list[dict[str, Any]]:
    with ctx(request).db.session() as s:
        rows = s.execute(
            select(Job, User.username)
            .join(User, User.id == Job.created_by)
            .order_by(Job.created_at.desc())
            .limit(limit)
        ).all()
        return [job_out(j, u) for j, u in rows]


@router.post("/jobs", status_code=201)
def create_job(
    body: JobCreate, request: Request, p: Principal = require(Perm.JOB_MANAGE)
) -> dict[str, Any]:
    c = ctx(request)
    params: dict[str, Any] = {"note": body.note}
    if body.kind == "train":
        if body.config is None:
            raise HTTPException(422, "config required")
        params |= {
            "config": body.config,
            "config_summary": _validate_config(c.settings.configs_dir, body.config),
        }
    elif body.kind == "compare":
        if not body.configs or not body.seeds:
            raise HTTPException(422, "configs and seeds required")
        summaries = [_validate_config(c.settings.configs_dir, name) for name in body.configs]
        params |= {
            "configs": body.configs,
            "seeds": sorted(set(body.seeds)),
            "config_summaries": summaries,
        }
    else:
        with c.db.session() as s:
            model = s.get(Model, body.model_id)
            if model is None:
                raise HTTPException(422, "unknown model")
            params |= {
                "model_id": model.id,
                "model_version": model.version,
                "samples": body.samples,
                "seed": body.seed,
            }
    with c.db.session() as s:
        job = Job(kind=body.kind, params=params, created_by=p.user_id, message="queued")
        s.add(job)
        s.flush()
        audit.record(
            s, p.actor, "job.created", "job", job.id, {"kind": body.kind}, client_ip(request)
        )
        return job_out(job, p.username)


def _job(s: OrmSession, job_id: str) -> Job:
    job = s.get(Job, job_id)
    if job is None:
        raise HTTPException(404, "job not found")
    return job


@router.get("/jobs/{job_id}")
def get_job(job_id: str, request: Request, _: Principal = require(Perm.JOB_READ)) -> dict[str, Any]:
    with ctx(request).db.session() as s:
        return job_out(_job(s, job_id))


@router.get("/jobs/{job_id}/log")
def job_log(
    job_id: str,
    request: Request,
    tail: int = Query(default=200, ge=1, le=5000),
    _: Principal = require(Perm.JOB_READ),
) -> dict[str, Any]:
    with ctx(request).db.session() as s:
        job = _job(s, job_id)
        path = Path(job.log_path) if job.log_path else None
    if path is None or not path.is_file():
        return {"lines": [], "truncated": False}
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    return {"lines": lines[-tail:], "truncated": len(lines) > tail}


@router.post("/jobs/{job_id}/cancel")
def cancel_job(
    job_id: str, request: Request, p: Principal = require(Perm.JOB_MANAGE)
) -> dict[str, Any]:
    with ctx(request).db.session() as s:
        job = _job(s, job_id)
        if job.status == "queued":
            job.status, job.finished_at, job.message = (
                "cancelled",
                utcnow(),
                "cancelled before start",
            )
        elif job.status == "running":
            job.cancel_requested, job.message = True, "cancellation requested"
        else:
            raise HTTPException(409, f"job is {job.status}")
        audit.record(s, p.actor, "job.cancel_requested", "job", job.id, {}, client_ip(request))
        return job_out(job)


@router.get("/system/compute")
def compute_status(request: Request, _: Principal = require(Perm.JOB_READ)) -> dict[str, Any]:
    with ctx(request).db.session() as s:
        hb = s.get(SystemSetting, HEARTBEAT_KEY)
    worker = hb.value["v"] if hb else None
    if worker:
        age = (utcnow() - datetime.fromisoformat(worker["ts"])).total_seconds()
        worker |= {"age_seconds": round(age), "alive": age < 60}
    return {"gpu": gpu_status(), "worker": worker}


# --- experiments (run directories) ----------------------------------------------------------
def _run_dir(request: Request, run: str) -> Path:
    if not RUN_NAME.match(run):
        raise HTTPException(422, "invalid run name")
    base = ctx(request).settings.checkpoints_dir
    path = (base / run).resolve()
    if not path.is_relative_to(base.resolve()) or not (path / "config.json").is_file():
        raise HTTPException(404, "run not found")
    return path


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _run_summary(path: Path, reports: Path) -> dict[str, Any]:
    cfg = _read_json(path / "config.json") or {}
    best = _read_json(path / "best.json") or {}
    history = _read_json(path / "history.json") or []
    last = history[-1] if history else {}
    finished = (path / "last.json").is_file() and (path / "best.json").is_file()
    # Age of the newest file: a run that just started has config.json but no history yet.
    newest = max(
        (f.stat().st_mtime for f in path.iterdir() if f.is_file()), default=path.stat().st_mtime
    )
    age = datetime.now().timestamp() - newest
    if (reports / path.name / "report.md").is_file():
        state = "complete"
    elif age < 600:
        state = "running"
    else:
        state = "complete" if finished else "stopped"
    return {
        "run": path.name,
        "name": cfg.get("name"),
        "description": cfg.get("description"),
        "architecture": (cfg.get("model") or {}).get("architecture"),
        "seed": (cfg.get("training") or {}).get("seed"),
        "max_epochs": (cfg.get("training") or {}).get("max_epochs"),
        "dataset_version": (cfg.get("data") or {}).get("dataset_version"),
        "split_id": (cfg.get("data") or {}).get("split_id"),
        "experiment": (cfg.get("tracking") or {}).get("experiment_name"),
        "epochs_run": len(history),
        "best_epoch": best.get("epoch"),
        "best_metrics": best.get("metrics", {}),
        "last": {k: last.get(k) for k in ("epoch", "val_dice_fg", "val_loss", "train_loss")},
        "state": state,
        "has_report": (reports / path.name / "report.md").is_file(),
        "modified": datetime.fromtimestamp(path.stat().st_mtime).isoformat(),
    }


@router.get("/experiments")
def list_experiments(
    request: Request, _: Principal = require(Perm.EXPERIMENT_READ)
) -> list[dict[str, Any]]:
    c = ctx(request)
    runs = list(c.settings.checkpoints_dir.glob("*/config.json"))
    out = [_run_summary(p.parent, c.settings.reports_dir) for p in runs]
    return sorted(out, key=lambda r: r["modified"], reverse=True)


@router.get("/experiments/{run}")
def get_experiment(
    run: str, request: Request, _: Principal = require(Perm.EXPERIMENT_READ)
) -> dict[str, Any]:
    c = ctx(request)
    path = _run_dir(request, run)
    keep = re.compile(
        r"^(epoch|train_loss|val_loss|val_dice_fg|val_iou_fg|val_dice_c\d|learning_rate|"
        r"epoch_seconds|gpu_util_mean_pct)$"
    )
    history = [
        {k: v for k, v in row.items() if keep.match(k)}
        for row in _read_json(path / "history.json") or []
    ]
    return _run_summary(path, c.settings.reports_dir) | {
        "config": _read_json(path / "config.json"),
        "history": history,
    }


def _report_text(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise HTTPException(404, "report not found")
    return {"markdown": path.read_text(encoding="utf-8"), "path": path.name}


@router.get("/experiments/{run}/report")
def experiment_report(
    run: str, request: Request, _: Principal = require(Perm.EXPERIMENT_READ)
) -> dict[str, Any]:
    _run_dir(request, run)
    return _report_text(ctx(request).settings.reports_dir / run / "report.md")


@router.get("/reports")
def list_reports(
    request: Request, _: Principal = require(Perm.EXPERIMENT_READ)
) -> list[dict[str, Any]]:
    base = ctx(request).settings.reports_dir
    out = []
    for report in sorted(base.rglob("report.md")):
        rel = report.parent.relative_to(base).as_posix()
        kind = rel.split("/")[0] if "/" in rel else "run"
        out.append(
            {
                "id": rel,
                "kind": {"comparisons": "comparison", "uncertainty": "uncertainty"}.get(
                    kind, "run"
                ),
                "modified": datetime.fromtimestamp(report.stat().st_mtime).isoformat(),
            }
        )
    return sorted(out, key=lambda r: r["modified"], reverse=True)


def _report_path(request: Request, rel: str) -> Path:
    base = ctx(request).settings.reports_dir.resolve()
    path = (base / rel).resolve()
    if not path.is_relative_to(base) or path.suffix.lower() not in (".md", ".png", ".json"):
        raise HTTPException(422, "invalid report path")
    return path


@router.get("/reports/view")
def view_report(
    request: Request, id: str = Query(max_length=400), _: Principal = require(Perm.EXPERIMENT_READ)
) -> dict[str, Any]:
    return _report_text(_report_path(request, f"{id}/report.md"))


@router.get("/reports/asset")
def report_asset(
    request: Request,
    path: str = Query(max_length=500),
    _: Principal = require(Perm.EXPERIMENT_READ),
) -> FileResponse:
    target = _report_path(request, path)
    if not target.is_file() or target.suffix.lower() != ".png":
        raise HTTPException(404, "asset not found")
    return FileResponse(target, media_type="image/png")
