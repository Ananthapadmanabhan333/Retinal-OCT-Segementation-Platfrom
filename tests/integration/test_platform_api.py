"""Platform API (ADR-0018) against a real PostgreSQL test database.

Needs ``RLS_TEST_DATABASE_URL`` (environment or the git-ignored ``.env``); the schema of that
database is dropped and re-created. Inference uses an UNTRAINED tiny test model on CPU and
synthetic phantoms: the tests check software behaviour, never model performance.
"""

from __future__ import annotations

import base64
import io
import json
import shutil
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pyotp
import pytest
import SimpleITK as sitk  # noqa: N813
from fastapi.testclient import TestClient
from PIL import Image as PILImage
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from RetinaLayerSegLib.synthetic import phantom
from rls_api.app import create_app
from rls_api.db import Database
from rls_api.db.migrate import upgrade
from rls_api.db.models import Base, User
from rls_api.devtools import make_untrained_checkpoint
from rls_api.security.crypto import hash_password
from rls_api.services.blobcrypto import new_key
from rls_api.services.jobs import build_argv
from rls_api.settings import REPO_ROOT, Settings, load_env_file

DB_URL = load_env_file(REPO_ROOT / ".env").get("RLS_TEST_DATABASE_URL") or ""
pytestmark = pytest.mark.skipif(
    not DB_URL.startswith("postgresql"), reason="RLS_TEST_DATABASE_URL not set"
)
PASSWORD = "Correct-Horse-Battery-42"  # pragma: allowlist secret  # noqa: S105 - test-only


@pytest.fixture(scope="module")
def env(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, Any]]:
    engine = create_engine(DB_URL)
    with engine.begin() as c:
        c.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))
    upgrade(engine)
    engine.dispose()
    repo = tmp_path_factory.mktemp("repo")
    (repo / "configs").mkdir()
    shutil.copy(
        REPO_ROOT / "configs" / "oct5k_unet_baseline.yaml", repo / "configs" / "baseline.yaml"
    )
    (repo / "configs" / "broken.yaml").write_text("name: [unclosed", encoding="utf-8")
    make_untrained_checkpoint(repo / "checkpoints" / "test-run", REPO_ROOT)
    processed = repo / "data" / "processed" / "synthetic" / "abc123"
    processed.mkdir(parents=True)
    (processed / "index.json").write_text(
        json.dumps(
            {
                "dataset": "synthetic",
                "ontology_version": "0.2.0-draft",
                "label_mapping": {"0": "vitreous"},
                "sources": [],
                "images": [
                    {
                        "volume_id": "v1",
                        "subject_id": "s1",
                        "diagnosis_group": "phantom",
                        "device": "none",
                        "research_only": True,
                    }
                ],
                "annotations": [],
            }
        ),
        encoding="utf-8",
    )
    (repo / "reports" / "experiments").mkdir(parents=True)
    settings = Settings(
        data_key=new_key(),  # encryption at rest on, fresh key per run
        database_url=DB_URL,
        secret_key="t" * 48,
        data_dir=repo / "api",
        repo_root=repo,
        device="cpu",
        chunk_size=8192,
        max_chunk_size=16384,
    )
    db = Database(DB_URL)
    with db.session() as s:
        for name, roles, must_change in [
            ("admin", ["admin"], True),
            ("anna", ["annotator"], False),
            ("rita", ["reviewer"], False),
            ("max", ["ml_engineer"], False),
            ("audrey", ["auditor"], False),
            ("lock", ["viewer"], False),
        ]:
            s.add(
                User(
                    username=name,
                    display_name=name.title(),
                    roles=roles,
                    password_hash=hash_password(PASSWORD),
                    must_change_password=must_change,
                )
            )
    app = create_app(settings, db)
    yield {"app": app, "db": db, "repo": repo, "settings": settings}
    db.dispose()


