"""Annotation lineage, ground truth, pseudonyms and the learning queue (ADR-0019).

Records are append-only. "Current" state is always *derived* from immutable rows and events:
- the status of a version is its latest annotation event;
- an image's ground truth is the version with the most recent ``approved`` event;
- a learning-queue entry's status is its latest queue event.
"""

from __future__ import annotations

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from rls_api.db.models import (
    Annotation,
    AnnotationEvent,
    Dataset,
    Image,
    ImageSubject,
    LearningQueueEntry,
    LearningQueueEvent,
    Prediction,
)

CRITERIA_VERSION = "learning-v1"
PSEUDONYM = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{2,39}$")
NRIC_FIN = re.compile(r"[STFGM]\d{7}[A-Z]", re.IGNORECASE)
LONG_DIGITS = re.compile(r"\d{8,}")


class PseudonymError(ValueError):
    pass


def check_pseudonym(value: str) -> str:
    """Accept a study pseudonym; refuse values that look like direct identifiers."""
    value = value.strip()
    if not PSEUDONYM.match(value):
        raise PseudonymError(
            "Use 3 to 40 letters, digits, '-' or '_', starting with a letter or digit."
        )
    if NRIC_FIN.search(value):
        raise PseudonymError(
            "This looks like an NRIC/FIN number. Enter the study pseudonym, never an identifier."
        )
    if LONG_DIGITS.search(value):
        raise PseudonymError(
            "Long digit sequences (e.g. phone numbers) are not allowed in a pseudonym."
        )
    return value


def subject_of(s: Session, image_id: str) -> str | None:
    row = s.execute(
        select(ImageSubject.pseudonym)
        .where(ImageSubject.image_id == image_id)
        .order_by(ImageSubject.seq.desc())
        .limit(1)
    ).scalar()
    return str(row) if row else None


def status_of(s: Session, annotation_id: str) -> str:
    row = s.execute(
        select(AnnotationEvent.status)
        .where(AnnotationEvent.annotation_id == annotation_id)
        .order_by(AnnotationEvent.seq.desc())
        .limit(1)
    ).scalar()
    return str(row) if row else "draft"


def ground_truth_id(s: Session, image_id: str) -> str | None:
    """The version of ``image_id`` approved most recently (None if no approved version)."""
    row = s.execute(
        select(AnnotationEvent.annotation_id)
        .join(Annotation, Annotation.id == AnnotationEvent.annotation_id)
        .where(Annotation.image_id == image_id, AnnotationEvent.status == "approved")
        .order_by(AnnotationEvent.seq.desc())
        .limit(1)
    ).scalar()
    return str(row) if row else None


def lineage(s: Session, annotation: Annotation) -> list[Annotation]:
    """Ancestor versions from the oldest to ``annotation`` itself (cycle-safe)."""
    chain = [annotation]
    seen = {annotation.id}
    current = annotation
    while current.parent_annotation_id and current.parent_annotation_id not in seen:
        parent = s.get(Annotation, current.parent_annotation_id)
        if parent is None:
            break
        chain.append(parent)
        seen.add(parent.id)
        current = parent
    return list(reversed(chain))


def root_prediction(
    s: Session, pred_id: str | None, ann_id: str | None
) -> tuple[Prediction | None, int]:
    """Original prediction and revision number for a new version with the given parent."""
    if pred_id:
        return s.get(Prediction, pred_id), 1
    if ann_id:
        parent = s.get(Annotation, ann_id)
        if parent is None:
            return None, 1
        chain = lineage(s, parent)
        root_id = chain[0].root_prediction_id or chain[0].parent_prediction_id
        return (s.get(Prediction, root_id) if root_id else None), len(chain) + 1
    return None, 1


def evaluate_for_learning(
    s: Session, annotation: Annotation, actor: tuple[str | None, str]
) -> LearningQueueEntry:
    """Write the eligibility decision for a version that has just been approved (criteria v1)."""
    reasons: list[str] = []
    quality = annotation.quality
    if quality is None:
        reasons.append("no stored quality report (version created before quality checks)")
    elif quality.get("blocking"):
        reasons.append("blocking quality issues")
    submit = s.execute(
        select(AnnotationEvent.details)
        .where(
            AnnotationEvent.annotation_id == annotation.id, AnnotationEvent.status == "submitted"
        )
        .order_by(AnnotationEvent.seq.desc())
        .limit(1)
    ).scalar()
    warning_codes = {w["code"] for w in (quality or {}).get("warnings", [])}
    acknowledged = set((submit or {}).get("acknowledged_warnings", []))
    if warning_codes - acknowledged:
        reasons.append("quality warnings were not acknowledged at submission")
    pseudonym = subject_of(s, annotation.image_id)
    if not pseudonym:
        reasons.append("the image has no patient pseudonym (needed for patient-level splits)")
    if ground_truth_id(s, annotation.image_id) != annotation.id:
        reasons.append("not the image's current ground truth")
    image = s.get(Image, annotation.image_id)
    dataset = s.get(Dataset, image.dataset_id) if image and image.dataset_id else None
    provenance = {
        "dataset_version": dataset.version if dataset else None,
        "research_only": dataset.research_only if dataset else None,
        "provenance_note": None
        if dataset
        else "no registered dataset: licence and consent unknown",
        "commercial_use": "not assumed",
        "model_version": annotation.model_version,
        "root_prediction_id": annotation.root_prediction_id,
        "labels_blob": annotation.labels_blob,
        "boundaries_blob": annotation.boundaries_blob,
        "subject_pseudonym": pseudonym,
        "revision": annotation.revision,
    }
    # A newer approved version supersedes queued entries of older versions of the same image.
    for old in s.execute(
        select(LearningQueueEntry).where(LearningQueueEntry.image_id == annotation.image_id)
    ).scalars():
        if queue_status(s, old.id) == "queued":
            s.add(
                LearningQueueEvent(
                    entry_id=old.id,
                    status="superseded",
                    actor_id=actor[0],
                    actor_name=actor[1],
                    reason=f"newer approved version {annotation.id}",
                )
            )
    entry = LearningQueueEntry(
        annotation_id=annotation.id,
        image_id=annotation.image_id,
        eligible=not reasons,
        reasons=reasons,
        provenance=provenance,
        criteria_version=CRITERIA_VERSION,
    )
    s.add(entry)
    s.flush()
    s.add(
        LearningQueueEvent(
            entry_id=entry.id,
            status="queued" if not reasons else "ineligible",
            actor_id=actor[0],
            actor_name=actor[1],
            reason="; ".join(reasons),
        )
    )
    s.flush()
    return entry


def queue_status(s: Session, entry_id: str) -> str:
    row = s.execute(
        select(LearningQueueEvent.status)
        .where(LearningQueueEvent.entry_id == entry_id)
        .order_by(LearningQueueEvent.seq.desc())
        .limit(1)
    ).scalar()
    return str(row) if row else "ineligible"
