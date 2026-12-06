"""Champion-challenger model lifecycle (ADR-0020).

The append-only ``model_events`` are the record of every transition; ``models.status`` is a
convenience copy. Rules enforced here (and only here):

- a model becomes **active** only when it is ``approved`` (or, for a rollback, was approved
  and active before);
- **approval** needs a passed gate report against the *current* champion, a second person
  (not the registrar and not whoever requested the training), a statement, and an explicit
  acknowledgement of the gate policy's status;
- nothing is ever deployed automatically: learning and gate jobs only register candidates and
  store reports.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session as OrmSession

from rls_api.db.models import (
    Annotation,
    GateReport,
    Image,
    Job,
    LearningQueueEntry,
    Model,
    ModelEvent,
    utcnow,
)
from rls_api.services.annotations import queue_status, status_of, subject_of
from rls_api.services.store import BlobStore
from rls_api.services.volumes import read_volume

Actor = tuple[str | None, str]

CANDIDATE_STATES = {"candidate", "validated", "gates_failed", "registered"}
TERMINAL = {"retired", "rejected"}
LEGACY_NOTE = "activated before ADR-0020 gates"


class LifecycleError(Exception):
    """A requested transition is not allowed; ``status`` is the HTTP status to return."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


def record(
    s: OrmSession,
    model: Model,
    event: str,
    status: str,
    actor: Actor,
    statement: str = "",
    details: dict[str, Any] | None = None,
) -> ModelEvent:
    model.status, model.status_changed_at = status, utcnow()
    ev = ModelEvent(
        model_id=model.id,
        event=event,
        status=status,
        actor_id=actor[0],
        actor_name=actor[1],
        statement=statement,
        details=details or {},
    )
    s.add(ev)
    s.flush()
    return ev


def events(s: OrmSession, model_id: str) -> list[ModelEvent]:
    return list(
        s.execute(
            select(ModelEvent).where(ModelEvent.model_id == model_id).order_by(ModelEvent.seq)
        )
        .scalars()
        .all()
    )


def champion(s: OrmSession, lock: bool = False) -> Model | None:
    q = select(Model).where(Model.status == "active")
    if lock:
        q = q.with_for_update()
    rows = s.execute(q).scalars().all()
    if len(rows) > 1:
        raise LifecycleError(500, "more than one active model; resolve before continuing")
    return rows[0] if rows else None


def latest_gate_report(s: OrmSession, model_id: str, champion_id: str) -> GateReport | None:
    return (
        s.execute(
            select(GateReport)
            .where(GateReport.model_id == model_id, GateReport.champion_id == champion_id)
            .order_by(GateReport.created_at.desc())
            .limit(1)
        )
        .scalars()
        .first()
    )


def gate_set_uses(s: OrmSession) -> int:
    return len(s.execute(select(GateReport.id)).all())


def was_approved(s: OrmSession, model_id: str) -> bool:
    return any(e.event == "approved" for e in events(s, model_id))


def was_active(s: OrmSession, model_id: str) -> bool:
    """Activated, rolled back to, or superseded as champion at some point."""
    return any(e.event in ("activated", "rolled_back", "superseded") for e in events(s, model_id))


def requester_of(s: OrmSession, model: Model) -> str | None:
    """User who requested the learning job that produced this model (if any)."""
    job_id = (model.lineage or {}).get("job_id")
    if not job_id:
        return None
    job = s.get(Job, job_id)
    return job.created_by if job else None


def approve(
    s: OrmSession,
    model: Model,
    actor: Actor,
    statement: str,
    acknowledge_policy: bool,
) -> ModelEvent:
    if model.status in TERMINAL or model.status in ("active", "superseded", "approved"):
        raise LifecycleError(409, f"a model that is {model.status} cannot be approved")
    current = champion(s)
    report = None
    if current is not None:
        if current.id == model.id:
            raise LifecycleError(409, "the champion cannot be approved against itself")
        report = latest_gate_report(s, model.id, current.id)
        if report is None:
            raise LifecycleError(409, "no gate report against the current champion; run the gates")
        if not report.passed:
            raise LifecycleError(409, "the latest gate report against the champion did not pass")
        if report.policy_status != "agreed" and not acknowledge_policy:
            raise LifecycleError(
                409,
                f"the gate policy {report.policy_version} is {report.policy_status}; "
                "acknowledge that its limits are not clinically agreed",
            )
    elif not acknowledge_policy:
        raise LifecycleError(
            409, "there is no champion to gate against; acknowledge that no gates were applied"
        )
    if actor[0] == model.registered_by:
        raise LifecycleError(403, "the person who registered the model cannot approve it")
    if actor[0] is not None and actor[0] == requester_of(s, model):
        raise LifecycleError(403, "the person who requested the training cannot approve it")
    return record(
        s,
        model,
        "approved",
        "approved",
        actor,
        statement,
        {
            "champion_id": current.id if current else None,
            "gate_report_id": report.id if report else None,
            "policy_version": report.policy_version if report else None,
            "policy_status": report.policy_status if report else None,
            "policy_acknowledged": acknowledge_policy,
            "no_champion": current is None,
        },
    )


