"""The 3D Slicer client library (stdlib HTTP) against a live platform server (ADR-0018).

A real uvicorn server runs on 127.0.0.1 with the PostgreSQL TEST database, an UNTRAINED test
model on CPU and synthetic phantoms. Covers token authentication, chunked/resumable uploads,
hash verification, geometry preservation and the two-person review rule from the client side.
"""

from __future__ import annotations

import socket
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import SimpleITK as sitk  # noqa: N813
import uvicorn

from RetinaLayerSegLib.client import ApiError, RlsClient, TransportError
from RetinaLayerSegLib.synthetic import phantom
from rls_api.app import create_app
from rls_api.devtools import bootstrap_test_platform
from rls_api.services.blobcrypto import new_key
from rls_api.settings import REPO_ROOT, Settings, load_env_file

DB_URL = load_env_file(REPO_ROOT / ".env").get("RLS_TEST_DATABASE_URL") or ""
pytestmark = pytest.mark.skipif(
    not DB_URL.startswith("postgresql"), reason="RLS_TEST_DATABASE_URL not set"
)


def _port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture(scope="module")
def server(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, Any]]:
    root = tmp_path_factory.mktemp("platform")
    boot = bootstrap_test_platform(DB_URL, root / "api", REPO_ROOT, root)
    settings = Settings(
        data_key=new_key(),  # encryption at rest on, fresh key per run
        database_url=DB_URL,
        secret_key="s" * 48,
        data_dir=root / "api",
        repo_root=root,
        port=_port(),
        device="cpu",
        chunk_size=4096,
        max_chunk_size=8192,
    )
    srv = uvicorn.Server(
        uvicorn.Config(
            create_app(settings), host="127.0.0.1", port=settings.port, log_level="warning"
        )
    )
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    deadline = time.time() + 30
    while not srv.started:
        assert time.time() < deadline
        time.sleep(0.05)
    yield {"url": f"http://127.0.0.1:{settings.port}", "tokens": boot["tokens"]}
    srv.should_exit = True
    thread.join(10)


def client(server: dict[str, Any], who: str = "author.test", **kw: Any) -> RlsClient:
    return RlsClient(server["url"], server["tokens"][who], **kw)


def _volume(tmp: Path, seed: int = 0) -> tuple[Path, sitk.Image]:
    img, _, info = phantom(3, 128, 96, seed=seed)
    image = sitk.GetImageFromArray(img)
    image.SetSpacing(info["spacing_xyz_mm"])
    image.SetOrigin(info["origin_xyz_mm"])
    image.SetDirection((0.0, 1.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, -1.0))  # non-identity on purpose
    path = tmp / f"vol{seed}.nrrd"
    sitk.WriteImage(image, str(path), True)
    return path, image


def test_token_identity_and_active_model(server: dict[str, Any]) -> None:
    c = client(server)
    me = c.whoami()
    assert me["user"]["username"] == "author.test" == c.user
    model = c.model_info()
    assert (
        model is not None
        and model["status"] == "active"
        and model["dataset_version"].startswith("none@")
    )
    with pytest.raises(ApiError) as exc:
        RlsClient(server["url"], "rls_unknown-token").whoami()
    assert exc.value.status == 401 and "access token" in exc.value.user_message
    with pytest.raises(ValueError):
        RlsClient(server["url"], "not-a-token")


