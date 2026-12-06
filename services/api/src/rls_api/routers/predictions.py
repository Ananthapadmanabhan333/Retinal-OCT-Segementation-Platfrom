"""Predictions (MC-dropout inference with the active registered model) and annotation review."""

from __future__ import annotations

import base64
import binascii
import io
import json
import tempfile
from pathlib import Path
from typing import Any

import numpy as np
from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.responses import StreamingResponse
from PIL import Image as PILImage
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session as OrmSession

from rls_api.db import audit
from rls_api.db.locks import lock_record
from rls_api.db.models import Annotation, AnnotationEvent, Image, Model, Prediction, User
from rls_api.routers.images import IMMUTABLE_CACHE, completed_blob, get_image
from rls_api.security.deps import Principal, client_ip, ctx, require
from rls_api.security.rbac import Perm
from rls_api.services import annotation_qc
from rls_api.services.annotations import (
    evaluate_for_learning,
    ground_truth_id,
    root_prediction,
    subject_of,
)
from rls_api.services.imaging import histogram, png_bytes, quantise_unit
from rls_api.services.inference import DISCLAIMERS
from rls_api.services.inference_backend import ModelRef, NotDeployableError, check_deployable
from rls_api.services.store import blob_response
from rls_api.services.volumes import (
    IGNORE,
    VolumeError,
    decode_labels,
    encode_labels,
    same_geometry,
    write_volume,
)

router = APIRouter(tags=["predictions", "annotations"])
GOVERNANCE_NOTE = (
    "Research use only. Approval records an authenticated reviewer's decision on a research "
    "annotation; it is not a clinical sign-off."
)


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class PredictionCreate(Strict):
    n_samples: int | None = Field(default=None, ge=2, le=50)
    seed: int = Field(default=0, ge=0, le=2**31 - 1)


class AnnotationUpload(Strict):
    upload_id: str = Field(max_length=32)
    parent_prediction_id: str | None = Field(default=None, max_length=32)
    parent_annotation_id: str | None = Field(default=None, max_length=32)
    note: str = Field(default="", max_length=2000)


class BscanEdit(Strict):
    bscan: int = Field(ge=0)
    png_base64: str = Field(min_length=8, max_length=4_000_000)


class AnnotationEdits(Strict):
    parent_prediction_id: str | None = Field(default=None, max_length=32)
    parent_annotation_id: str | None = Field(default=None, max_length=32)
    note: str = Field(default="", max_length=2000)
    edits: list[BscanEdit] = Field(min_length=1, max_length=512)

    @model_validator(mode="after")
    def one_parent(self) -> AnnotationEdits:
        if bool(self.parent_prediction_id) == bool(self.parent_annotation_id):
            raise ValueError(
                "exactly one of parent_prediction_id or parent_annotation_id is required"
            )
        if len({e.bscan for e in self.edits}) != len(self.edits):
            raise ValueError("each B-scan may appear only once in edits")
        return self


class ReviewAction(Strict):
    statement: str = Field(default="", max_length=2000)
    acknowledge_warnings: bool = False


# --- helpers ------------------------------------------------------------------------------
def active_model(s: OrmSession) -> Model:
    m: Model | None = s.execute(select(Model).where(Model.status == "active")).scalar_one_or_none()
    if m is None:
        raise HTTPException(503, "no active model: an ML engineer must register and activate one")
    return m


def prediction_out(pr: Prediction, author: str | None = None) -> dict[str, Any]:
    return {
        "prediction_id": pr.id,
        "image_id": pr.image_id,
        "model_id": pr.model_id,
        "model_version": pr.model_version,
        "weights_sha256": pr.weights_sha256,
        "n_samples": pr.n_samples,
        "seed": pr.seed,
        "created_at": pr.created_at,
        "created_by": author or pr.created_by,
        "labels_blob": pr.labels_blob,
        "entropy_blob": pr.entropy_blob,
        "mi_blob": pr.mi_blob,
        "metadata": pr.meta,
    }


def _prediction(s: OrmSession, pid: str) -> Prediction:
    pr = s.get(Prediction, pid)
    if pr is None:
        raise HTTPException(404, "prediction not found")
    return pr


def _file(c: Any, blob: str, name: str) -> StreamingResponse:
    """Decrypting download stream (stored blobs are encrypted at rest)."""
    return blob_response(c.store, blob, name)


def _bscan_index(k: int, n: int) -> None:
    if not 0 <= k < n:
        raise HTTPException(404, f"B-scan {k} outside 0..{n - 1}")