class Client:
    def __init__(self, app: Any) -> None:
        self.http = TestClient(app, base_url="http://testserver")
        self.csrf = ""

    def login(self, username: str, password: str = PASSWORD) -> dict[str, Any]:
        r = self.http.post("/api/v1/auth/login", json={"username": username, "password": password})
        body = r.json()
        if r.status_code == 200:
            self.csrf = body["csrf_token"]
        return {"status": r.status_code, **body}

    def _h(self) -> dict[str, str]:
        return {"X-CSRF-Token": self.csrf}

    def get(self, path: str, **kw: Any) -> Any:
        return self.http.get(f"/api/v1{path}", **kw)

    def post(self, path: str, json_body: Any = None, **kw: Any) -> Any:
        return self.http.post(f"/api/v1{path}", json=json_body, headers=self._h(), **kw)

    def put(self, path: str, **kw: Any) -> Any:
        return self.http.put(f"/api/v1{path}", headers={**self._h(), **kw.pop("headers", {})}, **kw)

    def patch(self, path: str, json_body: Any) -> Any:
        return self.http.patch(f"/api/v1{path}", json=json_body, headers=self._h())

    def delete(self, path: str) -> Any:
        return self.http.delete(f"/api/v1{path}", headers=self._h())


def signed_in(env: dict[str, Any], username: str) -> Client:
    c = Client(env["app"])
    assert c.login(username)["stage"] == "full"
    return c


def _volume_bytes(z: int = 3, seed: int = 0) -> bytes:
    img, _, info = phantom(z, 128, 96, seed=seed)
    image = sitk.GetImageFromArray(img)
    image.SetSpacing(info["spacing_xyz_mm"])
    image.SetOrigin(info["origin_xyz_mm"])
    path = Path(__file__).parent / f"_tmp_{seed}.nrrd"
    try:
        sitk.WriteImage(image, str(path), True)
        return path.read_bytes()
    finally:
        path.unlink(missing_ok=True)


def upload(c: Client, data: bytes, kind: str = "image", fmt: str = "nrrd") -> dict[str, Any]:
    import hashlib

    r = c.post(
        "/uploads",
        {
            "size": len(data),
            "sha256": "sha256:" + hashlib.sha256(data).hexdigest(),
            "kind": kind,
            "format": fmt,
        },
    )
    assert r.status_code == 201, r.text
    uid, step = r.json()["upload_id"], 8192
    for off in range(0, len(data), step):
        rr = c.put(
            f"/uploads/{uid}?offset={off}",
            content=data[off : off + step],
            headers={"Content-Type": "application/octet-stream"},
        )
        assert rr.status_code == 200, rr.text
    done = c.post(f"/uploads/{uid}/complete")
    assert done.status_code == 200, done.text
    result: dict[str, Any] = done.json()
    return result


def _png(array: np.ndarray[Any, Any]) -> str:
    buf = io.BytesIO()
    PILImage.fromarray(array.astype(np.uint8), mode="L").save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode()


# --- authentication ------------------------------------------------------------------------------
def test_admin_first_sign_in_requires_password_change_then_mfa(env: dict[str, Any]) -> None:
    c = Client(env["app"])
    assert c.login("admin", "wrong-password-xx")["status"] == 401
    first = c.login("admin")
    assert first["stage"] == "password_change"
    assert c.get("/users").status_code == 403  # incomplete sign-in cannot use the API
    weak = c.post("/auth/password", {"current_password": PASSWORD, "new_password": "short"})
    assert weak.status_code == 422
    new_password = "Another-Strong-Passphrase-7"  # pragma: allowlist secret  # noqa: S105 - test-only
    r = c.post("/auth/password", {"current_password": PASSWORD, "new_password": new_password})
    assert r.status_code == 200 and r.json()["stage"] == "mfa_enroll"
    setup = c.post("/auth/mfa/setup").json()
    assert c.post("/auth/mfa/setup").json()["secret"] == setup["secret"]  # idempotent
    assert setup["otpauth_uri"].startswith("otpauth://totp/")
    totp = pyotp.TOTP(setup["secret"])
    assert c.post("/auth/mfa/enable", {"code": "000000"}).status_code == 422
    r = c.post("/auth/mfa/enable", {"code": totp.now()})
    assert r.status_code == 200 and r.json()["stage"] == "full"
    assert c.get("/users").status_code == 200
    c.post("/auth/logout")
    assert c.get("/auth/me").status_code == 401
    # Second sign-in: MFA verification; the code used for enrolment cannot be replayed.
    c2 = Client(env["app"])
    assert c2.login("admin", new_password)["stage"] == "mfa_pending"
    assert c2.post("/auth/mfa/verify", {"code": totp.now()}).status_code == 401
    nxt = totp.at(int(time.time()) + totp.interval)
    r = c2.post("/auth/mfa/verify", {"code": nxt})
    assert r.status_code == 200 and r.json()["stage"] == "full"
    env["admin_client"] = c2


