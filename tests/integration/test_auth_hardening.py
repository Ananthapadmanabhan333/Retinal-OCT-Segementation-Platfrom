"""Security-review fixes (RLS-SRR-001) against the PostgreSQL TEST database.

Accounts and TOTP secrets are generated for the test; no real credentials are used.
"""

from __future__ import annotations

import base64
import io
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pyotp
import pytest
from fastapi.testclient import TestClient
from PIL import Image as PILImage
from sqlalchemy import create_engine, text

from rls_api.app import create_app
from rls_api.db import Database
from rls_api.db.models import User
from rls_api.devtools import bootstrap_test_platform
from rls_api.security.crypto import SecretBox, hash_password
from rls_api.services import volumes
from rls_api.services.blobcrypto import new_key
from rls_api.services.jobs import _secret_env
from rls_api.settings import REPO_ROOT, Settings, load_env_file

DB_URL = load_env_file(REPO_ROOT / ".env").get("RLS_TEST_DATABASE_URL") or ""
pytestmark = pytest.mark.skipif(
    not DB_URL.startswith("postgresql"), reason="RLS_TEST_DATABASE_URL not set"
)
PASSWORD = "Harden-Test-Passphrase-71"  # pragma: allowlist secret  # noqa: S105 - test-only
SECRET = "k" * 48
MFA_SECRET = pyotp.random_base32()


@pytest.fixture(scope="module")
def env(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, Any]]:
    root = tmp_path_factory.mktemp("harden")
    bootstrap_test_platform(DB_URL, root / "api", REPO_ROOT, root)
    db = Database(DB_URL)
    box = SecretBox(SECRET)
    with db.session() as s:
        for name, roles, mfa in (
            ("mfa-user", ["reviewer"], True),
            ("brute", ["reviewer"], True),
            ("adm", ["admin"], True),
            ("anna", ["annotator"], False),
            ("tok", ["ml_engineer"], False),
        ):
            s.add(
                User(
                    username=name,
                    display_name=name,
                    roles=roles,
                    password_hash=hash_password(PASSWORD),
                    must_change_password=False,
                    mfa_enabled=mfa,
                    mfa_secret_enc=box.seal(MFA_SECRET) if mfa else None,
                )
            )
    settings = Settings(
        database_url=DB_URL,
        secret_key=SECRET,
        data_dir=root / "api",
        repo_root=root,
        device="cpu",
        data_key=new_key(),
    )
    yield {"app": create_app(settings, db), "db": db, "settings": settings}
    db.dispose()


def login(app: Any, user: str, password: str = PASSWORD) -> tuple[TestClient, Any]:
    c = TestClient(app)
    return c, c.post("/api/v1/auth/login", json={"username": user, "password": password})


def code(offset: int = 0) -> str:
    totp = pyotp.TOTP(MFA_SECRET)
    return totp.at(int(time.time()) + offset * 30)


def wrong(c: str) -> str:
    return f"{(int(c) + 1) % 1_000_000:06d}"


def audit_actions(db_url: str) -> list[str]:
    engine = create_engine(db_url)
    try:
        with engine.begin() as conn:
            return [r[0] for r in conn.execute(text("SELECT action FROM audit_log ORDER BY seq"))]
    finally:
        engine.dispose()


def test_correct_password_does_not_reset_the_mfa_attempt_budget(env: dict[str, Any]) -> None:
    app = env["app"]
    bad = wrong(code())
    for _ in range(2):  # 2 rounds x 2 wrong codes, each round after a correct password
        c, r = login(app, "brute")
        assert r.json()["stage"] == "mfa_pending"
        h = {"X-CSRF-Token": r.json()["csrf_token"]}
        for _ in range(2):
            assert (
                c.post("/api/v1/auth/mfa/verify", json={"code": bad}, headers=h).status_code == 401
            )
    c, r = login(app, "brute")
    h = {"X-CSRF-Token": r.json()["csrf_token"]}
    assert c.post("/api/v1/auth/mfa/verify", json={"code": bad}, headers=h).status_code == 401
    # 5th failure in total locked the account although the password was right each time
    _, r = login(app, "brute")
    assert r.status_code == 401
    assert "auth.login_locked" in audit_actions(DB_URL)  # survives the error response


def test_mfa_lock_ends_every_pending_sign_in_and_is_honoured(env: dict[str, Any]) -> None:
    """Review M4: a parallel pending session cannot keep guessing after the lock."""
    app = env["app"]
    with env["db"].session() as s:
        s.add(
            User(
                username="para",
                display_name="para",
                roles=["reviewer"],
                password_hash=hash_password(PASSWORD),
                must_change_password=False,
                mfa_enabled=True,
                mfa_secret_enc=SecretBox(SECRET).seal(MFA_SECRET),
            )
        )
    c1, r1 = login(app, "para")
    c2, r2 = login(app, "para")  # second pending sign-in opened before the lock
    h1 = {"X-CSRF-Token": r1.json()["csrf_token"]}
    h2 = {"X-CSRF-Token": r2.json()["csrf_token"]}
    bad = wrong(code())
    for _ in range(5):
        c1.post("/api/v1/auth/mfa/verify", json={"code": bad}, headers=h1)
    # the correct code on the other pending session is refused: locked and revoked
    r = c2.post("/api/v1/auth/mfa/verify", json={"code": code()}, headers=h2)
    assert r.status_code == 401
    assert c2.get("/api/v1/auth/me").status_code == 401