def _store_volume(c: Any, array: np.ndarray[Any, Any], geometry: dict[str, Any]) -> str:
    with tempfile.TemporaryDirectory(dir=c.work_dir) as tmp:
        path = Path(tmp) / "volume.nrrd"
        write_volume(array, geometry, path)
        return str(c.store.put_file(path))


# --- predictions --------------------------------------------------------------------------
@router.post("/images/{image_id}/predictions", status_code=201)
def predict(
    image_id: str, body: PredictionCreate, request: Request, p: Principal = require(Perm.PREDICT)
) -> dict[str, Any]:
    c = ctx(request)
    max_samples = int(c.system_setting("inference.max_mc_samples"))
    n_samples = body.n_samples or int(c.system_setting("inference.default_mc_samples"))
    if n_samples > max_samples:
        raise HTTPException(422, f"n_samples must be <= {max_samples}")
    with c.db.session() as s:
        img = get_image(s, image_id)
        model = active_model(s)
        blob, fmt, geometry = img.blob, img.format, img.geometry
        model_id, manifest, weights = model.id, model.manifest_path, model.weights_sha256
        try:  # never serve a model that is not the approved champion (ADR-0020/0021)
            check_deployable(s, model_id, weights)
        except NotDeployableError as exc:
            raise HTTPException(503, f"active model not deployable: {exc}") from exc
    volume = c.array(blob, fmt)
    ref = ModelRef(model_id, c.settings.repo_root / manifest, weights)
    try:
        inferred = c.models.predict(ref, volume, n_samples, body.seed)
    except NotDeployableError as exc:
        raise HTTPException(503, f"active model not deployable: {exc}") from exc
    except (OSError, ValueError, RuntimeError) as exc:
        raise HTTPException(503, f"inference unavailable: {exc}") from exc
    result = inferred.prediction
    retina = np.isin(result.labels, inferred.foreground)
    labels_blob = _store_volume(c, encode_labels(result.labels), geometry)
    entropy_blob = _store_volume(c, result.entropy, geometry)
    mi_blob = _store_volume(c, result.mutual_information, geometry)
    meta = {
        "model": inferred.info,
        "inference_seconds": round(result.seconds, 3),
        "device": inferred.device,
        "per_bscan": result.per_bscan,
        "entropy_histogram_retina": histogram(result.entropy[retina]) if retina.any() else None,
        "uncertainty_score": (
            "predictive entropy / ln(C) and mutual information / ln(C), range 0..1"
        ),
        "label_encoding": "label PNG/NRRD value = band + 1; 0 = unlabelled",
        "geometry_preserved_from_image": True,
        "disclaimers": list(DISCLAIMERS),
    }
    with c.db.session() as s:
        pr = Prediction(
            image_id=image_id,
            model_id=model_id,
            model_version=inferred.version,
            weights_sha256=weights,
            n_samples=n_samples,
            seed=body.seed,
            labels_blob=labels_blob,
            entropy_blob=entropy_blob,
            mi_blob=mi_blob,
            meta=meta,
            created_by=p.user_id,
        )
        s.add(pr)
        s.flush()
        audit.record(
            s,
            p.actor,
            "prediction.create",
            "prediction",
            pr.id,
            {
                "image_id": image_id,
                "model_id": model_id,
                "model_version": inferred.version,
                "n_samples": n_samples,
                "seed": body.seed,
            },
            client_ip(request),
        )
        return prediction_out(pr, p.username)


@router.get("/predictions/{pid}")
def get_prediction(
    pid: str, request: Request, _: Principal = require(Perm.IMAGE_READ)
) -> dict[str, Any]:
    with ctx(request).db.session() as s:
        pr = _prediction(s, pid)
        author = s.get(User, pr.created_by)
        return prediction_out(pr, author.username if author else None)


@router.get("/predictions/{pid}/labels")
def prediction_labels(
    pid: str, request: Request, _: Principal = require(Perm.IMAGE_READ)
) -> StreamingResponse:
    c = ctx(request)
    with c.db.session() as s:
        blob = _prediction(s, pid).labels_blob
    return _file(c, blob, f"{pid}_labels.nrrd")


@router.get("/predictions/{pid}/uncertainty")
def prediction_uncertainty(
    pid: str,
    request: Request,
    kind: str = Query(default="entropy", pattern="^(entropy|mutual_information)$"),
    _: Principal = require(Perm.IMAGE_READ),
) -> StreamingResponse:
    c = ctx(request)
    with c.db.session() as s:
        pr = _prediction(s, pid)
        blob = pr.entropy_blob if kind == "entropy" else pr.mi_blob
    return _file(c, blob, f"{pid}_{kind}.nrrd")