def reject(s: OrmSession, model: Model, actor: Actor, statement: str) -> ModelEvent:
    if model.status in ("active", "superseded", "retired", "rejected"):
        raise LifecycleError(409, f"a model that is {model.status} cannot be rejected")
    if actor[0] == model.registered_by:
        raise LifecycleError(403, "the person who registered the model cannot decide on it")
    return record(s, model, "rejected", "rejected", actor, statement)


def activate(
    s: OrmSession, model: Model, actor: Actor, statement: str, rollback: bool = False
) -> dict[str, Any]:
    """Make ``model`` the champion. Normal activation needs ``approved``; a rollback needs a
    model that was approved (or legacy-active) and active before."""
    if model.status in TERMINAL:
        raise LifecycleError(409, f"a {model.status} model cannot be activated")
    if model.status == "active":
        raise LifecycleError(409, "the model is already active")
    if rollback:
        if not was_active(s, model.id):
            raise LifecycleError(409, "rollback is only to a model that was active before")
        if not (was_approved(s, model.id) or _legacy(s, model.id)):
            raise LifecycleError(409, "rollback target was never approved")
    elif model.status != "approved":
        raise LifecycleError(
            409,
            "only an approved model can be activated (gates, comparison, second-person approval)",
        )
    previous = champion(s, lock=True)
    if not rollback:
        approval = next((e for e in reversed(events(s, model.id)) if e.event == "approved"), None)
        approved_against = (approval.details or {}).get("champion_id") if approval else None
        current_id = previous.id if previous is not None else None
        if approved_against != current_id:
            raise LifecycleError(
                409,
                "the champion changed since this model was approved: run the gates against the "
                "current champion and approve again",
            )
        if previous is not None:
            report = latest_gate_report(s, model.id, previous.id)
            if report is None or not report.passed:
                raise LifecycleError(409, "no passed gate report against the current champion")
    if previous is not None:
        record(
            s,
            previous,
            "superseded",
            "superseded",
            actor,
            statement,
            {
                "replaced_by": model.id,
                "rollback": rollback,
                # a champion that was never approved under ADR-0020 (seeded or legacy)
                "pre_adr_0020": not was_approved(s, previous.id),
            },
        )
    ev = record(
        s,
        model,
        "rolled_back" if rollback else "activated",
        "active",
        actor,
        statement,
        {"previous_champion": previous.id if previous else None},
    )
    return {"previous": previous.id if previous else None, "event_seq": ev.seq}


def is_legacy(s: OrmSession, model_id: str) -> bool:
    """Champion recorded as activated before ADR-0020 gates existed."""
    return _legacy(s, model_id)


def _legacy(s: OrmSession, model_id: str) -> bool:
    return any((e.details or {}).get("pre_adr_0020") for e in events(s, model_id))


def retire(s: OrmSession, model: Model, actor: Actor, statement: str) -> None:
    if model.status == "active":
        raise LifecycleError(409, "retire the champion only after another model is activated")
    if model.status == "retired":
        return
    record(s, model, "retired", "retired", actor, statement)


# --- learning bundle ----------------------------------------------------------------------------


def queued_entries(s: OrmSession) -> list[LearningQueueEntry]:
    rows = (
        s.execute(select(LearningQueueEntry).order_by(LearningQueueEntry.created_at))
        .scalars()
        .all()
    )
    return [
        e
        for e in rows
        if queue_status(s, e.id) == "queued" and status_of(s, e.annotation_id) == "approved"
    ]