def test_csrf_and_cookie_flags(env: dict[str, Any]) -> None:
    c = Client(env["app"])
    r = c.http.post("/api/v1/auth/login", json={"username": "anna", "password": PASSWORD})
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and "path=/api" in cookie
    c.csrf = r.json()["csrf_token"]
    no_csrf = c.http.put("/api/v1/me/preferences", json={"prefs": {"colormap": "viridis"}})
    assert no_csrf.status_code == 403 and "CSRF" in no_csrf.json()["detail"]
    ok = c.http.put(
        "/api/v1/me/preferences",
        json={"prefs": {"colormap": "viridis"}},
        headers={"X-CSRF-Token": c.csrf},
    )
    assert ok.status_code == 200
    assert c.put("/me/preferences", json={"prefs": {"evil": 1}}).status_code == 422
    assert r.headers["cache-control"] == "no-store" and r.headers["x-frame-options"] == "DENY"


def test_lockout_after_repeated_failures(env: dict[str, Any]) -> None:
    c = Client(env["app"])
    for _ in range(5):
        assert c.login("lock", "not-the-password")["status"] == 401
    locked = c.login("lock")
    assert locked["status"] == 401  # same as a wrong password: no account enumeration
    admin = env["admin_client"]
    users = {u["username"]: u for u in admin.get("/users").json()}
    assert admin.post(f"/users/{users['lock']['id']}/unlock").status_code == 200
    assert c.login("lock")["stage"] == "full"
    assert c.login("nobody-here", "x" * 12)["status"] == 401  # same message as a wrong password


def test_rbac_denies_and_validation_errors_are_structured(env: dict[str, Any]) -> None:
    anna, audrey = signed_in(env, "anna"), signed_in(env, "audrey")
    assert anna.get("/users").status_code == 403
    assert anna.get("/audit").status_code == 403
    assert audrey.get("/audit").status_code == 200
    r = audrey.post(
        "/uploads", {"size": 10, "sha256": "sha256:" + "0" * 64, "kind": "image", "format": "nrrd"}
    )
    assert r.status_code == 403 and "image:upload" in r.json()["detail"]
    bad = anna.post("/uploads", {"size": -1, "sha256": "nope", "kind": "image", "format": "dcm"})
    assert bad.status_code == 422 and {f["field"] for f in bad.json()["fields"]} >= {
        "size",
        "sha256",
        "format",
    }
    me = anna.get("/auth/me").json()
    assert "annotation:create" in me["permissions"] and "annotation:review" not in me["permissions"]


def test_user_management(env: dict[str, Any]) -> None:
    admin = env["admin_client"]
    weak = admin.post(
        "/users",
        {
            "username": "newbie",
            "display_name": "New",
            "roles": ["viewer"],
            "temporary_password": "newbie-password",  # pragma: allowlist secret
        },
    )
    assert weak.status_code == 422  # contains the user name
    r = admin.post(
        "/users",
        {
            "username": "newbie",
            "display_name": "New",
            "roles": ["viewer"],
            "temporary_password": PASSWORD,
        },
    )
    assert r.status_code == 201 and r.json()["must_change_password"] is True
    uid = r.json()["id"]
    assert (
        admin.post(
            "/users",
            {
                "username": "newbie",
                "display_name": "x",
                "roles": ["viewer"],
                "temporary_password": PASSWORD,
            },
        ).status_code
        == 409
    )
    assert admin.patch(f"/users/{uid}", {"roles": ["wizard"]}).status_code == 422
    assert admin.patch(f"/users/{uid}", {"is_active": False}).json()["is_active"] is False
    assert Client(env["app"]).login("newbie")["status"] == 401
    me = admin.get("/auth/me").json()["user"]["id"]
    assert admin.patch(f"/users/{me}", {"is_active": False}).status_code == 409