@router.get("/predictions/{pid}/bscans/{k}/labels.png")
def prediction_labels_png(
    pid: str, k: int, request: Request, _: Principal = require(Perm.IMAGE_READ)
) -> Response:
    c = ctx(request)
    with c.db.session() as s:
        pr = _prediction(s, pid)
        n, blob = get_image(s, pr.image_id).n_bscans, pr.labels_blob
    _bscan_index(k, n)
    return Response(
        png_bytes(c.array(blob, "nrrd")[k].astype(np.uint8)),
        media_type="image/png",
        headers=IMMUTABLE_CACHE,
    )


@router.get("/predictions/{pid}/bscans/{k}/uncertainty.png")
def prediction_uncertainty_png(
    pid: str,
    k: int,
    request: Request,
    kind: str = Query(default="entropy", pattern="^(entropy|mutual_information)$"),
    _: Principal = require(Perm.IMAGE_READ),
) -> Response:
    c = ctx(request)
    with c.db.session() as s:
        pr = _prediction(s, pid)
        n = get_image(s, pr.image_id).n_bscans
        blob = pr.entropy_blob if kind == "entropy" else pr.mi_blob
    _bscan_index(k, n)
    return Response(
        png_bytes(quantise_unit(c.array(blob, "nrrd")[k])),
        media_type="image/png",
        headers=IMMUTABLE_CACHE,
    )


# --- annotations --------------------------------------------------------------------------
def _annotation(s: OrmSession, aid: str) -> Annotation:
    a = s.get(Annotation, aid)
    if a is None:
        raise HTTPException(404, "annotation not found")
    return a


def annotation_out(s: OrmSession, a: Annotation) -> dict[str, Any]:
    events = s.execute(
        select(AnnotationEvent, User.username, User.display_name)
        .join(User, User.id == AnnotationEvent.actor_id)
        .where(AnnotationEvent.annotation_id == a.id)
        .order_by(AnnotationEvent.seq)
    ).all()
    author = s.get(User, a.author_id)
    return {
        "annotation_id": a.id,
        "image_id": a.image_id,
        "parent_prediction_id": a.parent_prediction_id,
        "parent_annotation_id": a.parent_annotation_id,
        "labels_blob": a.labels_blob,
        "author": author.username if author else a.author_id,
        "author_name": author.display_name if author else None,
        "note": a.note,
        "source": a.source,
        "created_at": a.created_at,
        "summary": a.summary,
        "status": events[-1][0].status if events else "draft",
        "events": [
            {
                "status": e.status,
                "actor": u,
                "actor_name": dn,
                "statement": e.statement,
                "created_at": e.created_at,
            }
            for e, u, dn in events
        ],
        "governance_note": GOVERNANCE_NOTE,
        "root_prediction_id": a.root_prediction_id or a.parent_prediction_id,
        "model_version": a.model_version,
        "revision": a.revision,
        "quality": a.quality,
        "boundaries_blob": a.boundaries_blob,
        "subject_pseudonym": subject_of(s, a.image_id),
        "ground_truth": ground_truth_id(s, a.image_id) == a.id,
    }


def _parent_labels(
    c: Any, s: Any, image_id: str, pred_id: str | None, ann_id: str | None
) -> tuple[np.ndarray[Any, Any] | None, int]:
    """Encoded parent labels (or None) and the number of bands of the governing model."""
    n_bands = 6
    if pred_id:
        pr = _prediction(s, pred_id)
        if pr.image_id != image_id:
            raise HTTPException(422, "parent prediction belongs to another image")
        model = s.get(Model, pr.model_id)
        n_bands = len(model.label_mapping) if model else n_bands
        return c.array(pr.labels_blob, "nrrd"), n_bands
    if ann_id:
        a = _annotation(s, ann_id)
        if a.image_id != image_id:
            raise HTTPException(422, "parent annotation belongs to another image")
        n_bands = int(a.summary.get("n_bands", n_bands))
        return c.array(a.labels_blob, "nrrd"), n_bands
    model = s.execute(select(Model).where(Model.status == "active")).scalar_one_or_none()
    return None, (len(model.label_mapping) if model else n_bands)


