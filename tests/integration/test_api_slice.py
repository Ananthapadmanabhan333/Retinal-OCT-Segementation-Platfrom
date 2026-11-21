"""End-to-end tests: ADR-0017 development API + the Slicer client library (stdlib).

A real uvicorn server runs on a random 127.0.0.1 port with an UNTRAINED tiny test model on
CPU. Input volumes are synthetic phantoms. Predictions are meaningless by construction; the
tests check software behaviour (transport, geometry, provenance, review rules, errors).
"""

from __future__ import annotations

import json
import socket
import sqlite3
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import SimpleITK as sitk  # noqa: N813
import uvicorn

from RetinaLayerSegLib import layers
from RetinaLayerSegLib.client import ApiError, RlsClient, TransportError
from RetinaLayerSegLib.synthetic import phantom
from rls_api.app import create_app
from rls_api.db import Database
from rls_api.devtools import make_untrained_checkpoint
from rls_api.settings import Settings, SettingsError
from rls_api.volumes import IGNORE, decode_labels, encode_labels, same_geometry

REPO = Path(__file__).resolve().parents[2]
KEY = "test-key-" + "x" * 20


class Live:
    def __init__(self, url: str, data_dir: Path, app: Any) -> None:
        self.url, self.data_dir, self.app = url, data_dir, app

    def client(self, user: str = "alice", key: str = KEY, **kw: Any) -> RlsClient:
        return RlsClient(self.url, key, user, **kw)


def _serve(settings: Settings) -> Iterator[Live]:
    app = create_app(settings)
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=settings.port, log_level="warning")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 30
    while not server.started:
        assert time.time() < deadline, "server did not start"
        time.sleep(0.05)
    try:
        yield Live(f"http://127.0.0.1:{settings.port}", settings.data_dir, app)
    finally:
        server.should_exit = True
        thread.join(10)