# --- models, images, predictions, annotations ------------------------------------------------
def test_full_research_workflow(env: dict[str, Any]) -> None:
    anna, rita, max_ = signed_in(env, "anna"), signed_in(env, "rita"), signed_in(env, "max")
    image = None
    data = _volume_bytes()
    up = upload(anna, data)
    r = anna.post("/images", {"upload_id": up["upload_id"], "case_label": "PHANTOM-001"})
    assert r.status_code == 201, r.text
    image = r.json()
    assert image["shape"] == [3, 128, 96] and image["geometry"]["calibration_verified"] is False
    assert (
        anna.post(f"/images/{image['image_id']}/predictions", {"n_samples": 3}).status_code == 503
    )

    cands = max_.get("/models/candidates").json()
    assert cands[0]["path"] == "test-run/best.json" and cands[0]["registered"] is False
    assert max_.post("/models", {"path": "../../etc/passwd"}).status_code == 422
    model = max_.post(
        "/models", {"path": "test-run/best.json", "notes": "untrained test model"}
    ).json()
    assert model["status"] == "registered" and model["version"].startswith("unet@")
    assert max_.post(f"/models/{model['id']}/activate", {"statement": "short"}).status_code == 422
    # ADR-0020: a registered model needs a second person's approval before activation. With no
    # champion there is nothing to gate against, which the approver must acknowledge.
    r = max_.post(f"/models/{model['id']}/activate", {"statement": "Activate for software tests"})
    assert r.status_code == 409 and "approved" in r.json()["detail"]
    r = rita.post(f"/models/{model['id']}/approve", {"statement": "Initial test model, no gates"})
    assert r.status_code == 409 and "no champion" in r.json()["detail"]
    r = rita.post(
        f"/models/{model['id']}/approve",
        {"statement": "Initial test model, no gates", "acknowledge_policy": True},
    )
    assert r.status_code == 200 and r.json()["status"] == "approved"
    active = max_.post(
        f"/models/{model['id']}/activate", {"statement": "Activate for software tests"}
    )
    assert active.json()["status"] == "active"

    pred = anna.post(f"/images/{image['image_id']}/predictions", {"n_samples": 3, "seed": 1})
    assert pred.status_code == 201, pred.text
    pred = pred.json()
    assert pred["model_version"] == model["version"] and pred["metadata"]["model"][
        "trained_on_dataset"
    ].startswith("none@")
    pid = pred["prediction_id"]

    png = anna.get(f"/images/{image['image_id']}/bscans/1.png")
    assert png.headers["content-type"] == "image/png"
    assert np.asarray(PILImage.open(io.BytesIO(png.content))).shape == (128, 96)
    labels = np.asarray(
        PILImage.open(io.BytesIO(anna.get(f"/predictions/{pid}/bscans/1/labels.png").content))
    )
    assert labels.shape == (128, 96) and labels.min() >= 1 and labels.max() <= 6
    unc = anna.get(f"/predictions/{pid}/bscans/1/uncertainty.png?kind=mutual_information")
    assert unc.status_code == 200
    assert anna.get(f"/predictions/{pid}/bscans/9/labels.png").status_code == 404
    assert anna.get(f"/predictions/{pid}/uncertainty?kind=../x").status_code == 422

    edited = labels.copy()
    edited[:10, :10] = 0
    edited[60:64, :] = 3
    bad = anna.post(
        f"/images/{image['image_id']}/annotations/edits",
        {"parent_prediction_id": pid, "edits": [{"bscan": 1, "png_base64": _png(edited[:50])}]},
    )
    assert bad.status_code == 422
    bad_values = anna.post(
        f"/images/{image['image_id']}/annotations/edits",
        {"parent_prediction_id": pid, "edits": [{"bscan": 1, "png_base64": _png(edited * 0 + 9)}]},
    )
    assert bad_values.status_code == 422
    r = anna.post(
        f"/images/{image['image_id']}/annotations/edits",
        {
            "parent_prediction_id": pid,
            "note": "moved OPL",
            "edits": [{"bscan": 1, "png_base64": _png(edited)}],
        },
    )
    assert r.status_code == 201, r.text
    ann = r.json()
    assert ann["status"] == "draft" and ann["summary"]["edited_bscans"] == [1]
    assert ann["summary"]["changed_pixels"] == int((edited != labels).sum())
    stored = np.asarray(
        PILImage.open(
            io.BytesIO(anna.get(f"/annotations/{ann['annotation_id']}/bscans/1/labels.png").content)
        )
    )
    assert np.array_equal(stored, edited)

    aid = ann["annotation_id"]
    assert rita.post(f"/annotations/{aid}/submit").status_code == 403  # only the author
    warned = anna.post(f"/annotations/{aid}/submit")  # model output on a phantom has warnings
    assert warned.status_code == 409 and "acknowledged" in warned.json()["detail"]
    assert (
        anna.post(f"/annotations/{aid}/submit", {"acknowledge_warnings": True}).json()["status"]
        == "submitted"
    )
    assert (
        anna.post(f"/annotations/{aid}/approve", {"statement": "I approve my own work"}).status_code
        == 403
    )
    queue = rita.get("/reviews").json()
    assert any(q["annotation_id"] == aid and q["can_review"] for q in queue)
    assert rita.post(f"/annotations/{aid}/approve", {"statement": "ok"}).status_code == 422
    done = rita.post(
        f"/annotations/{aid}/approve", {"statement": "Reviewed B-scan 1 boundaries"}
    ).json()
    assert [e["status"] for e in done["events"]] == ["draft", "submitted", "approved"]
    assert done["events"][-1]["actor"] == "rita"
    assert (
        rita.post(
            f"/annotations/{aid}/reject", {"statement": "too late to reject this"}
        ).status_code
        == 409
    )

    dash = anna.get("/dashboard").json()
    assert dash["active_model"]["version"] == model["version"] and dash["counts"]["approved"] >= 1
    detail = anna.get(f"/images/{image['image_id']}").json()
    assert (
        detail["predictions"][0]["prediction_id"] == pid
        and detail["annotations"][0]["status"] == "approved"
    )
    env["image_id"], env["prediction_id"], env["model_id"] = image["image_id"], pid, model["id"]