def _summary(
    bands: np.ndarray[Any, Any],
    n_bands: int,
    parent: np.ndarray[Any, Any] | None,
    encoded: np.ndarray[Any, Any],
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "n_bands": n_bands,
        "labelled_fraction": float(np.mean(bands != IGNORE)),
        "band_pixels": {str(b): int(np.sum(bands == b)) for b in range(n_bands)},
    }
    if parent is not None and parent.shape == encoded.shape:
        changed = parent != encoded
        per = changed.reshape(changed.shape[0], -1).sum(axis=1)
        out |= {
            "changed_pixels": int(changed.sum()),
            "edited_bscans": [int(i) for i in np.nonzero(per)[0]],
        }
    return out


def _create_annotation(
    c: Any,
    request: Request,
    p: Principal,
    image_id: str,
    encoded: np.ndarray[Any, Any],
    geometry: dict[str, Any],
    n_bands: int,
    parent: np.ndarray[Any, Any] | None,
    pred_id: str | None,
    ann_id: str | None,
    note: str,
    source: str,
    blob: str | None = None,
) -> dict[str, Any]:
    blocking = annotation_qc.blocking_issues(encoded, n_bands)
    if blocking:
        raise HTTPException(422, "annotation refused by quality checks: " + "; ".join(blocking))
    try:
        bands = decode_labels(encoded, n_bands)
    except VolumeError as exc:
        raise HTTPException(422, str(exc)) from exc
    foreground = list(range(1, n_bands - 1))  # retinal bands: excludes vitreous and sub-RPE
    quality = annotation_qc.quality_report(encoded, n_bands, foreground)
    blob = blob or _store_volume(c, encoded.astype(np.uint8), geometry)
    with c.db.session() as s:
        root, revision = root_prediction(s, pred_id, ann_id)
        mapping = _label_mapping(s, root)
        boundaries_blob = c.store.put_bytes(
            json.dumps(annotation_qc.boundaries_json(encoded, n_bands, mapping)).encode()
        )
        a = Annotation(
            root_prediction_id=root.id if root else None,
            model_version=root.model_version if root else None,
            revision=revision,
            quality=quality,
            boundaries_blob=boundaries_blob,
            image_id=image_id,
            parent_prediction_id=pred_id,
            parent_annotation_id=ann_id,
            labels_blob=blob,
            author_id=p.user_id,
            note=note,
            source=source,
            summary=_summary(bands, n_bands, parent, encoded),
        )
        s.add(a)
        s.flush()
        s.add(AnnotationEvent(annotation_id=a.id, status="draft", actor_id=p.user_id))
        audit.record(
            s,
            p.actor,
            "annotation.create",
            "annotation",
            a.id,
            {
                "image_id": image_id,
                "parent_prediction_id": pred_id,
                "parent_annotation_id": ann_id,
                "blob": blob,
                "source": source,
                "revision": revision,
                "quality_warnings": [w["code"] for w in quality["warnings"]],
            },
            client_ip(request),
        )
        s.flush()
        return annotation_out(s, a)


def _label_mapping(s: OrmSession, root: Prediction | None) -> dict[str, str]:
    model = s.get(Model, root.model_id) if root else None
    if model is None:
        model = s.execute(select(Model).where(Model.status == "active")).scalar_one_or_none()
    return dict(model.label_mapping) if model else {}


@router.post("/images/{image_id}/annotations", status_code=201)
def create_annotation_from_upload(
    image_id: str, body: AnnotationUpload, request: Request, p: Principal = require(Perm.ANNOTATE)
) -> dict[str, Any]:
    c = ctx(request)
    with c.db.session() as s:
        img = get_image(s, image_id)
        geometry = img.geometry
        blob, fmt = completed_blob(s, body.upload_id, "annotation", p.user_id)
        parent, n_bands = _parent_labels(
            c, s, image_id, body.parent_prediction_id, body.parent_annotation_id
        )
    array, ann_geometry, _ = c.read_blob_volume(blob, fmt)
    problems = same_geometry(geometry, ann_geometry)
    if problems:
        raise HTTPException(
            422, "annotation geometry does not match the image: " + "; ".join(problems)
        )
    return _create_annotation(
        c,
        request,
        p,
        image_id,
        array,
        geometry,
        n_bands,
        parent,
        body.parent_prediction_id,
        body.parent_annotation_id,
        body.note,
        "upload",
        blob,
    )


