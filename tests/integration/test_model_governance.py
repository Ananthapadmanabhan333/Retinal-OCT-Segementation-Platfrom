"""Champion-challenger governance (ADR-0020) against the PostgreSQL TEST database.

Models are UNTRAINED random-weight test models; gate reports are hand-built JSON inputs for
the platform's decision logic (the gate computations themselves are unit-tested in
``tests/unit/test_continual_learning.py``). Nothing here is a measured result.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import SimpleITK as sitk  # noqa: N813
from fastapi.testclient import TestClient
from PIL import Image as PILImage
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from RetinaLayerSegLib.synthetic import phantom
from rls_api.app import create_app
from rls_api.db import Database
from rls_api.db.models import Job, User
from rls_api.devtools import bootstrap_test_platform, make_untrained_checkpoint
from rls_api.security.crypto import hash_password
from rls_api.services.blobcrypto import new_key
from rls_api.services.jobs import Worker
from rls_api.settings import REPO_ROOT, Settings, load_env_file

DB_URL = load_env_file(REPO_ROOT / ".env").get("RLS_TEST_DATABASE_URL") or ""
pytestmark = pytest.mark.skipif(
    not DB_URL.startswith("postgresql"), reason="RLS_TEST_DATABASE_URL not set"
)
PASSWORD = "Gov-Test-Passphrase-57"  # pragma: allowlist secret  # noqa: S105 - test-only
Z, H, W = 3, 64, 48


class C:
    """Session client: signs in and sends the CSRF token."""

    def __init__(self, app: Any, username: str) -> None:
        self.http = TestClient(app)
        r = self.http.post("/api/v1/auth/login", json={"username": username, "password": PASSWORD})
        assert r.status_code == 200 and r.json()["stage"] == "full", r.text
        self.h = {"X-CSRF-Token": r.json()["csrf_token"]}

    def get(self, path: str) -> Any:
        return self.http.get(f"/api/v1{path}")

    def post(self, path: str, body: Any = None) -> Any:
        return self.http.post(f"/api/v1{path}", json=body, headers=self.h)

    def put(self, path: str, body: Any) -> Any:
        return self.http.put(f"/api/v1{path}", json=body, headers=self.h)


def _upload_image(c: C, seed: int, pseudonym: str | None) -> str:
    img, _, info = phantom(Z, H, W, seed=seed)
    image = sitk.GetImageFromArray(img)
    image.SetSpacing(info["spacing_xyz_mm"])  # type: ignore[no-untyped-call]
    path = Path(__file__).parent / f"_gov_{seed}.nrrd"
    try:
        sitk.WriteImage(image, str(path), True)
        data = path.read_bytes()
    finally:
        path.unlink(missing_ok=True)
    up = c.post(
        "/uploads",
        {
            "size": len(data),
            "sha256": "sha256:" + hashlib.sha256(data).hexdigest(),
            "kind": "image",
            "format": "nrrd",
        },
    ).json()
    c.http.put(f"/api/v1/uploads/{up['upload_id']}?offset=0", content=data, headers=c.h)
    assert c.post(f"/uploads/{up['upload_id']}/complete").status_code == 200
    body: dict[str, Any] = {"upload_id": up["upload_id"], "case_label": f"GOV-{seed}"}
    if pseudonym:
        body["subject_pseudonym"] = pseudonym
    r = c.post("/images", body)
    assert r.status_code == 201, r.text
    return str(r.json()["image_id"])


def _png(a: np.ndarray) -> str:
    buf = io.BytesIO()
    PILImage.fromarray(a.astype(np.uint8), mode="L").save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode()


def _read_png(content: bytes) -> np.ndarray:
    return np.asarray(PILImage.open(io.BytesIO(content)))


def layered(h: int = H, w: int = W) -> np.ndarray:
    """A clean, ordered 6-band label map (band + 1 encoding) used as a software test input."""
    edges = [0, 12, 24, 34, 40, 46, h]
    out = np.zeros((h, w), np.uint8)
    for b in range(6):
        out[edges[b] : edges[b + 1]] = b + 1
    return out


def _clean_version(c: C, image_id: str, parent: dict[str, str], note: str = "") -> dict[str, Any]:
    """A version whose every B-scan is the clean layered map: no quality warnings."""
    edits = [{"bscan": k, "png_base64": _png(layered())} for k in range(Z)]
    r = c.post(f"/images/{image_id}/annotations/edits", {**parent, "note": note, "edits": edits})
    assert r.status_code == 201, r.text
    return dict(r.json())


USERS = (
    ("anna", ["annotator"]),
    ("rita", ["reviewer"]),
    ("remy", ["reviewer"]),
    ("max", ["ml_engineer"]),
    ("mia", ["ml_engineer"]),
    ("adm", ["admin"]),
)


@pytest.fixture(scope="module")
def env(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, Any]]:
    root = tmp_path_factory.mktemp("gov")
    bootstrap_test_platform(DB_URL, root / "api", REPO_ROOT, root)
    db = Database(DB_URL)
    with db.session() as s:
        for name, roles in USERS:
            s.add(
                User(
                    username=name,
                    display_name=name,
                    roles=roles,
                    password_hash=hash_password(PASSWORD),
                    must_change_password=False,
                    mfa_enabled=False,
                )
            )
    settings = Settings(
        data_key=new_key(),  # encryption at rest on, fresh key per run
        database_url=DB_URL,
        secret_key="g" * 48,
        data_dir=root / "api",
        repo_root=root,
        device="cpu",
        chunk_size=1 << 20,
        max_chunk_size=1 << 21,
    )
    app = create_app(settings, db)
    clients = {u: C(app, u) for u, roles in USERS if roles != ["admin"]}
    champion = next(m for m in clients["max"].get("/models").json() if m["status"] == "active")
    yield {
        "app": app,
        "c": clients,
        "root": root,
        "db": db,
        "settings": settings,
        "champion": champion,
        "worker": Worker(settings, db, wait_for_idle_gpu=False),
    }
    db.dispose()


def _user_id(db: Database, name: str) -> str:
    with db.session() as s:
        return str(
            s.execute(text("SELECT id FROM users WHERE username = :u"), {"u": name}).scalar()
        )


def _candidate(env: dict[str, Any], seed: int, requested_by: str = "max") -> dict[str, Any]:
    """Register an untrained checkpoint the way a finished learning job does."""
    directory = env["root"] / "checkpoints" / "candidates" / f"cand-{seed}"
    manifest = make_untrained_checkpoint(directory, REPO_ROOT, seed=seed)
    with env["db"].session() as s:
        job = Job(
            kind="learn",
            params={
                "method": "replay",
                "seed": seed,
                "champion_id": env["champion"]["id"],
                "snapshot_id": f"snap-{seed}",
                "entry_ids": [],
            },
            created_by=_user_id(env["db"], requested_by),
            status="running",
        )
        s.add(job)
        s.flush()
        job_id = job.id
    with env["db"].session() as s:
        job = s.get(Job, job_id)
        out = env["worker"].register_outputs(job, f"... candidate manifest: {manifest}\n")
    return {"id": out["candidate_model_id"], "job_id": job_id, "manifest": manifest}


def _gate(env: dict[str, Any], model_id: str, passed: bool, status: str = "provisional") -> str:
    """Store a gate report the way a finished gate job does."""
    path = env["root"] / "checkpoints" / "candidates" / f"gate-{model_id}-{passed}.json"
    report = {
        "passed": passed,
        "policy": {"version": "gp-test", "status": status, "hash": "sha256:" + "0" * 64},
        "gate_set_uses": 1,
        "gates": [
            {
                "key": "forgetting",
                "title": "No forgetting",
                "passed": passed,
                "evaluable": True,
                "detail": "hand-built test input",
            }
        ],
        "summary": {},
    }
    path.write_text(json.dumps(report), encoding="utf-8")
    with env["db"].session() as s:
        job = Job(
            kind="gates",
            params={"model_id": model_id, "champion_id": env["champion"]["id"]},
            created_by=_user_id(env["db"], "max"),
            status="running",
        )
        s.add(job)
        s.flush()
        job_id = job.id
    with env["db"].session() as s:
        out = env["worker"].register_outputs(s.get(Job, job_id), f"gate report: {path}\n")
    return str(out["gate_report_id"])


def _status(c: C, model_id: str) -> str:
    return str(c.get(f"/models/{model_id}/lifecycle").json()["model"]["status"])


STATEMENT = "Reviewed the gate report and lineage."


def test_a_candidate_cannot_become_active_without_gates_and_second_person_approval(
    env: dict[str, Any],
) -> None:
    c = env["c"]
    max_, mia, rita, remy = c["max"], c["mia"], c["rita"], c["remy"]
    cand = _candidate(env, seed=11)
    life = max_.get(f"/models/{cand['id']}/lifecycle").json()
    assert life["model"]["status"] == "candidate" and life["model"]["parent_model_id"]
    assert life["lineage"]["job_id"] == cand["job_id"] and not life["is_champion"]
    assert "no gate report against the current champion" in life["approval_blockers"]

    # no automatic or premature activation
    assert max_.post(f"/models/{cand['id']}/activate", {"statement": STATEMENT}).status_code == 409
    r = rita.post(f"/models/{cand['id']}/approve", {"statement": STATEMENT})
    assert r.status_code == 409 and "gate report" in r.json()["detail"]

    # failed gates block approval
    _gate(env, cand["id"], passed=False)
    assert _status(max_, cand["id"]) == "gates_failed"
    r = rita.post(
        f"/models/{cand['id']}/approve", {"statement": STATEMENT, "acknowledge_policy": True}
    )
    assert r.status_code == 409 and "did not pass" in r.json()["detail"]

    # passed gates -> validated; provisional policy must be acknowledged
    _gate(env, cand["id"], passed=True)
    assert _status(max_, cand["id"]) == "validated"
    r = rita.post(f"/models/{cand['id']}/approve", {"statement": STATEMENT})
    assert r.status_code == 409 and "provisional" in r.json()["detail"]

    # permissions and the two-person rule
    assert (
        mia.post(f"/models/{cand['id']}/approve", {"statement": STATEMENT}).status_code == 403
    )  # ML engineers do not hold model:approve
    r = remy.post(
        f"/models/{cand['id']}/approve", {"statement": "short", "acknowledge_policy": True}
    )
    assert r.status_code == 422  # statement too short

    r = rita.post(
        f"/models/{cand['id']}/approve", {"statement": STATEMENT, "acknowledge_policy": True}
    )
    assert r.status_code == 200 and r.json()["status"] == "approved"
    assert rita.post(f"/models/{cand['id']}/activate", {"statement": STATEMENT}).status_code == 403

    # activation by the ML engineer; the old champion is superseded, not deleted
    r = max_.post(f"/models/{cand['id']}/activate", {"statement": "Approved challenger promoted."})
    assert r.status_code == 200 and r.json()["status"] == "active"
    assert _status(max_, env["champion"]["id"]) == "superseded"
    active = [m for m in max_.get("/models").json() if m["status"] == "active"]
    assert [m["id"] for m in active] == [cand["id"]]
    events = [e["event"] for e in max_.get(f"/models/{cand['id']}/lifecycle").json()["events"]]
    assert events == ["registered", "gates_failed", "gates_passed", "approved", "activated"]
    env["approved_candidate"] = cand


def test_the_training_requester_cannot_approve_its_candidate(env: dict[str, Any]) -> None:
    c = env["c"]
    # a reviewer who requested a learning run (hypothetically) is refused as approver
    cand = _candidate(env, seed=12, requested_by="rita")
    # gate against the current champion, which changed in the previous test
    env_now = {**env, "champion": {"id": env["approved_candidate"]["id"]}}
    _gate(env_now, cand["id"], passed=True)
    r = c["rita"].post(
        f"/models/{cand['id']}/approve", {"statement": STATEMENT, "acknowledge_policy": True}
    )
    assert r.status_code == 403 and "cannot approve" in r.json()["detail"]
    assert (
        c["remy"]
        .post(f"/models/{cand['id']}/reject", {"statement": "Not needed after all, rejected."})
        .status_code
        == 200
    )
    assert _status(c["max"], cand["id"]) == "rejected"
    r = c["max"].post(f"/models/{cand['id']}/gates")
    assert r.status_code == 409  # a rejected model is no longer a challenger


def test_gate_reports_are_tied_to_the_champion_of_their_time(env: dict[str, Any]) -> None:
    c = env["c"]
    cand = _candidate(env, seed=13)
    _gate(env, cand["id"], passed=True)  # against the ORIGINAL champion, now superseded
    life = c["max"].get(f"/models/{cand['id']}/lifecycle").json()
    assert life["model"]["status"] == "gates_failed"  # passed, but not against the champion
    assert life["latest_against_champion"] is None
    r = c["rita"].post(
        f"/models/{cand['id']}/approve", {"statement": STATEMENT, "acknowledge_policy": True}
    )
    assert r.status_code == 409


def test_rollback_restores_a_previously_active_model_only(env: dict[str, Any]) -> None:
    c = env["c"]
    max_, original = c["max"], env["champion"]["id"]
    never_active = _candidate(env, seed=14)
    r = max_.post(f"/models/{never_active['id']}/rollback", {"statement": "Try a rollback here."})
    assert r.status_code == 409
    r = max_.post(f"/models/{original}/rollback", {"statement": "Restore the previous champion."})
    assert r.status_code == 200 and r.json()["status"] == "active"
    assert _status(max_, env["approved_candidate"]["id"]) == "superseded"
    events = max_.get(f"/models/{original}/lifecycle").json()["events"]
    assert [e["event"] for e in events][-2:] == ["superseded", "rolled_back"]
    assert (
        c["anna"].post(f"/models/{original}/rollback", {"statement": STATEMENT}).status_code == 403
    )
    # the champion cannot be retired while active
    r = max_.post(f"/models/{original}/retire", {"statement": "Retire while active? No."})
    assert r.status_code == 409


def test_an_approval_is_void_once_the_champion_changes(env: dict[str, Any]) -> None:
    """Review H1: approved against champion X, X replaced -> the approval cannot be used."""
    c = env["c"]
    max_, rita, original = c["max"], c["rita"], env["champion"]["id"]
    cand = _candidate(env, seed=15)
    _gate(env, cand["id"], passed=True)  # against the original champion, active again
    r = rita.post(
        f"/models/{cand['id']}/approve", {"statement": STATEMENT, "acknowledge_policy": True}
    )
    assert r.status_code == 200
    r = max_.post(
        f"/models/{env['approved_candidate']['id']}/rollback",
        {"statement": "Champion changes after the approval."},
    )
    assert r.status_code == 200
    r = max_.post(f"/models/{cand['id']}/activate", {"statement": "Stale approval, must fail."})
    assert r.status_code == 409 and "champion changed" in r.json()["detail"]
    assert _status(max_, cand["id"]) == "approved"
    # back to the original champion for the tests that follow
    r = max_.post(f"/models/{original}/rollback", {"statement": "Restore the original champion."})
    assert r.status_code == 200


def test_learning_run_snapshots_the_queue_and_exports_a_valid_bundle(env: dict[str, Any]) -> None:
    c = env["c"]
    anna, rita, max_ = c["anna"], c["rita"], c["max"]
    r = max_.post("/learning-runs", {"method": "replay"})
    assert r.status_code == 409 and "no queued entries" in r.json()["detail"]

    image_id = _upload_image(anna, seed=31, pseudonym="SUBJ-0100")
    pred = anna.post(f"/images/{image_id}/predictions", {"n_samples": 2, "seed": 0}).json()
    v = _clean_version(anna, image_id, {"parent_prediction_id": pred["prediction_id"]}, "gov")
    assert anna.post(f"/annotations/{v['annotation_id']}/submit").status_code == 200
    r = rita.post(f"/annotations/{v['annotation_id']}/approve", {"statement": "Checked layers."})
    assert r.status_code == 200
    queue = max_.get("/learning-queue?status=queued").json()["items"]
    assert len(queue) == 1

    assert anna.post("/learning-runs", {"method": "replay"}).status_code == 403
    assert max_.post("/learning-runs", {"method": "magic"}).status_code == 422
    job = max_.post("/learning-runs", {"method": "replay", "seed": 3}).json()
    assert job["kind"] == "learn" and job["params"]["entry_ids"] == [queue[0]["id"]]
    with env["db"].session() as s:
        extra = env["worker"]._prepare(s.get(Job, job["id"]))
    bundle = Path(extra["bundle"])
    meta = json.loads((bundle / "bundle.json").read_text(encoding="utf-8"))
    (entry,) = meta["entries"]
    assert entry["annotation_status"] == "approved" and entry["status"] == "queued"
    assert entry["subject_pseudonym"] == "SUBJ-0100"
    with np.load(bundle / f"{entry['entry_id']}.npz") as z:
        assert z["image"].shape == z["labels"].shape
        assert set(np.unique(z["labels"]).tolist()) <= set(range(7))
    assert extra["champion_manifest"].endswith("best.json")
    assert meta["skipped"] == {}

    # Review H2: an entry withdrawn after the snapshot is never exported
    job2 = max_.post("/learning-runs", {"method": "replay", "seed": 4}).json()
    r = max_.post(
        f"/learning-queue/{queue[0]['id']}/withdraw", {"reason": "Consent withdrawn by subject."}
    )
    assert r.status_code == 200, r.text
    with env["db"].session() as s, pytest.raises(ValueError, match="withdrawn"):
        env["worker"]._prepare(s.get(Job, job2["id"]))
    assert not (env["settings"].data_dir / "learning" / job2["id"]).exists()  # nothing left


def test_lifecycle_records_are_append_only(env: dict[str, Any]) -> None:
    engine = create_engine(DB_URL)
    try:
        for stmt in (
            "UPDATE model_events SET statement = 'x'",
            "DELETE FROM model_events",
            "UPDATE gate_reports SET passed = true",
            "TRUNCATE gate_reports CASCADE",
        ):
            with pytest.raises(DBAPIError), engine.begin() as conn:
                conn.execute(text(stmt))
    finally:
        engine.dispose()


def test_lifecycle_changes_are_audited(env: dict[str, Any]) -> None:
    engine = create_engine(DB_URL)
    try:
        with engine.begin() as conn:
            actions = {r[0] for r in conn.execute(text("SELECT action FROM audit_log"))}
    finally:
        engine.dispose()
    for action in (
        "model.candidate_registered",
        "gates.completed",
        "model.approved",
        "model.rejected",
        "model.activated",
        "model.rolled_back",
        "learning_run.requested",
    ):
        assert action in actions, action


def test_jobs_left_running_by_a_dead_worker_are_failed_and_cleaned(env: dict[str, Any]) -> None:
    """Review M1: a crashed worker must not leave jobs 'running' or bundles on disk."""
    import socket

    host = socket.gethostname()
    with env["db"].session() as s:
        dead = Job(kind="learn", params={}, created_by=_user_id(env["db"], "max"), status="running")
        alive = Job(
            kind="learn", params={}, created_by=_user_id(env["db"], "max"), status="running"
        )
        dead.worker = f"{host}:999999:dead00"  # no such process
        import os

        alive.worker = f"{host}:{os.getppid()}:abc123"  # a live process (pytest's parent)
        s.add_all([dead, alive])
        s.flush()
        dead_id, alive_id = dead.id, alive.id
    left = env["settings"].data_dir / "learning" / dead_id / "bundle"
    left.mkdir(parents=True)
    (left / "x.npz").write_bytes(b"plaintext")
    assert env["worker"].reap_orphans() >= 1
    with env["db"].session() as s:
        assert s.get(Job, dead_id).status == "failed"
        assert s.get(Job, alive_id).status == "running"
        s.get(Job, alive_id).status = "failed"  # tidy for other tests
    assert not left.parent.exists()