def _port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture(scope="module")
def manifest(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return make_untrained_checkpoint(tmp_path_factory.mktemp("model"), REPO)


@pytest.fixture(scope="module")
def live(tmp_path_factory: pytest.TempPathFactory, manifest: Path) -> Iterator[Live]:
    settings = Settings(
        data_dir=tmp_path_factory.mktemp("api"),
        api_key=KEY,
        model_manifest=manifest,
        port=_port(),
        device="cpu",
        chunk_size=4096,  # force many chunks
        max_chunk_size=8192,
        max_upload_size=4 * 2**20,
        max_mc_samples=8,
    )
    yield from _serve(settings)


def _volume(
    tmp: Path, name: str = "vol.nrrd", z: int = 3, seed: int = 0
) -> tuple[Path, sitk.Image]:
    img, _, info = phantom(z, 128, 96, seed=seed)
    image = sitk.GetImageFromArray(img)
    image.SetSpacing(info["spacing_xyz_mm"])
    image.SetOrigin(info["origin_xyz_mm"])
    image.SetDirection((0.0, 1.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, -1.0))  # non-identity
    path = tmp / name
    sitk.WriteImage(image, str(path), True)
    return path, image


def _like(reference: sitk.Image, array: np.ndarray, path: Path) -> Path:
    out = sitk.GetImageFromArray(array)
    out.CopyInformation(reference)
    sitk.WriteImage(out, str(path), True)
    return path


# --- full workflow -------------------------------------------------------------------------
def test_full_workflow_preserves_geometry_and_provenance(live: Live, tmp_path: Path) -> None:
    alice, bob = live.client("alice"), live.client("bob")
    assert alice.health()["research_only"] is True
    info = alice.model_info()
    assert info["trained_on_dataset"] == "none@untrained-test-model"
    assert info["label_mapping"] == {
        str(i): b for i, b in enumerate(["vitreous", "ilm_opl", "opl_isos", "os", "rpe", "sub_rpe"])
    }
    assert any("not clinical certainty" in d for d in info["disclaimers"])

    path, ref = _volume(tmp_path)
    seen: list[int] = []
    image = alice.upload_image(path, progress=lambda done, total: seen.append(done))
    assert len(seen) > 5 and seen[-1] == path.stat().st_size  # chunked
    geo = image["geometry"]
    assert geo["spacing_xyz"] == pytest.approx(list(ref.GetSpacing()))
    assert geo["origin_xyz"] == pytest.approx(list(ref.GetOrigin()))
    assert geo["direction"] == pytest.approx(list(ref.GetDirection()))
    assert geo["calibration_verified"] is False
    # Same content -> same image (content addressed, de-duplicated).
    again = alice.upload_image(path)
    assert again["image_id"] == image["image_id"] and again.get("deduplicated") is True

    pred = alice.predict(image["image_id"], n_samples=3, seed=7)
    meta = pred["metadata"]
    assert pred["model_version"] == info["model_version"]
    assert meta["n_samples"] == 3 and meta["seed"] == 7 and len(meta["per_bscan"]) == 3
    assert alice.get_prediction(pred["prediction_id"])["prediction_id"] == pred["prediction_id"]

    labels = sitk.ReadImage(
        str(alice.download_prediction_labels(pred["prediction_id"], tmp_path / "l.nrrd"))
    )
    for kind in ("entropy", "mutual_information"):
        unc = sitk.ReadImage(
            str(alice.download_uncertainty(pred["prediction_id"], tmp_path / f"{kind}.nrrd", kind))
        )
        arr = sitk.GetArrayFromImage(unc)
        assert arr.shape == (3, 128, 96) and arr.min() >= 0 and arr.max() <= 1 + 1e-6
        assert unc.GetDirection() == pytest.approx(ref.GetDirection())
    for img in (labels,):
        assert img.GetSpacing() == pytest.approx(ref.GetSpacing())
        assert img.GetOrigin() == pytest.approx(ref.GetOrigin())
        assert img.GetDirection() == pytest.approx(ref.GetDirection())
    encoded = sitk.GetArrayFromImage(labels)
    assert set(np.unique(encoded).tolist()) <= set(range(1, 7))  # every pixel labelled

    # Expert correction: erase a patch (-> unlabelled) and move pixels between bands.
    edited = encoded.copy()
    edited[0, :8, :8] = 0
    edited[1, 60:64, :] = 3
    ann_path = _like(labels, edited, tmp_path / "ann.nrrd")
    ann = alice.create_annotation(
        image["image_id"],
        ann_path,
        parent_prediction_id=pred["prediction_id"],
        note="moved OPL boundary on B-scan 1",
    )
    assert ann["status"] == "draft" and ann["author"] == "alice"
    assert ann["summary"]["labelled_fraction"] == pytest.approx(1 - 64 / edited.size)
    with pytest.raises(ApiError) as exc:
        bob.submit_annotation(ann["annotation_id"])
    assert exc.value.status == 403  # only the author submits
    assert alice.submit_annotation(ann["annotation_id"])["status"] == "submitted"
    with pytest.raises(ApiError) as exc:
        alice.approve_annotation(ann["annotation_id"], "I approve my own work")
    assert exc.value.status == 403  # two-person rule
    with pytest.raises(ApiError) as exc:
        bob.approve_annotation(ann["annotation_id"], "ok")
    assert exc.value.status == 422  # statement required
    approved = bob.approve_annotation(ann["annotation_id"], "Reviewed every edited B-scan")
    assert [e["status"] for e in approved["events"]] == ["draft", "submitted", "approved"]
    assert approved["events"][-1]["actor"] == "bob"
    with pytest.raises(ApiError) as exc:
        bob.approve_annotation(ann["annotation_id"], "approve twice is a conflict")
    assert exc.value.status == 409

    stored = sitk.ReadImage(
        str(alice.download_annotation_labels(ann["annotation_id"], tmp_path / "s.nrrd"))
    )
    assert np.array_equal(sitk.GetArrayFromImage(stored), edited)

    # Corrections build a version chain.
    child = alice.create_annotation(
        image["image_id"], ann_path, parent_annotation_id=ann["annotation_id"]
    )
    assert child["parent_annotation_id"] == ann["annotation_id"]
    assert len(alice.list_annotations(image["image_id"])) == 2
    assert alice.verify_audit()["valid"] is True


# --- errors --------------------------------------------------------------------------------
def test_authentication_and_identity_errors(live: Live) -> None:
    with pytest.raises(ApiError) as exc:
        live.client(key="wrong-key-123456789012").model_info()
    assert exc.value.status == 401 and "API key" in exc.value.user_message
    with pytest.raises(ApiError) as exc:
        live.client(user="bad user!").model_info()
    assert exc.value.status == 400
    assert live.client(key="wrong-key-123456789012").health()["status"] == "ok"  # health is open


def test_upload_validation(live: Live, tmp_path: Path) -> None:
    c = live.client()
    path, _ = _volume(tmp_path)
    with pytest.raises(ValueError, match="unsupported"):
        c.upload_file(tmp_path / "x.jpg", "image")
    big = tmp_path / "big.nrrd"
    big.write_bytes(b"\0" * (4 * 2**20 + 1))
    with pytest.raises(ApiError) as exc:
        c.upload_file(big, "image")
    assert exc.value.status == 413
    # Declared hash that does not match the bytes -> 422 at completion, upload marked failed.
    body = path.read_bytes()
    created = c._json(
        "POST",
        "/uploads",
        {"size": len(body), "sha256": "sha256:" + "0" * 64, "kind": "image", "format": "nrrd"},
    )
    uid = created["upload_id"]
    for off in range(0, len(body), 8192):
        with c._send("PUT", f"/uploads/{uid}?offset={off}", body[off : off + 8192]) as r:
            r.read()
    with pytest.raises(ApiError) as exc:
        c._json("POST", f"/uploads/{uid}/complete")
    assert exc.value.status == 422
    assert c._json("GET", f"/uploads/{uid}")["status"] == "failed"
    # Not an image at all -> 422 with a readable reason.
    junk = tmp_path / "junk.nrrd"
    junk.write_bytes(b"this is not an image" * 10)
    upload = c.upload_file(junk, "image")
    with pytest.raises(ApiError) as exc:
        c.create_image(upload["upload_id"])
    assert exc.value.status == 422


def test_upload_resumes_after_lost_response(live: Live, tmp_path: Path) -> None:
    """Server received a chunk but the client never saw the answer: client resumes."""
    c = live.client()
    path, _ = _volume(tmp_path, seed=3)
    body = path.read_bytes()
    created = c._json(
        "POST",
        "/uploads",
        {"size": len(body), "sha256": _sha(body), "kind": "image", "format": "nrrd"},
    )
    uid = created["upload_id"]
    with c._send("PUT", f"/uploads/{uid}?offset=0", body[:4096]) as r:
        r.read()
    # A stale client retrying offset 0 gets 409 and the server's received count.
    with pytest.raises(ApiError) as exc:
        c._send("PUT", f"/uploads/{uid}?offset=0", body[:4096])
    assert exc.value.status == 409
    assert c._json("GET", f"/uploads/{uid}")["received"] == 4096
    # The client's upload loop recovers from exactly this situation.
    original = c._send
    calls = {"n": 0}

    def flaky(method: str, p: str, *a: Any, **kw: Any) -> Any:
        if method == "PUT" and calls["n"] == 1:
            calls["n"] += 1
            resp = original(method, p, *a, **kw)  # server stores the chunk ...
            resp.read()
            raise TransportError("simulated lost response")  # ... client never sees it
        if method == "PUT":
            calls["n"] += 1
        return original(method, p, *a, **kw)

    c._send = flaky
    done = c.upload_file(path, "image")
    assert done["status"] == "complete" and calls["n"] > 2


def test_annotation_rejects_mismatched_geometry_and_bad_labels(live: Live, tmp_path: Path) -> None:
    c = live.client()
    path, ref = _volume(tmp_path, seed=5)
    image = c.upload_image(path)
    shape = sitk.GetArrayFromImage(ref).shape
    shifted = sitk.GetImageFromArray(np.ones(shape, np.uint8))
    shifted.CopyInformation(ref)
    shifted.SetOrigin(tuple(o + 1.0 for o in ref.GetOrigin()))
    bad_geo = tmp_path / "shifted.nrrd"
    sitk.WriteImage(shifted, str(bad_geo), True)
    with pytest.raises(ApiError) as exc:
        c.create_annotation(image["image_id"], bad_geo)
    assert exc.value.status == 422 and "origin" in str(exc.value.detail)
    bad_values = _like(ref, np.full(shape, 9, np.uint8), tmp_path / "bad_values.nrrd")
    with pytest.raises(ApiError) as exc:
        c.create_annotation(image["image_id"], bad_values)
    assert exc.value.status == 422 and "band+1" in str(exc.value.detail)
    with pytest.raises(ApiError) as exc:
        c.predict(image["image_id"], n_samples=99)
    assert exc.value.status == 422
    with pytest.raises(ApiError) as exc:
        c.get_prediction("pred-does-not-exist")
    assert exc.value.status == 404


def test_records_are_immutable_and_audit_detects_tampering(live: Live, tmp_path: Path) -> None:
    # Work on a consistent copy so the live server's database stays intact.
    source = sqlite3.connect(live.data_dir / "rls_api.sqlite3")
    copy = tmp_path / "copy.sqlite3"
    with sqlite3.connect(copy) as target:
        source.backup(target)
    source.close()
    db = Database(copy)
    assert db.verify_audit()["records"] > 0
    for table in ("predictions", "annotations", "annotation_events", "images", "audit"):
        with pytest.raises(sqlite3.DatabaseError, match="append-only"):
            db.conn.execute(f"DELETE FROM {table}")  # noqa: S608
    assert db.verify_audit()["valid"] is True
    db.conn.execute("DROP TRIGGER audit_no_update")  # simulate an attacker with file access
    db.conn.execute("UPDATE audit SET actor='mallory' WHERE seq=1")
    result = db.verify_audit()
    assert result["valid"] is False and result["broken_at_seq"] == 1


def test_connection_errors_are_transport_errors() -> None:
    c = RlsClient(f"http://127.0.0.1:{_port()}", KEY, "alice", retries=1, backoff=0.01, timeout=2)
    with pytest.raises(TransportError) as exc:
        c.health()
    assert "Could not reach" in exc.value.user_message
    with pytest.raises(ValueError):
        RlsClient("127.0.0.1:8765", KEY, "alice")


def test_server_without_model_returns_503(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path / "api", api_key=KEY, model_manifest=None, port=_port())
    for live in _serve(settings):
        c = live.client()
        assert c.health()["model_loaded"] is False
        with pytest.raises(ApiError) as exc:
            c.model_info()
        assert exc.value.status == 503


def test_settings_require_key_and_refuse_remote_binding(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RLS_API_KEY", raising=False)
    with pytest.raises(SettingsError, match="RLS_API_KEY"):
        Settings.from_env()
    monkeypatch.setenv("RLS_API_KEY", KEY)
    monkeypatch.setenv("RLS_API_HOST", "0.0.0.0")  # noqa: S104 - testing the refusal
    with pytest.raises(SettingsError, match="refusing"):
        Settings.from_env()
    monkeypatch.setenv("RLS_API_HOST", "127.0.0.1")
    monkeypatch.setenv("RLS_API_DEVICE", "tpu")
    with pytest.raises(SettingsError, match="RLS_API_DEVICE"):
        Settings.from_env()


# --- pure helpers ----------------------------------------------------------------------------
def test_label_transport_encoding_roundtrip() -> None:
    bands = np.array([[0, 5, IGNORE], [2, 3, 4]], np.uint8)
    enc = encode_labels(bands)
    assert enc.tolist() == [[1, 6, 0], [3, 4, 5]]
    assert np.array_equal(decode_labels(enc, 6), bands)
    _, phantom_bands, _ = phantom(2, 64, 48)
    masks = layers.masks_from_encoded(encode_labels(phantom_bands), range(6))
    composed, overlap = layers.encode_from_masks(masks, phantom_bands.shape, 6)
    assert overlap == 0 and np.array_equal(decode_labels(composed, 6), phantom_bands)


def test_same_geometry_tolerance() -> None:
    a = {
        "size_xyz": [3, 4, 5],
        "spacing_xyz": [1.0, 1.0, 1.0],
        "origin_xyz": [0.0, 0.0, 0.0],
        "direction": [1.0, 0, 0, 0, 1.0, 0, 0, 0, 1.0],
    }
    b = json.loads(json.dumps(a))
    b["origin_xyz"][0] = 1e-6
    assert same_geometry(a, b) == []
    b["spacing_xyz"][2] = 1.1
    assert same_geometry(a, b) == ["spacing_xyz differs"]


def _sha(data: bytes) -> str:
    import hashlib

    return "sha256:" + hashlib.sha256(data).hexdigest()