def test_session_token_is_rotated_after_mfa_and_lives_for_the_full_session(
    env: dict[str, Any],
) -> None:
    c, r = login(env["app"], "mfa-user")
    first = c.cookies.get("rls_session")
    h = {"X-CSRF-Token": r.json()["csrf_token"]}
    r = c.post("/api/v1/auth/mfa/verify", json={"code": code()}, headers=h)
    assert r.status_code == 200 and r.json()["stage"] == "full"
    second = c.cookies.get("rls_session")
    assert first and second and first != second
    set_cookie = r.headers["set-cookie"].lower()
    assert "max-age=43200" in set_cookie and "httponly" in set_cookie
    stale = TestClient(env["app"])
    stale.cookies.set("rls_session", first, path="/api")
    assert stale.get("/api/v1/auth/me").status_code == 401  # the pre-MFA token is dead
    assert c.get("/api/v1/auth/me").status_code == 200


def test_sign_in_attempts_are_rate_limited_and_audited(env: dict[str, Any]) -> None:
    statuses = [
        login(env["app"], "nobody-real", "wrong-password-x")[1].status_code for _ in range(11)
    ]
    assert statuses[:10] == [401] * 10 and statuses[10] == 429
    assert "auth.rate_limited" in audit_actions(DB_URL)


def test_api_tokens_are_narrow_and_revoked_by_resets_and_role_changes(env: dict[str, Any]) -> None:
    app = env["app"]
    c, r = login(app, "tok")
    h = {"X-CSRF-Token": r.json()["csrf_token"]}
    token = c.post("/api/v1/auth/tokens", json={"name": "slicer", "days": 30}, headers=h).json()[
        "token"
    ]
    bearer = {"Authorization": f"Bearer {token}"}
    t = TestClient(app)
    assert t.get("/api/v1/models", headers=bearer).status_code == 200

    # the administrator (MFA) changes the user's roles: sessions and tokens are revoked
    a, r = login(app, "adm")
    ah = {"X-CSRF-Token": r.json()["csrf_token"]}
    r = a.post("/api/v1/auth/mfa/verify", json={"code": code(1)}, headers=ah)
    assert r.status_code == 200, r.text
    ah = {"X-CSRF-Token": r.json()["csrf_token"]}
    users = {u["username"]: u for u in a.get("/api/v1/users").json()}
    # review M1: saving the edit form with the SAME roles (other order) signs nobody out
    r = a.patch(
        f"/api/v1/users/{users['tok']['id']}",
        json={"roles": list(reversed(users["tok"]["roles"])), "display_name": "Tok"},
        headers=ah,
    )
    assert r.status_code == 200, r.text
    assert t.get("/api/v1/models", headers=bearer).status_code == 200
    assert c.get("/api/v1/auth/me").status_code == 200
    r = a.patch(
        f"/api/v1/users/{users['tok']['id']}",
        json={"roles": ["ml_engineer", "auditor"]},
        headers=ah,
    )
    assert r.status_code == 200
    assert t.get("/api/v1/models", headers=bearer).status_code == 401
    assert c.get("/api/v1/auth/me").status_code == 401

    # an admin's own API token cannot manage users (no MFA behind a token)
    tok = a.post("/api/v1/auth/tokens", json={"name": "x", "days": 1}, headers=ah).json()["token"]
    r = TestClient(app).get("/api/v1/users", headers={"Authorization": f"Bearer {tok}"})
    assert r.status_code == 403
    actions = audit_actions(DB_URL)
    assert "auth.permission_denied" in actions and "auth.token_rejected" in actions


def test_csrf_failures_are_audited(env: dict[str, Any]) -> None:
    c, _ = login(env["app"], "anna")
    assert c.post("/api/v1/auth/logout").status_code == 403  # no CSRF header
    assert "auth.csrf_rejected" in audit_actions(DB_URL)


def test_oversized_inputs_are_refused_before_decoding(
    env: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import SimpleITK as sitk  # noqa: N813

    path = tmp_path / "v.nrrd"
    sitk.WriteImage(sitk.GetImageFromArray(np.zeros((4, 64, 64), np.uint8)), str(path), True)
    monkeypatch.setattr(volumes, "MAX_VOXELS", 1000)
    with pytest.raises(volumes.VolumeError, match="too large"):
        volumes.read_volume(path)
    buf = io.BytesIO()
    PILImage.new("L", (5000, 5000)).save(buf, format="PNG")  # tiny file, large image
    from rls_api.routers.predictions import BscanEdit, _decode_png

    edit = BscanEdit(bscan=0, png_base64=base64.b64encode(buf.getvalue()).decode())
    with pytest.raises(Exception) as err:
        _decode_png(edit, 64, 48, 6)
    assert getattr(err.value, "status_code", None) == 422


def test_job_subprocesses_get_no_platform_secrets() -> None:
    for name in (
        "RLS_SESSION_SECRET",
        "RLS_DATA_KEY",
        "RLS_BACKUP_KEY",
        "RLS_DATABASE_URL",
        "PGPASSWORD",
    ):
        assert _secret_env(name)
    for name in ("PATH", "CUDA_VISIBLE_DEVICES", "SYSTEMROOT", "PYTHONUNBUFFERED"):
        assert not _secret_env(name)
