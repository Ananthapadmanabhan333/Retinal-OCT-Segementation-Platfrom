"""Backup, restore, retention and encryption at rest against the PostgreSQL TEST database.

Images are synthetic phantoms; the model is an untrained test model (RLS-OPS-001).
"""

from __future__ import annotations

import hashlib
import shutil
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
import SimpleITK as sitk  # noqa: N813
from fastapi.testclient import TestClient
from sqlalchemy import text

from RetinaLayerSegLib.synthetic import phantom
from rls_api.app import create_app
from rls_api.db import Database
from rls_api.db.models import Upload, User, utcnow
from rls_api.devtools import bootstrap_test_platform
from rls_api.security.crypto import hash_password
from rls_api.services import operations as ops
from rls_api.services.blobcrypto import is_encrypted, new_key
from rls_api.settings import REPO_ROOT, Settings, load_env_file

DB_URL = load_env_file(REPO_ROOT / ".env").get("RLS_TEST_DATABASE_URL") or ""
pytestmark = pytest.mark.skipif(
    not DB_URL.startswith("postgresql"), reason="RLS_TEST_DATABASE_URL not set"
)
PASSWORD = "Ops-Test-Passphrase-33"  # pragma: allowlist secret  # noqa: S105 - test-only


@pytest.fixture(scope="module")
def env(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, Any]]:
    root = tmp_path_factory.mktemp("ops")
    bootstrap_test_platform(DB_URL, root / "api", REPO_ROOT, root)
    shutil.copytree(REPO_ROOT / "configs" / "governance", root / "configs" / "governance")
    db = Database(DB_URL)
    with db.session() as s:
        s.add(
            User(
                username="anna",
                display_name="anna",
                roles=["annotator"],
                password_hash=hash_password(PASSWORD),
                must_change_password=False,
            )
        )
    settings = Settings(
        database_url=DB_URL,
        secret_key="o" * 48,
        data_dir=root / "api",
        repo_root=root,
        device="cpu",
        data_key=new_key(),
        backup_key=new_key(),
    )
    app = create_app(settings, db)
    http = TestClient(app)
    r = http.post("/api/v1/auth/login", json={"username": "anna", "password": PASSWORD})
    h = {"X-CSRF-Token": r.json()["csrf_token"]}
    img, _, _info = phantom(3, 64, 48, seed=5)
    image = sitk.GetImageFromArray(img)
    path = root / "p.nrrd"
    sitk.WriteImage(image, str(path), True)
    data = path.read_bytes()
    digest = "sha256:" + hashlib.sha256(data).hexdigest()
    up = http.post(
        "/api/v1/uploads",
        json={"size": len(data), "sha256": digest, "kind": "image", "format": "nrrd"},
        headers=h,
    ).json()
    http.put(f"/api/v1/uploads/{up['upload_id']}?offset=0", content=data, headers=h)
    http.post(f"/api/v1/uploads/{up['upload_id']}/complete", headers=h)
    image_id = http.post(
        "/api/v1/images", json={"upload_id": up["upload_id"], "case_label": "OPS-1"}, headers=h
    ).json()["image_id"]
    pred = http.post(
        f"/api/v1/images/{image_id}/predictions", json={"n_samples": 2, "seed": 0}, headers=h
    )
    assert pred.status_code == 201, pred.text
    yield {
        "settings": settings,
        "db": db,
        "root": root,
        "http": http,
        "h": h,
        "image_id": image_id,
        "image_bytes": data,
        "image_sha": digest,
    }
    db.dispose()


def test_stored_files_are_encrypted_and_downloads_are_exact(env: dict[str, Any]) -> None:
    blobs = [p for p in (env["settings"].data_dir / "blobs").rglob("*") if p.is_file()]
    assert len(blobs) >= 4  # image + labels + two uncertainty maps
    assert all(is_encrypted(p) for p in blobs)
    assert env["image_bytes"][:200] not in b"".join(p.read_bytes() for p in blobs)
    r = env["http"].get(f"/api/v1/images/{env['image_id']}/file")
    assert r.status_code == 200 and r.content == env["image_bytes"]
    assert r.headers["x-rls-content-sha256"] == env["image_sha"]
    assert "attachment" in r.headers["content-disposition"]


def test_backup_is_signed_tamper_evident_and_restores_verified(env: dict[str, Any]) -> None:
    s, db, root = env["settings"], env["db"], env["root"]
    folder = ops.backup(s, db, root / "backups")
    manifest = ops.verify_backup(folder, s)
    assert manifest["counts"]["images"] == 1 and manifest["audit"]["valid"] is True
    dump = (folder / "database.dump.rlse").read_bytes()
    assert dump[:4] == b"RLSE" and b"anna" not in dump  # encrypted, no readable records

    # wrong key and modified files are refused
    other = Settings(**{**s.__dict__, "backup_key": new_key()})
    with pytest.raises(ops.OperationError, match="signature"):
        ops.verify_backup(folder, other)
    tampered = root / "tampered"
    shutil.copytree(folder, tampered)
    victim = next(p for p in (tampered / "blobs").rglob("*") if p.is_file())
    victim.write_bytes(victim.read_bytes()[:-1] + b"\0")
    with pytest.raises(ops.OperationError, match="modified"):
        ops.verify_backup(tampered, s)

    # restore into the (test) database and a NEW data folder, then everything is verified
    with pytest.raises(ops.OperationError, match="refusing"):
        ops.restore(folder, s, DB_URL.rsplit("/", 1)[0] + "/rls", root / "x")
    report = ops.restore(folder, s, DB_URL, root / "restored")
    assert report["ok"], report
    assert report["blobs_checked"] >= 4 and report["audit_ok"] and report["counts_ok"]


def test_backup_refuses_plaintext_blobs(env: dict[str, Any], tmp_path: Path) -> None:
    s = env["settings"]
    plain = Settings(**{**s.__dict__, "data_dir": tmp_path, "data_key": None})
    from rls_api.services.store import BlobStore

    BlobStore(tmp_path / "blobs").put_bytes(b"legacy plaintext")
    with pytest.raises(ops.OperationError, match="encrypt-blobs"):
        ops.backup(plain, env["db"], tmp_path / "b")


def test_retention_reports_only_and_purges_transient_data(env: dict[str, Any]) -> None:
    s, db = env["settings"], env["db"]
    report = ops.retention_report(s, db)
    assert report["policy_status"] == "draft"
    assert report["categories"]["images"]["retain_days"] is None
    assert report["categories"]["images"]["policy_status"] == "pending legal review"
    with db.session() as sess:
        owner = sess.query(User).filter_by(username="anna").one().id
        stale = Upload(
            kind="image",
            format="nrrd",
            size=10,
            sha256="sha256:" + "0" * 64,
            owner_id=owner,
            created_at=utcnow() - timedelta(days=3),
        )
        sess.add(stale)
        sess.flush()
        stale_id = stale.id
    part = s.data_dir / "uploads" / f"{stale_id}.part"
    part.write_bytes(b"partial")
    dry = ops.purge_transient(s, db, apply=False)
    assert dry["abandoned_uploads"] >= 1 and part.exists()
    done = ops.purge_transient(s, db, apply=True)
    assert done["applied"] and not part.exists()
    with db.session() as sess:
        assert sess.get(Upload, stale_id).status == "expired"
        n_images = sess.execute(text("SELECT count(*) FROM images")).scalar()
    assert n_images == 1  # records are never purged