def test_upload_edge_cases(env: dict[str, Any]) -> None:
    anna = signed_in(env, "anna")
    data = _volume_bytes(seed=5)
    import hashlib

    r = anna.post(
        "/uploads",
        {"size": len(data), "sha256": "sha256:" + "0" * 64, "kind": "image", "format": "nrrd"},
    )
    uid = r.json()["upload_id"]
    assert anna.put(f"/uploads/{uid}?offset=100", content=data[:10]).status_code == 409
    for off in range(0, len(data), 8192):
        anna.put(f"/uploads/{uid}?offset={off}", content=data[off : off + 8192])
    assert anna.post(f"/uploads/{uid}/complete").status_code == 422  # hash mismatch
    assert anna.get(f"/uploads/{uid}").json()["status"] == "failed"
    rita = signed_in(env, "rita")
    assert rita.get(f"/uploads/{uid}").status_code == 403  # another user's upload
    junk = b"not an image" * 50
    up = upload(anna, junk)
    assert anna.post("/images", {"upload_id": up["upload_id"]}).status_code == 422
    assert (
        anna.post("/images", {"upload_id": up["upload_id"], "case_label": "<script>"}).status_code
        == 422
    )
    big = anna.post(
        "/uploads",
        {
            "size": 5 * 2**30,
            "sha256": "sha256:" + hashlib.sha256(b"").hexdigest(),
            "kind": "image",
            "format": "nrrd",
        },
    )
    assert big.status_code == 413


def test_api_token_for_slicer(env: dict[str, Any]) -> None:
    anna = signed_in(env, "anna")
    tok = anna.post("/auth/tokens", {"name": "Slicer workstation", "days": 30}).json()
    assert tok["token"].startswith("rls_") and "not shown again" in tok["notice"]
    bearer = TestClient(env["app"])
    r = bearer.get("/api/v1/images", headers={"Authorization": f"Bearer {tok['token']}"})
    assert r.status_code == 200 and r.json()["total"] >= 1
    r = bearer.post(
        "/api/v1/auth/tokens",
        json={"name": "x"},
        headers={"Authorization": f"Bearer {tok['token']}"},
    )
    assert r.status_code == 403  # tokens cannot mint tokens
    assert all("token" not in t for t in anna.get("/auth/tokens").json())
    anna.delete(f"/auth/tokens/{tok['id']}")
    r = bearer.get("/api/v1/images", headers={"Authorization": f"Bearer {tok['token']}"})
    assert r.status_code == 401


