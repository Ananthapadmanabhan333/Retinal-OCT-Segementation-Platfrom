"""FastAPI application (development slice, ADR-0017)."""

from __future__ import annotations

import hmac
import json
import re
import shutil
import tempfile
from pathlib import Path
from typing import Annotated, Any

import numpy as np
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from rls_api import API_PREFIX, API_VERSION
from rls_api.db import Database, new_id, now
from rls_api.inference import DISCLAIMERS, ModelService
from rls_api.settings import Settings
from rls_api.store import BlobStore
from rls_api.volumes import (
    VolumeError,
    decode_labels,
    encode_labels,
    read_volume,
    same_geometry,
    write_volume,
)

USER_RE = re.compile(r"^[A-Za-z0-9._@-]{1,64}$")
STATUS_ORDER = ("draft", "submitted", "approved")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class UploadCreate(_Strict):
    size: int = Field(gt=0)
    sha256: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    kind: str = Field(pattern=r"^(image|annotation)$")
    format: str = Field(pattern=r"^(nrrd|nii|nii\.gz|mha|tif|tiff|png)$")


class ImageCreate(_Strict):
    upload_id: str


class PredictionCreate(_Strict):
    n_samples: int = Field(default=10, ge=2)
    seed: int = Field(default=0, ge=0)


class AnnotationCreate(_Strict):
    upload_id: str
    parent_prediction_id: str | None = None
    parent_annotation_id: str | None = None
    note: str = Field(default="", max_length=2000)


class ReviewAction(_Strict):
    statement: str = Field(default="", max_length=2000)


def _actor(
    request: Request,
    x_rls_api_key: Annotated[str | None, Header()] = None,
    x_rls_user: Annotated[str | None, Header()] = None,
) -> str:
    """Authenticate the static API key and return the self-declared user (ADR-0017)."""
    settings: Settings = request.app.state.settings
    if not x_rls_api_key or not hmac.compare_digest(x_rls_api_key, settings.api_key):
        raise HTTPException(401, "missing or invalid API key")
    if not x_rls_user or not USER_RE.match(x_rls_user):
        raise HTTPException(400, "X-RLS-User header required (letters, digits, . _ @ -; max 64)")
    return x_rls_user


# Module level so FastAPI can resolve the (postponed) annotation by name.
User = Annotated[str, Depends(_actor)]