def test_workflow_preserves_geometry_and_enforces_review(
    server: dict[str, Any], tmp_path: Path
) -> None:
    author, reviewer = client(server), client(server, "reviewer.test")
    path, ref = _volume(tmp_path)
    seen: list[int] = []
    image = author.upload_image(path, progress=lambda done, total: seen.append(done))
    assert len(seen) > 3 and seen[-1] == path.stat().st_size
    assert image["geometry"]["direction"] == pytest.approx(list(ref.GetDirection()))
    pred = author.predict(image["image_id"], n_samples=3, seed=1)
    labels = sitk.ReadImage(
        str(author.download_prediction_labels(pred["prediction_id"], tmp_path / "l.nrrd"))
    )
    unc = sitk.ReadImage(
        str(
            author.download_uncertainty(
                pred["prediction_id"], tmp_path / "u.nrrd", "mutual_information"
            )
        )
    )
    for out in (labels, unc):
        assert out.GetSpacing() == pytest.approx(ref.GetSpacing())
        assert out.GetOrigin() == pytest.approx(ref.GetOrigin())
        assert out.GetDirection() == pytest.approx(ref.GetDirection())
    encoded = sitk.GetArrayFromImage(labels)
    edited = encoded.copy()
    edited[0, :8, :8] = 0
    ann_path = tmp_path / "ann.nrrd"
    out = sitk.GetImageFromArray(edited)
    out.CopyInformation(labels)
    sitk.WriteImage(out, str(ann_path), True)
    ann = author.create_annotation(
        image["image_id"], ann_path, parent_prediction_id=pred["prediction_id"], note="t"
    )
    assert ann["author"] == "author.test" and ann["status"] == "draft"
    warnings = [w["code"] for w in ann["quality"]["warnings"]]
    if warnings:  # untrained-model output usually has quality warnings: they must be acknowledged
        with pytest.raises(ApiError) as warn:
            author.submit_annotation(ann["annotation_id"])
        assert warn.value.status == 409
    author.submit_annotation(ann["annotation_id"], acknowledge_warnings=True)
    with pytest.raises(ApiError) as exc:
        author.approve_annotation(ann["annotation_id"], "self approval is refused")
    assert (
        exc.value.status == 403
    )  # annotators lack the review permission; authors may never approve
    done = reviewer.approve_annotation(ann["annotation_id"], "Reviewed B-scan 1 corner")
    assert [e["status"] for e in done["events"]] == ["draft", "submitted", "approved"]
    stored = sitk.ReadImage(
        str(author.download_annotation_labels(ann["annotation_id"], tmp_path / "s.nrrd"))
    )
    assert np.array_equal(sitk.GetArrayFromImage(stored), edited)


def test_upload_resumes_after_lost_response(server: dict[str, Any], tmp_path: Path) -> None:
    c = client(server)
    path, _ = _volume(tmp_path, seed=3)
    original = c._send
    calls = {"n": 0}

    def flaky(method: str, p: str, *a: Any, **kw: Any) -> Any:
        if method == "PUT":
            calls["n"] += 1
            if calls["n"] == 2:
                original(method, p, *a, **kw).read()  # the server stores the chunk ...
                raise TransportError("simulated lost response")  # ... the client never sees it
        return original(method, p, *a, **kw)

    c._send = flaky
    done = c.upload_file(path, "image")
    assert done["status"] == "complete" and calls["n"] > 2


def test_rejects_mismatched_geometry_and_bad_hash(server: dict[str, Any], tmp_path: Path) -> None:
    c = client(server)
    path, ref = _volume(tmp_path, seed=5)
    image = c.upload_image(path)
    shifted = sitk.GetImageFromArray(np.ones(sitk.GetArrayFromImage(ref).shape, np.uint8))
    shifted.CopyInformation(ref)
    shifted.SetOrigin(tuple(o + 1.0 for o in ref.GetOrigin()))
    bad = tmp_path / "shifted.nrrd"
    sitk.WriteImage(shifted, str(bad), True)
    with pytest.raises(ApiError) as exc:
        c.create_annotation(image["image_id"], bad)
    assert exc.value.status == 422 and "origin" in str(exc.value.detail)
    body = path.read_bytes()
    created = c._json(
        "POST",
        "/uploads",
        {"size": len(body), "sha256": "sha256:" + "0" * 64, "kind": "image", "format": "nrrd"},
    )
    for off in range(0, len(body), 8192):
        with c._send(
            "PUT", f"/uploads/{created['upload_id']}?offset={off}", body[off : off + 8192]
        ) as r:
            r.read()
    with pytest.raises(ApiError) as exc:
        c._json("POST", f"/uploads/{created['upload_id']}/complete")
    assert exc.value.status == 422  # declared hash does not match the bytes


def test_unreachable_server_is_a_transport_error() -> None:
    c = RlsClient(f"http://127.0.0.1:{_port()}", "rls_x", retries=1, backoff=0.01, timeout=2)
    with pytest.raises(TransportError) as exc:
        c.health()
    assert "Could not reach" in exc.value.user_message