def test_datasets_jobs_experiments_settings(env: dict[str, Any]) -> None:
    max_, anna, admin = signed_in(env, "max"), signed_in(env, "anna"), env["admin_client"]
    cands = max_.get("/datasets/candidates").json()
    assert cands == [
        {"path": "synthetic/abc123/index.json", "version": "synthetic@abc123", "registered": False}
    ]
    assert max_.post("/datasets", {"path": "../../../.env"}).status_code == 422
    ds = max_.post("/datasets", {"path": "synthetic/abc123/index.json"}).json()
    assert ds["summary"]["n_volumes"] == 1 and ds["research_only"] is True
    assert max_.get(f"/datasets/{ds['id']}").json()["integrity"] == "verified"
    assert anna.post("/datasets", {"path": "synthetic/abc123/index.json"}).status_code == 403

    configs = {c["path"]: c for c in max_.get("/jobs/configs").json()}
    assert configs["baseline.yaml"]["valid"] and not configs["broken.yaml"]["valid"]
    assert max_.post("/jobs", {"kind": "train", "config": "../secrets.yaml"}).status_code == 422
    assert max_.post("/jobs", {"kind": "train", "config": "broken.yaml"}).status_code == 422
    job = max_.post("/jobs", {"kind": "train", "config": "baseline.yaml", "note": "test"}).json()
    assert job["status"] == "queued"
    assert max_.post(f"/jobs/{job['id']}/cancel").json()["status"] == "cancelled"
    assert max_.post(f"/jobs/{job['id']}/cancel").status_code == 409
    unc = max_.post(
        "/jobs", {"kind": "uncertainty", "model_id": env["model_id"], "samples": 5}
    ).json()
    argv = build_argv(
        "uncertainty", unc["params"], env["settings"], "checkpoints/test-run/best.json"
    )
    assert argv[-4:] == ["--samples", "5", "--seed", "0"] and all(isinstance(a, str) for a in argv)
    assert anna.post("/jobs", {"kind": "train", "config": "baseline.yaml"}).status_code == 403

    exps = max_.get("/experiments").json()
    assert exps[0]["run"] == "test-run"
    assert max_.get("/experiments/..%2F..%2Fapi").status_code in (404, 422)
    assert max_.get("/reports/asset?path=../../.env").status_code == 422

    assert (
        admin.put(
            "/settings/system", json={"values": {"inference.max_mc_samples": 500}}
        ).status_code
        == 422
    )
    assert (
        admin.put(
            "/settings/system", json={"values": {"inference.default_mc_samples": 40}}
        ).status_code
        == 422
    )
    ok = admin.put("/settings/system", json={"values": {"inference.max_mc_samples": 20}})
    assert ok.status_code == 200 and ok.json()["inference.max_mc_samples"] == 20
    assert anna.put("/settings/system", json={"values": {}}).status_code == 403
    assert anna.post(f"/images/{env['image_id']}/predictions", {"n_samples": 25}).status_code == 422


def test_audit_chain_append_only_and_export(env: dict[str, Any]) -> None:
    audrey = signed_in(env, "audrey")
    v = audrey.get("/audit/verify").json()
    assert v["valid"] is True and v["records"] > 20
    page = audrey.get("/audit?action=annotation.&limit=5").json()
    assert all(i["action"].startswith("annotation.") for i in page["items"])
    csv = audrey.get("/audit/export.csv")
    assert csv.status_code == 200 and csv.text.startswith("seq,ts,actor")
    engine = create_engine(DB_URL)
    for table in ("audit_log", "predictions", "annotations", "annotation_events", "images"):
        with pytest.raises(DBAPIError, match="append-only"), engine.begin() as c:
            c.execute(text(f"DELETE FROM {table}"))  # noqa: S608
    with pytest.raises(DBAPIError, match="append-only"), engine.begin() as c:
        c.execute(text("UPDATE audit_log SET actor_name = 'mallory' WHERE seq = 1"))
    engine.dispose()


def test_schema_matches_models(env: dict[str, Any]) -> None:
    from alembic.autogenerate import compare_metadata
    from alembic.runtime.migration import MigrationContext

    engine = create_engine(DB_URL)
    with engine.connect() as c:
        diff = compare_metadata(MigrationContext.configure(c), Base.metadata)
    engine.dispose()
    assert diff == [], f"models and migrations drifted: {diff}"


def test_health_is_public_and_minimal(env: dict[str, Any]) -> None:
    r = TestClient(env["app"]).get("/api/v1/health").json()
    assert r == {
        "status": "ok",
        "database": True,
        "api_version": r["api_version"],
        "research_only": True,
    }