def _grey(im: PILImage.Image) -> np.ndarray[Any, Any]:
    """Exact grey values: L images, or RGB(A) with R == G == B, fully opaque (browser canvas)."""
    if im.mode == "L":
        return np.asarray(im)
    if im.mode in ("RGB", "RGBA"):
        arr = np.asarray(im)
        if not (
            np.array_equal(arr[..., 0], arr[..., 1]) and np.array_equal(arr[..., 0], arr[..., 2])
        ):
            raise ValueError("colour pixels found; label PNGs must be greyscale")
        if im.mode == "RGBA" and int(arr[..., 3].min()) != 255:
            raise ValueError("transparent pixels found")
        return arr[..., 0]
    raise ValueError(f"unsupported PNG mode {im.mode}")


def _decode_png(edit: BscanEdit, rows: int, cols: int, n_bands: int) -> np.ndarray[Any, Any]:
    try:
        raw = base64.b64decode(edit.png_base64, validate=True)
        with PILImage.open(io.BytesIO(raw)) as im:
            if im.format != "PNG":
                raise ValueError("not a PNG")
            if im.size != (cols, rows):  # checked before any pixel is decoded
                raise ValueError(f"expected {cols}x{rows}, got {im.size[0]}x{im.size[1]}")
            arr = _grey(im)
    except (binascii.Error, ValueError, OSError, PILImage.DecompressionBombError) as exc:
        raise HTTPException(422, f"B-scan {edit.bscan}: invalid PNG ({exc})") from exc
    if arr.ndim != 2 or arr.shape != (rows, cols):
        raise HTTPException(
            422, f"B-scan {edit.bscan}: expected greyscale {cols}x{rows}, got {arr.shape}"
        )
    if int(arr.max(initial=0)) > n_bands:
        raise HTTPException(
            422, f"B-scan {edit.bscan}: values must be 0..{n_bands} (band + 1, 0 = unlabelled)"
        )
    return arr.astype(np.uint8)


@router.post("/images/{image_id}/annotations/edits", status_code=201)
def create_annotation_from_edits(
    image_id: str, body: AnnotationEdits, request: Request, p: Principal = require(Perm.ANNOTATE)
) -> dict[str, Any]:
    """Browser corrections: replace the edited B-scans of the parent labels; keep the rest."""
    c = ctx(request)
    with c.db.session() as s:
        img = get_image(s, image_id)
        geometry, n, rows, cols = img.geometry, img.n_bscans, img.rows, img.cols
        parent, n_bands = _parent_labels(
            c, s, image_id, body.parent_prediction_id, body.parent_annotation_id
        )
    if parent is None:
        raise HTTPException(422, "a parent prediction or annotation is required")
    encoded = parent.copy()
    for edit in body.edits:
        _bscan_index(edit.bscan, n)
        encoded[edit.bscan] = _decode_png(edit, rows, cols, n_bands)
    return _create_annotation(
        c,
        request,
        p,
        image_id,
        encoded,
        geometry,
        n_bands,
        parent,
        body.parent_prediction_id,
        body.parent_annotation_id,
        body.note,
        "web",
    )


@router.get("/images/{image_id}/annotations")
def list_annotations(
    image_id: str, request: Request, _: Principal = require(Perm.IMAGE_READ)
) -> list[dict[str, Any]]:
    with ctx(request).db.session() as s:
        get_image(s, image_id)
        rows = (
            s.execute(
                select(Annotation)
                .where(Annotation.image_id == image_id)
                .order_by(Annotation.created_at)
            )
            .scalars()
            .all()
        )
        return [annotation_out(s, a) for a in rows]


@router.get("/annotations/{aid}")
def get_annotation(
    aid: str, request: Request, _: Principal = require(Perm.IMAGE_READ)
) -> dict[str, Any]:
    with ctx(request).db.session() as s:
        return annotation_out(s, _annotation(s, aid))


@router.get("/annotations/{aid}/labels")
def annotation_labels(
    aid: str, request: Request, _: Principal = require(Perm.IMAGE_READ)
) -> StreamingResponse:
    c = ctx(request)
    with c.db.session() as s:
        blob = _annotation(s, aid).labels_blob
    return _file(c, blob, f"{aid}_labels.nrrd")


@router.get("/annotations/{aid}/bscans/{k}/labels.png")
def annotation_labels_png(
    aid: str, k: int, request: Request, _: Principal = require(Perm.IMAGE_READ)
) -> Response:
    c = ctx(request)
    with c.db.session() as s:
        a = _annotation(s, aid)
        n, blob = get_image(s, a.image_id).n_bscans, a.labels_blob
    _bscan_index(k, n)
    return Response(
        png_bytes(c.array(blob, "nrrd")[k].astype(np.uint8)),
        media_type="image/png",
        headers=IMMUTABLE_CACHE,
    )