def create_app(settings: Settings, model: ModelService | None = None) -> FastAPI:
    app = FastAPI(
        title="RLS API (development slice)",
        version=API_VERSION,
        docs_url=f"{API_PREFIX}/docs",
        openapi_url=f"{API_PREFIX}/openapi.json",
    )
    store = BlobStore(settings.data_dir / "blobs")
    db = Database(settings.data_dir / "rls_api.sqlite3")
    uploads_dir = settings.data_dir / "uploads"
    uploads_dir.mkdir(parents=True, exist_ok=True)
    work_dir = settings.data_dir / "work"
    work_dir.mkdir(parents=True, exist_ok=True)
    service = (
        model
        if model is not None
        else (
            ModelService(settings.model_manifest, settings.device)
            if settings.model_manifest
            else None
        )
    )
    app.state.db, app.state.store, app.state.model = db, store, service
    app.state.settings = settings

    @app.exception_handler(HTTPException)
    async def _http_error(_: Request, exc: HTTPException) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": _reason(exc.status_code), "detail": exc.detail},
        )

    @app.exception_handler(Exception)
    async def _unexpected(_: Request, exc: Exception) -> JSONResponse:
        return JSONResponse(
            status_code=500, content={"error": "internal_error", "detail": type(exc).__name__}
        )

    def require_model() -> ModelService:
        if service is None:
            raise HTTPException(
                503, "no model configured (set RLS_API_MODEL to a best.json manifest)"
            )
        return service

    # --- health / model -------------------------------------------------------------------
    @app.get(f"{API_PREFIX}/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "api_version": API_VERSION,
            "model_loaded": service is not None,
            "research_only": True,
            "development_backend": True,
        }

    @app.get(f"{API_PREFIX}/models/current")
    def model_info(_: User) -> dict[str, Any]:
        return require_model().info()

    # --- uploads (chunked, resumable, hash-verified) -------------------------------------
    @app.post(f"{API_PREFIX}/uploads", status_code=201)
    def create_upload(body: UploadCreate, user: User) -> dict[str, Any]:
        if body.size > settings.max_upload_size:
            raise HTTPException(413, f"upload exceeds {settings.max_upload_size} bytes")
        uid = new_id("upl")
        with db.tx() as conn:
            conn.execute(
                "INSERT INTO uploads (upload_id, kind, format, size, sha256, received, status, "
                "actor, created_utc) "
                "VALUES (?,?,?,?,?,0,'open',?,?)",
                (uid, body.kind, body.format, body.size, body.sha256, user, now()),
            )
            db.audit(
                conn, user, "upload.create", "upload", uid, {"size": body.size, "kind": body.kind}
            )
        (uploads_dir / f"{uid}.part").touch()
        return {
            "upload_id": uid,
            "chunk_size": settings.chunk_size,
            "max_chunk_size": settings.max_chunk_size,
            "received": 0,
        }

    def _upload(uid: str) -> dict[str, Any]:
        row = db.one("SELECT * FROM uploads WHERE upload_id=?", uid)
        if row is None:
            raise HTTPException(404, "upload not found")
        return row

    @app.get(f"{API_PREFIX}/uploads/{{uid}}")
    def upload_status(uid: str, _: User) -> dict[str, Any]:
        row = _upload(uid)
        return {
            k: row[k] for k in ("upload_id", "kind", "format", "size", "received", "status", "blob")
        }

    @app.put(f"{API_PREFIX}/uploads/{{uid}}")
    async def upload_chunk(uid: str, offset: int, request: Request, user: User) -> dict[str, Any]:
        row = _upload(uid)
        if row["actor"] != user:
            raise HTTPException(403, "upload belongs to another user")
        if row["status"] != "open":
            raise HTTPException(409, f"upload is {row['status']}")
        declared = int(request.headers.get("content-length", "0"))
        if declared > settings.max_chunk_size:
            raise HTTPException(413, f"chunk exceeds {settings.max_chunk_size} bytes")
        if offset != row["received"]:
            raise HTTPException(
                409, f"offset {offset} != received {row['received']} (resume from received)"
            )
        data = await request.body()
        if len(data) > settings.max_chunk_size or offset + len(data) > row["size"]:
            raise HTTPException(413, "chunk too large or beyond declared size")
        with (uploads_dir / f"{uid}.part").open("r+b") as handle:
            handle.seek(offset)
            handle.write(data)
        received = offset + len(data)
        with db.lock:
            db.conn.execute("UPDATE uploads SET received=? WHERE upload_id=?", (received, uid))
        return {"upload_id": uid, "received": received}

    @app.post(f"{API_PREFIX}/uploads/{{uid}}/complete")
    def complete_upload(uid: str, user: User) -> dict[str, Any]:
        row = _upload(uid)
        if row["status"] == "complete":
            return {"upload_id": uid, "blob": row["blob"], "status": "complete"}
        if row["received"] != row["size"]:
            raise HTTPException(409, f"received {row['received']} of {row['size']} bytes")
        part = uploads_dir / f"{uid}.part"
        try:
            blob = store.put_file(part, expected_sha256=row["sha256"])
        except ValueError as exc:
            with db.tx() as conn:
                conn.execute("UPDATE uploads SET status='failed' WHERE upload_id=?", (uid,))
                db.audit(conn, user, "upload.hash_mismatch", "upload", uid, {})
            raise HTTPException(422, str(exc)) from exc
        with db.tx() as conn:
            conn.execute(
                "UPDATE uploads SET status='complete', blob=? WHERE upload_id=?", (blob, uid)
            )
            db.audit(conn, user, "upload.complete", "upload", uid, {"blob": blob})
        return {"upload_id": uid, "blob": blob, "status": "complete"}

    def _completed_blob(uid: str, kind: str, user: str) -> tuple[str, str]:
        row = _upload(uid)
        if row["kind"] != kind or row["status"] != "complete" or row["actor"] != user:
            raise HTTPException(409, f"upload must be a completed '{kind}' upload of the same user")
        return str(row["blob"]), str(row["format"])

    def _read(blob: str, fmt: str) -> tuple[np.ndarray[Any, Any], dict[str, Any], str]:
        """Read a stored blob; the client-declared format gives SimpleITK its file extension."""
        with tempfile.TemporaryDirectory(dir=work_dir) as tmp:
            tmp_path = Path(tmp) / f"volume.{fmt}"
            shutil.copyfile(store.path(blob), tmp_path)
            try:
                return read_volume(tmp_path)
            except VolumeError as exc:
                raise HTTPException(422, str(exc)) from exc

    # --- images ------------------------------------------------------------------------
    @app.post(f"{API_PREFIX}/images", status_code=201)
    def create_image(body: ImageCreate, user: User) -> dict[str, Any]:
        blob, fmt = _completed_blob(body.upload_id, "image", user)
        image_id = "img-" + blob.removeprefix("sha256:")[:16]
        existing = db.one("SELECT * FROM images WHERE image_id=?", image_id)
        if existing:
            return _image_out(existing) | {"deduplicated": True}
        array, geometry, dtype = _read(blob, fmt)
        with db.tx() as conn:
            conn.execute(
                "INSERT INTO images VALUES (?,?,?,?,?,?,?)",
                (image_id, blob, fmt, json.dumps(geometry), dtype, now(), user),
            )
            db.audit(
                conn,
                user,
                "image.create",
                "image",
                image_id,
                {"blob": blob, "shape_zyx": list(array.shape)},
            )
        return _image_out(db.one("SELECT * FROM images WHERE image_id=?", image_id) or {})

    def _image(image_id: str) -> dict[str, Any]:
        row = db.one("SELECT * FROM images WHERE image_id=?", image_id)
        if row is None:
            raise HTTPException(404, "image not found")
        return row

    @app.get(f"{API_PREFIX}/images/{{image_id}}")
    def get_image(image_id: str, _: User) -> dict[str, Any]:
        return _image_out(_image(image_id))

    # --- predictions -----------------------------------------------------------------------
    @app.post(f"{API_PREFIX}/images/{{image_id}}/predictions", status_code=201)
    def predict(image_id: str, body: PredictionCreate, user: User) -> dict[str, Any]:
        svc = require_model()
        if body.n_samples > settings.max_mc_samples:
            raise HTTPException(422, f"n_samples must be <= {settings.max_mc_samples}")
        img = _image(image_id)
        array, _, _ = _read(img["blob"], img["format"])
        result = svc.predict(array, body.n_samples, body.seed)
        blobs = {}
        with tempfile.TemporaryDirectory(dir=work_dir) as tmp:
            for name, arr in (
                ("labels", encode_labels(result.labels)),
                ("entropy", result.entropy),
                ("mi", result.mutual_information),
            ):
                path = Path(tmp) / f"{name}.nrrd"
                write_volume(arr, json.loads(img["geometry"]), path)
                blobs[name] = store.put_file(path)
        pid = new_id("pred")
        metadata = {
            "model": svc.info(),
            "n_samples": body.n_samples,
            "seed": body.seed,
            "inference_seconds": round(result.seconds, 3),
            "per_bscan": result.per_bscan,
            "uncertainty_score": (
                "predictive entropy / ln(C), range 0..1 (also: mutual information / ln(C))"
            ),
            "geometry_preserved_from_image": True,
            "disclaimers": list(DISCLAIMERS),
        }
        with db.tx() as conn:
            conn.execute(
                "INSERT INTO predictions VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (
                    pid,
                    image_id,
                    svc.version,
                    svc.manifest.weights_sha256,
                    body.n_samples,
                    blobs["labels"],
                    blobs["entropy"],
                    blobs["mi"],
                    json.dumps(metadata),
                    now(),
                    user,
                ),
            )
            db.audit(
                conn,
                user,
                "prediction.create",
                "prediction",
                pid,
                {"image_id": image_id, "model_version": svc.version, "n_samples": body.n_samples},
            )
        return _prediction_out(db.one("SELECT * FROM predictions WHERE prediction_id=?", pid) or {})

    def _prediction(pid: str) -> dict[str, Any]:
        row = db.one("SELECT * FROM predictions WHERE prediction_id=?", pid)
        if row is None:
            raise HTTPException(404, "prediction not found")
        return row

    @app.get(f"{API_PREFIX}/predictions/{{pid}}")
    def get_prediction(pid: str, _: User) -> dict[str, Any]:
        return _prediction_out(_prediction(pid))

    @app.get(f"{API_PREFIX}/predictions/{{pid}}/labels")
    def prediction_labels(pid: str, _: User) -> FileResponse:
        return _file(store, _prediction(pid)["labels_blob"], f"{pid}_labels.nrrd")

    @app.get(f"{API_PREFIX}/predictions/{{pid}}/uncertainty")
    def prediction_uncertainty(pid: str, _: User, kind: str = "entropy") -> FileResponse:
        row = _prediction(pid)
        if kind not in ("entropy", "mutual_information"):
            raise HTTPException(422, "kind must be entropy or mutual_information")
        return _file(
            store,
            row["entropy_blob"] if kind == "entropy" else row["mi_blob"],
            f"{pid}_{kind}.nrrd",
        )

    # --- annotations (immutable versions + review events) ----------------------------------
    @app.post(f"{API_PREFIX}/images/{{image_id}}/annotations", status_code=201)
    def create_annotation(image_id: str, body: AnnotationCreate, user: User) -> dict[str, Any]:
        img = _image(image_id)
        if body.parent_prediction_id:
            p = _prediction(body.parent_prediction_id)
            if p["image_id"] != image_id:
                raise HTTPException(422, "parent prediction belongs to another image")
        if (
            body.parent_annotation_id
            and _annotation(body.parent_annotation_id)["image_id"] != image_id
        ):
            raise HTTPException(422, "parent annotation belongs to another image")
        blob, fmt = _completed_blob(body.upload_id, "annotation", user)
        array, geometry, _ = _read(blob, fmt)
        problems = same_geometry(json.loads(img["geometry"]), geometry)
        if problems:
            raise HTTPException(
                422, "annotation geometry does not match the image: " + "; ".join(problems)
            )
        n_bands = len(require_model().manifest.label_mapping) if service else 6
        try:
            bands = decode_labels(array, n_bands)
        except VolumeError as exc:
            raise HTTPException(422, str(exc)) from exc
        summary = {
            "labelled_fraction": float(np.mean(bands != 255)),
            "band_pixels": {str(b): int(np.sum(bands == b)) for b in range(n_bands)},
        }
        aid = new_id("ann")
        with db.tx() as conn:
            conn.execute(
                "INSERT INTO annotations VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    aid,
                    image_id,
                    body.parent_prediction_id,
                    body.parent_annotation_id,
                    blob,
                    user,
                    body.note,
                    now(),
                    json.dumps(summary),
                ),
            )
            conn.execute(
                "INSERT INTO annotation_events "
                "(annotation_id, status, actor, statement, created_utc) "
                "VALUES (?,?,?,?,?)",
                (aid, "draft", user, "", now()),
            )
            db.audit(
                conn,
                user,
                "annotation.create",
                "annotation",
                aid,
                {
                    "image_id": image_id,
                    "parent_prediction_id": body.parent_prediction_id,
                    "parent_annotation_id": body.parent_annotation_id,
                    "blob": blob,
                },
            )
        return _annotation_out(_annotation(aid))

    def _annotation(aid: str) -> dict[str, Any]:
        row = db.one("SELECT * FROM annotations WHERE annotation_id=?", aid)
        if row is None:
            raise HTTPException(404, "annotation not found")
        return row

    def _annotation_out(row: dict[str, Any]) -> dict[str, Any]:
        events = db.all(
            "SELECT status, actor, statement, created_utc FROM annotation_events "
            "WHERE annotation_id=? ORDER BY seq",
            row["annotation_id"],
        )
        return {
            **{
                k: row[k]
                for k in (
                    "annotation_id",
                    "image_id",
                    "parent_prediction_id",
                    "parent_annotation_id",
                    "labels_blob",
                    "author",
                    "note",
                    "created_utc",
                )
            },
            "summary": json.loads(row["summary"]),
            "status": events[-1]["status"],
            "events": events,
            "governance_note": (
                "Development backend: user identity is self-declared (ADR-0017); "
                "approvals here are not governance-grade."
            ),
        }

    @app.get(f"{API_PREFIX}/images/{{image_id}}/annotations")
    def list_annotations(image_id: str, _: User) -> list[dict[str, Any]]:
        _image(image_id)
        return [
            _annotation_out(r)
            for r in db.all(
                "SELECT * FROM annotations WHERE image_id=? ORDER BY created_utc", image_id
            )
        ]

    @app.get(f"{API_PREFIX}/annotations/{{aid}}")
    def get_annotation(aid: str, _: User) -> dict[str, Any]:
        return _annotation_out(_annotation(aid))

    @app.get(f"{API_PREFIX}/annotations/{{aid}}/labels")
    def annotation_labels(aid: str, _: User) -> FileResponse:
        return _file(store, _annotation(aid)["labels_blob"], f"{aid}_labels.nrrd")

    def _transition(aid: str, target: str, user: str, statement: str) -> dict[str, Any]:
        row = _annotation(aid)
        current = _annotation_out(row)["status"]
        allowed = {"submitted": "draft", "approved": "submitted"}
        if current != allowed[target]:
            raise HTTPException(409, f"cannot move from '{current}' to '{target}'")
        if target == "submitted" and user != row["author"]:
            raise HTTPException(403, "only the author can submit")
        if target == "approved":
            if user == row["author"]:
                raise HTTPException(
                    403, "approval requires a reviewer other than the author (two-person rule)"
                )
            if len(statement.strip()) < 10:
                raise HTTPException(422, "approval requires a statement (>= 10 characters)")
        with db.tx() as conn:
            conn.execute(
                "INSERT INTO annotation_events "
                "(annotation_id, status, actor, statement, created_utc) "
                "VALUES (?,?,?,?,?)",
                (aid, target, user, statement, now()),
            )
            db.audit(conn, user, f"annotation.{target}", "annotation", aid, {})
        return _annotation_out(_annotation(aid))

    @app.post(f"{API_PREFIX}/annotations/{{aid}}/submit")
    def submit(aid: str, body: ReviewAction, user: User) -> dict[str, Any]:
        return _transition(aid, "submitted", user, body.statement)

    @app.post(f"{API_PREFIX}/annotations/{{aid}}/approve")
    def approve(aid: str, body: ReviewAction, user: User) -> dict[str, Any]:
        return _transition(aid, "approved", user, body.statement)

    @app.get(f"{API_PREFIX}/audit/verify")
    def verify(_: User) -> dict[str, Any]:
        return db.verify_audit()

    return app


def _reason(code: int) -> str:
    return {
        400: "bad_request",
        401: "unauthorized",
        403: "forbidden",
        404: "not_found",
        409: "conflict",
        413: "too_large",
        422: "invalid",
        503: "unavailable",
    }.get(code, "error")


def _file(store: BlobStore, blob: str, name: str) -> FileResponse:
    return FileResponse(
        store.path(blob),
        media_type="application/octet-stream",
        filename=name,
        headers={"X-RLS-Content-SHA256": blob},
    )


def _image_out(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "image_id": row["image_id"],
        "blob": row["blob"],
        "geometry": json.loads(row["geometry"]),
        "dtype": row["dtype"],
        "created_utc": row["created_utc"],
    }


def _prediction_out(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "prediction_id": row["prediction_id"],
        "image_id": row["image_id"],
        "model_version": row["model_version"],
        "weights_sha256": row["weights_sha256"],
        "n_samples": row["n_samples"],
        "created_utc": row["created_utc"],
        "labels_blob": row["labels_blob"],
        "entropy_blob": row["entropy_blob"],
        "mi_blob": row["mi_blob"],
        "metadata": json.loads(row["metadata"]),
    }