def export_bundle(
    s: OrmSession, store: BlobStore, entry_ids: list[str], dest: Path, snapshot_id: str
) -> dict[str, Any]:
    """Write the learning-queue snapshot as an export bundle (ADR-0020 §2).

    Re-checks every entry: only entries still queued with an approved annotation are written.
    """
    dest.mkdir(parents=True, exist_ok=False)
    entries: list[dict[str, Any]] = []
    skipped: dict[str, str] = {}
    for eid in entry_ids:
        e = s.get(LearningQueueEntry, eid)
        if e is None:
            skipped[eid] = "entry not found"
            continue
        status, ann_status = queue_status(s, e.id), status_of(s, e.annotation_id)
        if status != "queued" or ann_status != "approved":
            # withdrawn (e.g. consent), superseded or no longer approved since the snapshot:
            # never exported, never trained on
            skipped[eid] = f"queue {status}, annotation {ann_status}"
            continue
        ann = s.get(Annotation, e.annotation_id)
        img = s.get(Image, e.image_id)
        if ann is None or img is None:
            skipped[eid] = "record missing"
            continue
        image = _read(store, img.blob, img.format)
        labels = _read(store, ann.labels_blob, "nrrd")
        np.savez_compressed(dest / f"{e.id}.npz", image=image, labels=labels)
        entries.append(
            {
                "entry_id": e.id,
                "annotation_id": e.annotation_id,
                "image_id": e.image_id,
                "image_sha256": img.blob,
                "subject_pseudonym": subject_of(s, e.image_id),
                "status": status,
                "annotation_status": ann_status,
                "quality": ann.quality or {},
                **{
                    k: e.provenance.get(k)
                    for k in (
                        "labels_blob",
                        "model_version",
                        "revision",
                        "dataset_version",
                        "provenance_note",
                        "research_only",
                    )
                },
            }
        )
    meta = {
        "snapshot_id": snapshot_id,
        "created_at": utcnow().isoformat(),
        "criteria": "learning-v1",
        "entries": entries,
        "skipped": skipped,
        "simulated": False,
    }
    (dest / "bundle.json").write_text(json.dumps(meta, indent=1, default=str), encoding="utf-8")
    return meta


def _read(store: BlobStore, blob: str, fmt: str) -> np.ndarray[Any, Any]:
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / f"volume.{fmt}"
        store.export_to(blob, path)
        return read_volume(path)[0]


# --- registration -------------------------------------------------------------------------------


def register_checkpoint(
    s: OrmSession,
    *,
    repo_root: Path,
    manifest_path: Path,
    registered_by: str,
    actor: Actor,
    notes: str = "",
    status: str = "registered",
    parent_model_id: str | None = None,
    lineage: dict[str, Any] | None = None,
) -> Model:
    """Register a verified checkpoint (manual registration or a learning job's candidate)."""
    from retinaseg.models.checkpoint import CheckpointManifest
    from retinaseg.provenance.hashing import sha256_file

    try:
        manifest = CheckpointManifest.model_validate_json(manifest_path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise LifecycleError(422, f"not a checkpoint manifest: {str(exc).splitlines()[0]}") from exc
    weights = manifest_path.parent / manifest.weights_file
    if not weights.is_file() or sha256_file(weights) != manifest.weights_sha256:
        raise LifecycleError(422, "weights file missing or its SHA-256 does not match the manifest")
    if not (manifest_path.parent / "config.json").is_file():
        raise LifecycleError(422, "config.json (preprocessing) must sit next to the manifest")
    version = (
        f"{manifest.model.architecture}@{manifest.weights_sha256.removeprefix('sha256:')[:12]}"
    )
    if s.execute(select(Model).where(Model.weights_sha256 == manifest.weights_sha256)).first():
        raise LifecycleError(409, f"{version} is already registered")
    m = Model(
        version=version,
        weights_sha256=manifest.weights_sha256,
        architecture=manifest.model.architecture,
        manifest_path=manifest_path.resolve().relative_to(repo_root.resolve()).as_posix(),
        run_name=manifest_path.parent.name,
        dataset_version=manifest.dataset_version,
        split_id=manifest.split_id,
        ontology_version=manifest.ontology_version,
        label_mapping={str(k): v for k, v in manifest.label_mapping.items()},
        metrics=manifest.metrics,
        epoch=manifest.epoch,
        dropout=manifest.model.dropout,
        research_only=manifest.research_only,
        notes=notes,
        registered_by=registered_by,
        parent_model_id=parent_model_id,
        lineage={**(manifest.lineage or {}), **(lineage or {})} or None,
    )
    s.add(m)
    s.flush()
    record(
        s,
        m,
        "registered",
        status,
        actor,
        notes,
        {"weights_sha256": m.weights_sha256, "parent_model_id": parent_model_id},
    )
    return m
