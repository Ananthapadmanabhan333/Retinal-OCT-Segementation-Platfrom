"""Deployment architecture (ADR-0021) against the PostgreSQL TEST database.

Untrained test models and synthetic phantoms only. Covers: approved-champion-only inference
(in process and through the separate inference service), tamper refusal, metrics, error
tracking, least-privilege grants, backups with model artefacts, and settings rules.
"""

from __future__ import annotations

import hashlib
import shutil
import socket
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import SimpleITK as sitk  # noqa: N813
import uvicorn
from fastapi.testclient import TestClient
from sqlalchemy import text

from RetinaLayerSegLib.synthetic import phantom
from rls_api.app import create_app
from rls_api.db import Database
from rls_api.db.migrate import grant_app_role
from rls_api.db.models import Model, User
from rls_api.devtools import bootstrap_test_platform
from rls_api.inference_app import create_inference_app
from rls_api.security.crypto import hash_password
from rls_api.services import operations as ops
from rls_api.services.blobcrypto import new_key
from rls_api.settings import REPO_ROOT, Settings, SettingsError, load_env_file

DB_URL = load_env_file(REPO_ROOT / ".env").get("RLS_TEST_DATABASE_URL") or ""
pytestmark = pytest.mark.skipif(
    not DB_URL.startswith("postgresql"), reason="RLS_TEST_DATABASE_URL not set"
)
PASSWORD = "Deploy-Test-Passphrase-48"  # pragma: allowlist secret  # noqa: S105 - test-only
METRICS = "m" * 40
INFER = "i" * 40


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture(scope="module")
def env(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, Any]]:
    root = tmp_path_factory.mktemp("deploy")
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
        s.add(
            User(
                username="ops",
                display_name="ops",
                roles=["ml_engineer"],
                password_hash=hash_password(PASSWORD),
                must_change_password=False,
            )
        )
    port = free_port()
    base: dict[str, Any] = {
        "database_url": DB_URL,
        "secret_key": "d" * 48,
        "data_dir": root / "api",
        "repo_root": root,
        "device": "cpu",
        "data_key": new_key(),
        "backup_key": new_key(),
        "metrics_token": METRICS,
        "inference_token": INFER,
    }
    inference_settings = Settings(**{**base, "component": "inference"})
    server = uvicorn.Server(
        uvicorn.Config(
            create_inference_app(inference_settings, db),
            host="127.0.0.1",
            port=port,
            log_config=None,
        )
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    remote = Settings(**{**base, "inference_url": f"http://127.0.0.1:{port}"})
    local = Settings(**base)
    yield {
        "root": root,
        "db": db,
        "remote_app": create_app(remote, db),
        "local_app": create_app(local, db),
        "inference_app": create_inference_app(inference_settings, db),
        "settings": local,
        "base": base,
    }
    server.should_exit = True
    thread.join(timeout=10)
    db.dispose()


def signed_in(app: Any, user: str = "anna") -> tuple[TestClient, dict[str, str]]:
    c = TestClient(app)
    r = c.post("/api/v1/auth/login", json={"username": user, "password": PASSWORD})
    assert r.status_code == 200, r.text
    return c, {"X-CSRF-Token": r.json()["csrf_token"]}


def upload(c: TestClient, h: dict[str, str], root: Path, seed: int) -> str:
    img, _, _ = phantom(3, 64, 48, seed=seed)
    path = root / f"d{seed}.nrrd"
    sitk.WriteImage(sitk.GetImageFromArray(img), str(path), True)
    data = path.read_bytes()
    up = c.post(
        "/api/v1/uploads",
        json={
            "size": len(data),
            "sha256": "sha256:" + hashlib.sha256(data).hexdigest(),
            "kind": "image",
            "format": "nrrd",
        },
        headers=h,
    ).json()
    c.put(f"/api/v1/uploads/{up['upload_id']}?offset=0", content=data, headers=h)
    c.post(f"/api/v1/uploads/{up['upload_id']}/complete", headers=h)
    r = c.post(
        "/api/v1/images",
        json={"upload_id": up["upload_id"], "case_label": f"DEP-{seed}"},
        headers=h,
    )
    return str(r.json()["image_id"])


def test_api_uses_the_separate_inference_service(env: dict[str, Any]) -> None:
    c, h = signed_in(env["remote_app"])
    image_id = upload(c, h, env["root"], 1)
    r = c.post(f"/api/v1/images/{image_id}/predictions", json={"n_samples": 2}, headers=h)
    assert r.status_code == 201, r.text
    assert r.json()["model_version"].startswith("unet@")
    assert r.headers["x-request-id"]


def test_unapproved_active_model_is_never_served(env: dict[str, Any]) -> None:
    """Simulate tampering: a candidate made 'active' directly in the database."""
    db = env["db"]
    with db.session() as s:
        champ = s.execute(text("SELECT id FROM models WHERE status='active'")).scalar()
        s.execute(text("UPDATE models SET status='superseded' WHERE id=:i"), {"i": champ})
    with db.session() as s:
        cand = Model(**_model_copy(s, champ))
        s.add(cand)
        s.flush()
        cand_id = cand.id
    try:
        c, h = signed_in(env["remote_app"])
        image_id = upload(c, h, env["root"], 2)
        r = c.post(f"/api/v1/images/{image_id}/predictions", json={"n_samples": 2}, headers=h)
        assert r.status_code == 503, r.text
        assert "no approval record" in r.json()["detail"]
        # the inference service refuses it too, even when called directly with the token
        svc = TestClient(env["inference_app"])
        with db.session() as s:
            weights = s.get(Model, cand_id).weights_sha256
        r = svc.post(
            "/v1/predict",
            content=b"x" * 10,
            headers={
                "Authorization": f"Bearer {INFER}",
                "X-Model-Id": cand_id,
                "X-Weights-SHA256": weights,
            },
        )
        assert r.status_code == 409
        assert svc.post("/v1/predict", content=b"x").status_code == 401  # no token
    finally:
        with db.session() as s:
            # the fake row has no weights on disk: remove it (it has no events or predictions)
            s.execute(text("DELETE FROM models WHERE id=:i"), {"i": cand_id})
            s.execute(text("UPDATE models SET status='active' WHERE id=:i"), {"i": champ})


def _model_copy(s: Any, model_id: str) -> dict[str, Any]:
    m = s.get(Model, model_id)
    fields = {
        c.name: getattr(m, c.name)
        for c in Model.__table__.columns
        if c.name not in ("id", "status", "status_changed_at")
    }
    fields["weights_sha256"] = "sha256:" + "ab" * 32
    fields["status"] = "active"
    return fields


def test_metrics_are_token_protected_and_carry_platform_state(env: dict[str, Any]) -> None:
    c = TestClient(env["local_app"])
    assert c.get("/metrics").status_code == 404
    assert c.get("/metrics", headers={"Authorization": "Bearer wrong"}).status_code == 404
    r = c.get("/metrics", headers={"Authorization": f"Bearer {METRICS}"})
    assert r.status_code == 200
    body = r.text
    assert "rls_http_requests_total" in body and 'metric="champion_present"' in body
    lines = [ln for ln in body.splitlines() if ln.startswith("rls_http_requests_total")]
    assert any('route="/api/v1/images/{image_id}/predictions"' in ln for ln in lines), lines
    assert "DEP-" not in body  # no case labels or other data
    inf = TestClient(env["inference_app"]).get(
        "/metrics", headers={"Authorization": f"Bearer {METRICS}"}
    )
    assert inf.status_code == 200 and "rls_gpu" in inf.text


def test_unhandled_errors_are_grouped_without_request_data(env: dict[str, Any]) -> None:
    app = env["local_app"]

    def boom() -> None:
        raise RuntimeError("failed for patient 12345678 in 'a-very-long-quoted-identifier-value'")

    app.add_api_route("/api/v1/_test_boom", boom, methods=["GET"])
    c = TestClient(app, raise_server_exceptions=False)
    for _ in range(2):
        r = c.get("/api/v1/_test_boom")
        assert r.status_code == 500 and r.json()["request_id"]
    with env["db"].session() as s:
        row = s.execute(
            text("SELECT count, message, frames FROM error_events WHERE route='/api/v1/_test_boom'")
        ).one()
    assert row[0] == 2
    assert "12345678" not in row[1] and "a-very-long" not in row[1]
    assert all(":" in f for f in row[2])
    ops_client, _ = signed_in(app, "ops")
    out = ops_client.get("/api/v1/system/operations").json()
    assert out["champion"]["deployable"] is True
    assert any(e["route"] == "/api/v1/_test_boom" for e in out["errors"])
    assert out["encryption_at_rest"] is True


def test_least_privilege_grants_refuse_the_owner_role(env: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match="invalid role"):
        grant_app_role(env["db"].engine, "rls_app; DROP TABLE x")
    owner = DB_URL.split("://", 1)[1].split("@", 1)[0].split(":")[0]
    with pytest.raises(ValueError, match="owns the schema"):
        grant_app_role(env["db"].engine, owner)


def test_backup_carries_model_artefacts_and_restores_them(env: dict[str, Any]) -> None:
    s, db, root = env["settings"], env["db"], env["root"]
    folder = ops.backup(s, db, root / "backups")
    manifest = ops.verify_backup(folder, s)
    assert manifest["models"] and all(m["weights_sha256"] for m in manifest["models"])
    report = ops.restore(folder, s, DB_URL, root / "restored", models_root=root / "models-restored")
    assert report["ok"], report
    assert report["models_restored"] >= 1
    restored = root / "models-restored" / manifest["models"][0]["manifest"]
    assert restored.is_file()


def test_deployment_settings_rules(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    base: dict[str, Any] = {"database_url": DB_URL, "secret_key": "s" * 48, "data_dir": tmp_path}
    with pytest.raises(SettingsError, match="COOKIE_SECURE"):
        Settings(**base, data_key=new_key(), host="0.0.0.0", behind_proxy=True).check()  # noqa: S104
    Settings(
        **base,
        data_key=new_key(),
        host="0.0.0.0",  # noqa: S104 - settings test, nothing binds
        behind_proxy=True,
        cookie_secure=True,
    ).check()
    Settings(**base, component="inference").check()  # no storage key needed
    with pytest.raises(SettingsError, match="INFERENCE_TOKEN"):
        Settings(**base, data_key=new_key(), inference_url="http://inference:8770").check()
    secret = tmp_path / "session.txt"
    secret.write_text("f" * 40 + "\n", encoding="utf-8")
    key = tmp_path / "key.txt"
    key.write_text(new_key(), encoding="utf-8")
    monkeypatch.setenv("RLS_DATABASE_URL", DB_URL)
    monkeypatch.setenv("RLS_SESSION_SECRET_FILE", str(secret))
    monkeypatch.setenv("RLS_DATA_KEY_FILE", str(key))
    monkeypatch.delenv("RLS_SESSION_SECRET", raising=False)
    monkeypatch.delenv("RLS_DATA_KEY", raising=False)
    loaded = Settings.from_env(env_file=tmp_path / "missing.env")
    assert loaded.secret_key == "f" * 40 and loaded.data_key == key.read_text(encoding="utf-8")
