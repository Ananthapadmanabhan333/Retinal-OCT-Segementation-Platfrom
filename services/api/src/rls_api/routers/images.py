"""Uploads (chunked, resumable, hash-verified) and OCT images (content-addressed, immutable)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, or_, select, true
from sqlalchemy.orm import Session as OrmSession

from rls_api.db import audit
from rls_api.db.models import (
    Annotation,
    AnnotationEvent,
    Dataset,
    Image,
    ImageSubject,
    Prediction,
    Upload,
    User,
)
from rls_api.security.deps import Principal, client_ip, ctx, require
from rls_api.security.rbac import Perm
from rls_api.services.annotations import PseudonymError, check_pseudonym, subject_of
from rls_api.services.imaging import png_bytes, window_intensity
from rls_api.services.store import blob_response

router = APIRouter(tags=["images"])
FORMATS = r"^(nrrd|nii|nii\.gz|mha|tif|tiff|png)$"
IMMUTABLE_CACHE = {"Cache-Control": "private, max-age=86400, immutable"}


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class UploadCreate(Strict):
    size: int = Field(gt=0)
    sha256: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    kind: str = Field(pattern=r"^(image|annotation)$")
    format: str = Field(pattern=FORMATS)


class ImageCreate(Strict):
    upload_id: str = Field(max_length=32)
    case_label: str = Field(default="", max_length=80, pattern=r"^[A-Za-z0-9 ._\-/()#]*$")
    dataset_id: str | None = Field(default=None, max_length=32)
    subject_pseudonym: str | None = Field(default=None, max_length=40)


class SubjectBody(Strict):
    pseudonym: str = Field(min_length=3, max_length=40)
    reason: str = Field(default="", max_length=500)


def _upload(s: OrmSession, uid: str, owner: str) -> Upload:
    row = s.get(Upload, uid)
    if row is None:
        raise HTTPException(404, "upload not found")
    if row.owner_id != owner:
        raise HTTPException(403, "upload belongs to another user")
    return row


def upload_out(u: Upload) -> dict[str, Any]:
    return {
        "upload_id": u.id,
        "kind": u.kind,
        "format": u.format,
        "size": u.size,
        "received": u.received,
        "status": u.status,
        "blob": u.blob,
    }


@router.post("/uploads", status_code=201)
def create_upload(
    body: UploadCreate, request: Request, p: Principal = require(Perm.IMAGE_UPLOAD)
) -> dict[str, Any]:
    c = ctx(request)
    limit = min(c.settings.max_upload_size, int(c.system_setting("uploads.max_size_mib")) * 2**20)
    if body.size > limit:
        raise HTTPException(413, f"upload exceeds the limit of {limit // 2**20} MiB")
    with c.db.session() as s:
        u = Upload(
            kind=body.kind,
            format=body.format,
            size=body.size,
            sha256=body.sha256,
            owner_id=p.user_id,
        )
        s.add(u)
        s.flush()
        audit.record(
            s,
            p.actor,
            "upload.create",
            "upload",
            u.id,
            {"size": body.size, "kind": body.kind},
            client_ip(request),
        )
        (c.uploads_dir / f"{u.id}.part").touch()
        return upload_out(u) | {
            "chunk_size": c.settings.chunk_size,
            "max_chunk_size": c.settings.max_chunk_size,
        }


@router.get("/uploads/{uid}")
def upload_status(
    uid: str, request: Request, p: Principal = require(Perm.IMAGE_UPLOAD)
) -> dict[str, Any]:
    with ctx(request).db.session() as s:
        return upload_out(_upload(s, uid, p.user_id))


@router.put("/uploads/{uid}")
async def upload_chunk(
    uid: str, offset: int, request: Request, p: Principal = require(Perm.IMAGE_UPLOAD)
) -> dict[str, Any]:
    c = ctx(request)
    declared = int(request.headers.get("content-length", "0") or 0)
    if declared > c.settings.max_chunk_size:
        raise HTTPException(413, f"chunk exceeds {c.settings.max_chunk_size} bytes")
    with c.db.session() as s:
        row = _upload(s, uid, p.user_id)
        if row.status != "open":
            raise HTTPException(409, f"upload is {row.status}")
        if offset != row.received:
            raise HTTPException(
                409, f"offset {offset} != received {row.received} (resume from received)"
            )
        size = row.size
    data = bytearray()
    async for part in request.stream():
        data += part
        if len(data) > c.settings.max_chunk_size:
            raise HTTPException(413, "chunk too large")
    if offset + len(data) > size:
        raise HTTPException(413, "chunk beyond declared size")
    with c.db.session() as s:
        locked = s.get(Upload, uid, with_for_update=True)
        if locked is None:
            raise HTTPException(404, "upload not found")
        if locked.received != offset:
            raise HTTPException(
                409, f"offset {offset} != received {locked.received} (concurrent upload)"
            )
        with (c.uploads_dir / f"{uid}.part").open("r+b") as handle:
            handle.seek(offset)
            handle.write(data)
        locked.received = offset + len(data)
        return {"upload_id": uid, "received": locked.received}


@router.post("/uploads/{uid}/complete")
def complete_upload(
    uid: str, request: Request, p: Principal = require(Perm.IMAGE_UPLOAD)
) -> dict[str, Any]:
    c = ctx(request)
    failure: str | None = None
    with c.db.session() as s:
        row = _upload(s, uid, p.user_id)
        if row.status == "complete":
            return upload_out(row)
        if row.received != row.size:
            raise HTTPException(409, f"received {row.received} of {row.size} bytes")
        try:
            blob = c.store.put_file(c.uploads_dir / f"{uid}.part", expected_sha256=row.sha256)
        except ValueError as exc:
            row.status, failure = "failed", str(exc)
            audit.record(s, p.actor, "upload.hash_mismatch", "upload", uid, {}, client_ip(request))
        else:
            row.status, row.blob = "complete", blob
            audit.record(
                s, p.actor, "upload.complete", "upload", uid, {"blob": blob}, client_ip(request)
            )
            return upload_out(row)
    raise HTTPException(422, failure)


def completed_blob(s: OrmSession, uid: str, kind: str, owner: str) -> tuple[str, str]:
    row = _upload(s, uid, owner)
    if row.kind != kind or row.status != "complete" or row.blob is None:
        raise HTTPException(409, f"upload must be a completed '{kind}' upload")
    return row.blob, row.format


def image_out(img: Image, author: str | None = None) -> dict[str, Any]:
    return {
        "image_id": img.id,
        "blob": img.blob,
        "format": img.format,
        "geometry": img.geometry,
        "dtype": img.dtype,
        "shape": [img.n_bscans, img.rows, img.cols],
        "case_label": img.case_label,
        "dataset_id": img.dataset_id,
        "created_at": img.created_at,
        "created_by": author or img.created_by,
    }


@router.post("/images", status_code=201)
def create_image(
    body: ImageCreate, request: Request, p: Principal = require(Perm.IMAGE_UPLOAD)
) -> dict[str, Any]:
    c = ctx(request)
    pseudonym = None
    if body.subject_pseudonym:
        try:
            pseudonym = check_pseudonym(body.subject_pseudonym)
        except PseudonymError as exc:
            raise HTTPException(422, str(exc)) from exc
    with c.db.session() as s:
        blob, fmt = completed_blob(s, body.upload_id, "image", p.user_id)
        if body.dataset_id and s.get(Dataset, body.dataset_id) is None:
            raise HTTPException(422, "unknown dataset")
    image_id = "img-" + blob.removeprefix("sha256:")[:20]
    with c.db.session() as s:
        existing = s.get(Image, image_id)
        if existing is not None:
            return image_out(existing) | {"deduplicated": True}
    array, geometry, dtype = c.read_blob_volume(blob, fmt)
    with c.db.session() as s:
        img = Image(
            id=image_id,
            blob=blob,
            format=fmt,
            geometry=geometry,
            dtype=dtype,
            n_bscans=int(array.shape[0]),
            rows=int(array.shape[1]),
            cols=int(array.shape[2]),
            case_label=body.case_label or image_id,
            dataset_id=body.dataset_id,
            created_by=p.user_id,
        )
        s.add(img)
        s.flush()
        audit.record(
            s,
            p.actor,
            "image.create",
            "image",
            image_id,
            {"blob": blob, "shape_zyx": list(array.shape)},
            client_ip(request),
        )
        if pseudonym:
            s.add(
                ImageSubject(
                    image_id=image_id,
                    pseudonym=pseudonym,
                    reason="set at upload",
                    actor_id=p.user_id,
                )
            )
            audit.record(
                s,
                p.actor,
                "image.subject_set",
                "image",
                image_id,
                {"via": "upload"},
                client_ip(request),
            )
        return image_out(img) | {"subject_pseudonym": pseudonym}


def get_image(s: OrmSession, image_id: str) -> Image:
    img = s.get(Image, image_id)
    if img is None:
        raise HTTPException(404, "image not found")
    return img


@router.get("/images")
def list_images(
    request: Request,
    q: str = Query(default="", max_length=80),
    limit: int = Query(default=25, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _: Principal = require(Perm.IMAGE_READ),
) -> dict[str, Any]:
    with ctx(request).db.session() as s:
        cond = or_(Image.case_label.ilike(f"%{q}%"), Image.id.ilike(f"%{q}%")) if q else true()
        total = s.execute(select(func.count()).select_from(Image).where(cond)).scalar_one()
        rows = s.execute(
            select(Image, User.username)
            .join(User, User.id == Image.created_by)
            .where(cond)
            .order_by(Image.created_at.desc())
            .limit(limit)
            .offset(offset)
        ).all()
        ids = [img.id for img, _ in rows]
        n_pred = dict(
            s.execute(
                select(Prediction.image_id, func.count())
                .where(Prediction.image_id.in_(ids))
                .group_by(Prediction.image_id)
            ).all()
        )
        n_ann = dict(
            s.execute(
                select(Annotation.image_id, func.count())
                .where(Annotation.image_id.in_(ids))
                .group_by(Annotation.image_id)
            ).all()
        )
        items = [
            image_out(img, author)
            | {"subject_pseudonym": subject_of(s, img.id)}
            | {"predictions": n_pred.get(img.id, 0), "annotations": n_ann.get(img.id, 0)}
            for img, author in rows
        ]
        return {"items": items, "total": total, "limit": limit, "offset": offset}


@router.get("/images/{image_id}")
def image_detail(
    image_id: str, request: Request, _: Principal = require(Perm.IMAGE_READ)
) -> dict[str, Any]:
    with ctx(request).db.session() as s:
        img = get_image(s, image_id)
        author = s.get(User, img.created_by)
        preds = (
            s.execute(
                select(Prediction)
                .where(Prediction.image_id == image_id)
                .order_by(Prediction.created_at.desc())
            )
            .scalars()
            .all()
        )
        anns = (
            s.execute(
                select(Annotation)
                .where(Annotation.image_id == image_id)
                .order_by(Annotation.created_at.desc())
            )
            .scalars()
            .all()
        )
        status = {}
        for a in anns:
            ev = s.execute(
                select(AnnotationEvent.status)
                .where(AnnotationEvent.annotation_id == a.id)
                .order_by(AnnotationEvent.seq.desc())
                .limit(1)
            ).scalar()
            status[a.id] = ev
        return image_out(img, author.username if author else None) | {
            "subject_pseudonym": subject_of(s, image_id),
            "predictions": [
                {
                    "prediction_id": pr.id,
                    "model_version": pr.model_version,
                    "n_samples": pr.n_samples,
                    "created_at": pr.created_at,
                }
                for pr in preds
            ],
            "annotations": [
                {
                    "annotation_id": a.id,
                    "status": status[a.id],
                    "created_at": a.created_at,
                    "parent_prediction_id": a.parent_prediction_id,
                    "parent_annotation_id": a.parent_annotation_id,
                }
                for a in anns
            ],
        }


@router.get("/images/{image_id}/bscans/{k}.png")
def bscan_png(
    image_id: str, k: int, request: Request, _: Principal = require(Perm.IMAGE_READ)
) -> Response:
    c = ctx(request)
    with c.db.session() as s:
        img = get_image(s, image_id)
        blob, fmt, n = img.blob, img.format, img.n_bscans
    if not 0 <= k < n:
        raise HTTPException(404, f"B-scan {k} outside 0..{n - 1}")
    data = png_bytes(window_intensity(c.array(blob, fmt)[k]))
    return Response(data, media_type="image/png", headers=IMMUTABLE_CACHE)


@router.get("/images/{image_id}/file")
def image_file(
    image_id: str, request: Request, p: Principal = require(Perm.IMAGE_READ)
) -> StreamingResponse:
    c = ctx(request)
    with c.db.session() as s:
        img = get_image(s, image_id)
        audit.record(s, p.actor, "image.download", "image", image_id, {}, client_ip(request))
        blob, name = img.blob, f"{image_id}.{img.format}"
    return blob_response(c.store, blob, name)


@router.put("/images/{image_id}/subject")
def set_subject(
    image_id: str, body: SubjectBody, request: Request, p: Principal = require(Perm.SUBJECT_ASSIGN)
) -> dict[str, Any]:
    """Record the image's patient pseudonym. Corrections append a new row (history kept)."""
    try:
        pseudonym = check_pseudonym(body.pseudonym)
    except PseudonymError as exc:
        raise HTTPException(422, str(exc)) from exc
    with ctx(request).db.session() as s:
        get_image(s, image_id)
        previous = subject_of(s, image_id)
        if previous and not body.reason.strip():
            raise HTTPException(422, "changing an existing pseudonym requires a reason")
        s.add(
            ImageSubject(
                image_id=image_id,
                pseudonym=pseudonym,
                reason=body.reason.strip(),
                actor_id=p.user_id,
            )
        )
        audit.record(
            s,
            p.actor,
            "image.subject_set",
            "image",
            image_id,
            {"changed": previous is not None, "reason": body.reason.strip()[:200]},
            client_ip(request),
        )
        history = s.execute(
            select(ImageSubject, User.username)
            .join(User, User.id == ImageSubject.actor_id)
            .where(ImageSubject.image_id == image_id)
            .order_by(ImageSubject.seq)
        ).all()
        return {
            "subject_pseudonym": pseudonym,
            "history": [
                {"pseudonym": r.pseudonym, "reason": r.reason, "by": u, "at": r.created_at}
                for r, u in history
            ],
        }