def _transition(
    request: Request, aid: str, target: str, p: Principal, body: ReviewAction | None
) -> dict[str, Any]:
    statement = body.statement if body else ""
    with ctx(request).db.session() as s:
        # Two reviewers can never decide on the same version at the same time. An advisory lock,
        # not a row lock: the app role has no UPDATE privilege on this append-only table.
        lock_record(s, "annotation", aid)
        a = s.get(Annotation, aid)
        if a is None:
            raise HTTPException(404, "annotation not found")
        current = annotation_out(s, a)["status"]
        allowed = {"submitted": ("draft",), "approved": ("submitted",), "rejected": ("submitted",)}
        if current not in allowed[target]:
            raise HTTPException(409, f"cannot move from '{current}' to '{target}'")
        details: dict[str, Any] | None = None
        if target == "submitted":
            if p.user_id != a.author_id:
                raise HTTPException(403, "only the author can submit")
            warnings = [w["code"] for w in (a.quality or {}).get("warnings", [])]
            if warnings and not (body and body.acknowledge_warnings):
                raise HTTPException(
                    409,
                    "quality warnings must be acknowledged before submitting: "
                    + ", ".join(warnings),
                )
            details = {
                "acknowledged_warnings": warnings,
                "quality_version": (a.quality or {}).get("version"),
            }
        if target in ("approved", "rejected"):
            if p.user_id == a.author_id:
                raise HTTPException(
                    403, "a reviewer other than the author must decide (two-person rule)"
                )
            if len(statement.strip()) < 10:
                raise HTTPException(422, "a review statement of at least 10 characters is required")
        s.add(
            AnnotationEvent(
                annotation_id=aid,
                status=target,
                actor_id=p.user_id,
                statement=statement,
                details=details,
            )
        )
        s.flush()
        audit.record(
            s,
            p.actor,
            f"annotation.{target}",
            "annotation",
            aid,
            {"statement_length": len(statement), **(details or {})},
            client_ip(request),
        )
        if target == "approved":
            entry = evaluate_for_learning(s, a, p.actor)
            audit.record(
                s,
                p.actor,
                "learning_queue.evaluated",
                "learning_queue_entry",
                entry.id,
                {"annotation_id": aid, "eligible": entry.eligible, "reasons": entry.reasons},
                client_ip(request),
            )
        s.flush()
        return annotation_out(s, a)


@router.post("/annotations/{aid}/submit")
def submit(
    aid: str,
    request: Request,
    body: ReviewAction | None = None,
    p: Principal = require(Perm.ANNOTATE),
) -> dict[str, Any]:
    return _transition(request, aid, "submitted", p, body)


@router.post("/annotations/{aid}/approve")
def approve(
    aid: str,
    request: Request,
    body: ReviewAction | None = None,
    p: Principal = require(Perm.REVIEW),
) -> dict[str, Any]:
    return _transition(request, aid, "approved", p, body)


@router.post("/annotations/{aid}/reject")
def reject(
    aid: str,
    request: Request,
    body: ReviewAction | None = None,
    p: Principal = require(Perm.REVIEW),
) -> dict[str, Any]:
    return _transition(request, aid, "rejected", p, body)


@router.get("/reviews")
def review_queue(
    request: Request,
    status: str = Query(default="submitted", pattern="^(draft|submitted|approved|rejected)$"),
    limit: int = Query(default=50, ge=1, le=200),
    p: Principal = require(Perm.IMAGE_READ),
) -> list[dict[str, Any]]:
    """Annotations whose latest status is ``status`` (with image case label)."""
    with ctx(request).db.session() as s:
        latest = (
            select(AnnotationEvent.annotation_id, AnnotationEvent.status)
            .distinct(AnnotationEvent.annotation_id)
            .order_by(AnnotationEvent.annotation_id, AnnotationEvent.seq.desc())
            .subquery()
        )
        rows = s.execute(
            select(Annotation, Image.case_label)
            .join(latest, latest.c.annotation_id == Annotation.id)
            .join(Image, Image.id == Annotation.image_id)
            .where(latest.c.status == status)
            .order_by(Annotation.created_at.desc())
            .limit(limit)
        ).all()
        out = []
        for a, label in rows:
            item = annotation_out(s, a) | {"case_label": label}
            item["can_review"] = p.can(Perm.REVIEW) and a.author_id != p.user_id
            out.append(item)
        return out
