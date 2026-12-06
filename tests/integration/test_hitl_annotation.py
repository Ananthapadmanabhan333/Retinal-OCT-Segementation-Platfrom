"""Human-in-the-loop annotation (ADR-0019): consistency, history preservation, ground truth,
quality gating, learning queue, pseudonyms and RBAC, against the PostgreSQL TEST database.

Inference uses an UNTRAINED test model and synthetic phantoms. Hand-built layered label maps
are test inputs for the software, not annotations of anything.
"""

from __future__ import annotations

import base64
import hashlib
import io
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
from rls_api.db.models import User
from rls_api.devtools import bootstrap_test_platform
from rls_api.security.crypto import hash_password
from rls_api.services.blobcrypto import new_key
from rls_api.settings import REPO_ROOT, Settings, load_env_file

DB_URL = load_env_file(REPO_ROOT / ".env").get("RLS_TEST_DATABASE_URL") or ""
pytestmark = pytest.mark.skipif(
    not DB_URL.startswith("postgresql"), reason="RLS_TEST_DATABASE_URL not set"
)
PASSWORD = "Hitl-Test-Passphrase-91"  # pragma: allowlist secret  # noqa: S105 - test-only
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


@pytest.fixture(scope="module")
def env(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, Any]]:
    root = tmp_path_factory.mktemp("hitl")
    bootstrap_test_platform(DB_URL, root / "api", REPO_ROOT, root)  # active untrained model
    db = Database(DB_URL)
    with db.session() as s:
        for name, roles in (
            ("anna", ["annotator"]),
            ("bob", ["annotator"]),
            ("rita", ["reviewer"]),
            ("remy", ["reviewer"]),
            ("max", ["ml_engineer"]),
            ("audrey", ["auditor"]),
            ("vic", ["viewer"]),
        ):
            s.add(
                User(
                    username=name,
                    display_name=name,
                    roles=roles,
                    password_hash=hash_password(PASSWORD),
                    must_change_password=False,
                )
            )
    settings = Settings(
        data_key=new_key(),  # encryption at rest on, fresh key per run
        database_url=DB_URL,
        secret_key="h" * 48,
        data_dir=root / "api",
        repo_root=root,
        device="cpu",
        chunk_size=1 << 20,
        max_chunk_size=1 << 21,
    )
    app = create_app(settings, db)
    clients = {u: C(app, u) for u in ("anna", "bob", "rita", "remy", "max", "audrey", "vic")}
    anna = clients["anna"]
    image_id = _upload_image(anna, seed=1, pseudonym=None)
    pred = anna.post(f"/images/{image_id}/predictions", {"n_samples": 2, "seed": 0})
    assert pred.status_code == 201, pred.text
    yield {
        "app": app,
        "c": clients,
        "image_id": image_id,
        "pid": pred.json()["prediction_id"],
        "model_version": pred.json()["model_version"],
    }
    db.dispose()


def _upload_image(c: C, seed: int, pseudonym: str | None) -> str:
    img, _, info = phantom(Z, H, W, seed=seed)
    image = sitk.GetImageFromArray(img)
    image.SetSpacing(info["spacing_xyz_mm"])  # type: ignore[no-untyped-call]
    path = Path(__file__).parent / f"_hitl_{seed}.nrrd"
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
    body: dict[str, Any] = {"upload_id": up["upload_id"], "case_label": f"HITL-{seed}"}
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


# --- history preservation ---------------------------------------------------------------------
def test_revisions_never_overwrite_parents_and_history_is_complete(env: dict[str, Any]) -> None:
    anna, image_id, pid = env["c"]["anna"], env["image_id"], env["pid"]
    pred_before = anna.get(f"/predictions/{pid}/labels").content
    v1 = _clean_version(anna, image_id, {"parent_prediction_id": pid}, "v1")
    v1_png_before = anna.get(f"/annotations/{v1['annotation_id']}/bscans/1/labels.png").content
    v1_nrrd_before = anna.get(f"/annotations/{v1['annotation_id']}/labels").content

    edited = layered()
    edited[20:24, :] = 3  # move the ILM-OPL / OPL-ISOS boundary up by 4 rows on B-scan 1
    v2 = anna.post(
        f"/images/{image_id}/annotations/edits",
        {
            "parent_annotation_id": v1["annotation_id"],
            "note": "v2",
            "edits": [{"bscan": 1, "png_base64": _png(edited)}],
        },
    )
    assert v2.status_code == 201, v2.text
    v2 = v2.json()

    # Lineage metadata on every version.
    assert (v1["revision"], v2["revision"]) == (1, 2)
    assert v1["root_prediction_id"] == v2["root_prediction_id"] == pid
    assert v1["model_version"] == v2["model_version"] == env["model_version"]
    assert (
        v2["parent_annotation_id"] == v1["annotation_id"] and v1["labels_blob"] != v2["labels_blob"]
    )
    assert v2["image_id"] == image_id and v2["author"] == "anna" and v2["status"] == "draft"

    # Parents are byte-for-byte unchanged after the child was created.
    assert (
        anna.get(f"/annotations/{v1['annotation_id']}/bscans/1/labels.png").content == v1_png_before
    )
    assert anna.get(f"/annotations/{v1['annotation_id']}/labels").content == v1_nrrd_before
    assert anna.get(f"/predictions/{pid}/labels").content == pred_before
    assert (
        anna.get(f"/annotations/{v1['annotation_id']}").json()["labels_blob"] == v1["labels_blob"]
    )

    hist = anna.get(f"/annotations/{v2['annotation_id']}/history").json()
    assert hist["original_prediction"]["prediction_id"] == pid
    assert [r["annotation_id"] for r in hist["revisions"]] == [
        v1["annotation_id"],
        v2["annotation_id"],
    ]
    assert hist["revisions"][-1]["is_selected"] is True
    v1_hist = anna.get(f"/annotations/{v1['annotation_id']}/history").json()
    assert [r["annotation_id"] for r in v1_hist["later_revisions"]] == [v2["annotation_id"]]
    env["v1"], env["v2"], env["edited"] = v1, v2, edited


def test_database_refuses_changes_to_history(env: dict[str, Any]) -> None:
    engine = create_engine(DB_URL)
    statements = [
        "UPDATE annotations SET note = 'x'",
        "UPDATE annotations SET labels_blob = labels_blob",
        "DELETE FROM annotation_events",
        "UPDATE annotation_events SET status = 'approved'",
        "DELETE FROM predictions",
        "TRUNCATE annotations CASCADE",
    ]
    for sql in statements:
        with pytest.raises(DBAPIError, match="append-only"), engine.begin() as c:
            c.execute(text(sql))
    engine.dispose()


# --- consistency ------------------------------------------------------------------------------
def test_comparison_and_boundaries_are_consistent_with_the_label_maps(env: dict[str, Any]) -> None:
    anna, pid, v1, v2 = env["c"]["anna"], env["pid"], env["v1"], env["v2"]
    cmp_parent = anna.get(f"/annotations/{v2['annotation_id']}/comparison?against=parent").json()
    assert cmp_parent["against"] == {"kind": "annotation", "id": v1["annotation_id"]}
    assert cmp_parent["changed_pixels"] == 4 * W and cmp_parent["per_bscan_changed"] == {"1": 4 * W}
    shift = {b["boundary"]: b for b in cmp_parent["boundary_shift"]}
    assert (
        shift[1]["max_px"] == 4.0
        and shift[1]["columns_moved"] == W
        and shift[0]["columns_moved"] == 0
    )

    cmp_orig = anna.get(f"/annotations/{v2['annotation_id']}/comparison").json()
    expected = 0
    for k in range(Z):
        pred_k = _read_png(anna.get(f"/predictions/{pid}/bscans/{k}/labels.png").content)
        v2_k = _read_png(
            anna.get(f"/annotations/{v2['annotation_id']}/bscans/{k}/labels.png").content
        )
        expected += int((pred_k != v2_k).sum())
    assert cmp_orig["changed_pixels"] == expected == sum(cmp_orig["per_bscan_changed"].values())

    bounds = anna.get(f"/annotations/{v2['annotation_id']}/boundaries").json()
    assert bounds["bscans"][0][0][0] == 12.0 and bounds["bscans"][1][1][0] == 20.0  # moved boundary
    assert len(bounds["boundaries"]) == 5 and bounds["boundaries"][0] == "vitreous|ilm_opl"
    q = anna.get(f"/annotations/{v2['annotation_id']}/quality").json()
    assert q["stored"] is True and q["warnings"] == [] and q["version"] == "qc-v1"


def test_quality_gating_blocks_empty_and_requires_acknowledgement(env: dict[str, Any]) -> None:
    anna, image_id, pid = env["c"]["anna"], env["image_id"], env["pid"]
    empty = [{"bscan": k, "png_base64": _png(np.zeros((H, W)))} for k in range(Z)]
    r = anna.post(
        f"/images/{image_id}/annotations/edits", {"parent_prediction_id": pid, "edits": empty}
    )
    assert r.status_code == 422 and "empty" in r.json()["detail"]
    holed = layered()
    holed[30, 10] = 0  # unlabelled pixel inside the retina
    hv = anna.post(
        f"/images/{image_id}/annotations/edits",
        {
            "parent_annotation_id": env["v1"]["annotation_id"],
            "edits": [{"bscan": 0, "png_base64": _png(holed)}],
        },
    ).json()
    assert [w["code"] for w in hv["quality"]["warnings"]] == ["unlabelled_inside_retina"]
    r = anna.post(f"/annotations/{hv['annotation_id']}/submit", {"statement": ""})
    assert r.status_code == 409 and "acknowledged" in r.json()["detail"]
    r = anna.post(f"/annotations/{hv['annotation_id']}/submit", {"acknowledge_warnings": True})
    assert r.status_code == 200 and r.json()["status"] == "submitted"
    ev = anna.get(f"/annotations/{hv['annotation_id']}/events").json()
    assert ev[-1]["details"]["acknowledged_warnings"] == ["unlabelled_inside_retina"]
    env["holed"] = hv


# --- ground truth and review ------------------------------------------------------------------
def test_only_the_latest_approved_version_is_ground_truth(env: dict[str, Any]) -> None:
    c, image_id = env["c"], env["image_id"]
    anna, rita, remy = c["anna"], c["rita"], c["remy"]
    v1, v2 = env["v1"], env["v2"]
    assert anna.get(f"/images/{image_id}/ground-truth").json()["annotation"] is None
    assert anna.post(f"/annotations/{v1['annotation_id']}/submit").json()["status"] == "submitted"
    assert (
        anna.get(f"/images/{image_id}/ground-truth").json()["annotation"] is None
    )  # submitted is not GT
    assert (
        anna.post(
            f"/annotations/{v1['annotation_id']}/approve", {"statement": "approve my own"}
        ).status_code
        == 403
    )
    assert (
        rita.post(
            f"/annotations/{v1['annotation_id']}/approve", {"statement": "Checked all B-scans"}
        ).status_code
        == 200
    )
    assert (
        remy.post(
            f"/annotations/{v1['annotation_id']}/approve", {"statement": "A second decision"}
        ).status_code
        == 409
    )
    gt = anna.get(f"/images/{image_id}/ground-truth").json()["annotation"]
    assert gt["annotation_id"] == v1["annotation_id"] and gt["ground_truth"] is True

    # The holed version is rejected: never ground truth.
    hv = env["holed"]
    rej = rita.post(
        f"/annotations/{hv['annotation_id']}/reject", {"statement": "Fill the hole on B-scan 1"}
    ).json()
    assert rej["status"] == "rejected" and rej["ground_truth"] is False

    assert anna.post(f"/annotations/{v2['annotation_id']}/submit").status_code == 200
    assert anna.get(f"/annotations/{v2['annotation_id']}").json()["ground_truth"] is False
    assert (
        remy.post(
            f"/annotations/{v2['annotation_id']}/approve", {"statement": "Boundary move is right"}
        ).status_code
        == 200
    )
    assert (
        anna.get(f"/images/{image_id}/ground-truth").json()["annotation"]["annotation_id"]
        == v2["annotation_id"]
    )
    old = anna.get(f"/annotations/{v1['annotation_id']}").json()
    assert (
        old["status"] == "approved" and old["ground_truth"] is False
    )  # approved history, superseded
    hist = anna.get(f"/annotations/{v2['annotation_id']}/history").json()
    assert hist["ground_truth_annotation_id"] == v2["annotation_id"]
    assert [e["status"] for e in hist["revisions"][0]["events"]] == [
        "draft",
        "submitted",
        "approved",
    ]


# --- learning queue ---------------------------------------------------------------------------
def test_learning_queue_eligibility_supersession_and_withdrawal(env: dict[str, Any]) -> None:
    c, image_id = env["c"], env["image_id"]
    max_, rita, audrey, anna = c["max"], c["rita"], c["audrey"], c["anna"]
    queue = max_.get("/learning-queue").json()
    by_ann = {e["annotation_id"]: e for e in queue["items"]}
    # Both approvals happened before the image had a pseudonym: recorded but not eligible.
    for v in (env["v1"], env["v2"]):
        entry = by_ann[v["annotation_id"]]
        assert entry["eligible"] is False and entry["status"] == "ineligible"
        assert any("pseudonym" in r for r in entry["reasons"])
    assert env["holed"]["annotation_id"] not in by_ann  # rejected: never evaluated for learning

    assert (
        max_.put(f"/images/{image_id}/subject", {"pseudonym": "S1234567D"}).status_code == 422
    )  # NRIC-like
    assert (
        max_.put(f"/images/{image_id}/subject", {"pseudonym": "STUDY-98765432"}).status_code == 422
    )  # phone-like
    assert max_.put(f"/images/{image_id}/subject", {"pseudonym": "SUBJ-0042"}).status_code == 200
    assert (
        max_.put(f"/images/{image_id}/subject", {"pseudonym": "SUBJ-0043"}).status_code == 422
    )  # needs reason
    hist = max_.put(
        f"/images/{image_id}/subject", {"pseudonym": "SUBJ-0042B", "reason": "typo in study log"}
    ).json()
    assert [h["pseudonym"] for h in hist["history"]] == ["SUBJ-0042", "SUBJ-0042B"]

    v3 = _clean_version(anna, image_id, {"parent_annotation_id": env["v2"]["annotation_id"]}, "v3")
    anna.post(f"/annotations/{v3['annotation_id']}/submit")
    assert (
        rita.post(
            f"/annotations/{v3['annotation_id']}/approve", {"statement": "Clean layered map"}
        ).status_code
        == 200
    )
    v4 = _clean_version(anna, image_id, {"parent_annotation_id": v3["annotation_id"]}, "v4")
    anna.post(f"/annotations/{v4['annotation_id']}/submit")
    assert (
        rita.post(
            f"/annotations/{v4['annotation_id']}/approve", {"statement": "Newer version checked"}
        ).status_code
        == 200
    )

    by_ann = {e["annotation_id"]: e for e in max_.get("/learning-queue").json()["items"]}
    assert by_ann[v3["annotation_id"]]["status"] == "superseded"
    e4 = by_ann[v4["annotation_id"]]
    assert e4["eligible"] is True and e4["status"] == "queued" and e4["reasons"] == []
    assert e4["provenance"]["subject_pseudonym"] == "SUBJ-0042B"
    assert e4["provenance"]["provenance_note"].startswith("no registered dataset")
    assert e4["provenance"]["commercial_use"] == "not assumed"

    manifest = audrey.get("/learning-queue/manifest").json()
    assert [r["annotation_id"] for r in manifest["entries"]] == [v4["annotation_id"]]
    assert all(r["labels_blob"].startswith("sha256:") for r in manifest["entries"])

    assert (
        rita.post(
            f"/learning-queue/{e4['id']}/withdraw", {"reason": "reviewer cannot withdraw"}
        ).status_code
        == 403
    )
    assert (
        audrey.post(
            f"/learning-queue/{e4['id']}/withdraw", {"reason": "auditor cannot withdraw"}
        ).status_code
        == 403
    )
    w = max_.post(
        f"/learning-queue/{e4['id']}/withdraw", {"reason": "consent withdrawn by study office"}
    )
    assert w.status_code == 200 and w.json()["status"] == "withdrawn"
    assert (
        max_.post(
            f"/learning-queue/{e4['id']}/withdraw", {"reason": "consent withdrawn again"}
        ).status_code
        == 409
    )
    assert audrey.get("/learning-queue/manifest").json()["entries"] == []
    assert [e["status"] for e in w.json()["events"]] == ["queued", "withdrawn"]

    engine = create_engine(DB_URL)
    for table in ("learning_queue_entries", "learning_queue_events", "image_subjects"):
        with pytest.raises(DBAPIError, match="append-only"), engine.begin() as conn:
            conn.execute(text(f"DELETE FROM {table}"))  # noqa: S608
    engine.dispose()


def test_unapproved_versions_never_reach_learning(env: dict[str, Any]) -> None:
    anna, max_ = env["c"]["anna"], env["c"]["max"]
    image2 = _upload_image(anna, seed=2, pseudonym="SUBJ-0099")
    pred = anna.post(f"/images/{image2}/predictions", {"n_samples": 2}).json()
    draft = _clean_version(
        anna, image2, {"parent_prediction_id": pred["prediction_id"]}, "draft only"
    )
    submitted = _clean_version(
        anna, image2, {"parent_prediction_id": pred["prediction_id"]}, "submitted"
    )
    anna.post(f"/annotations/{submitted['annotation_id']}/submit")
    queue_ids = {e["annotation_id"] for e in max_.get("/learning-queue").json()["items"]}
    assert draft["annotation_id"] not in queue_ids and submitted["annotation_id"] not in queue_ids
    assert anna.get(f"/images/{image2}/ground-truth").json()["annotation"] is None
    assert anna.get(f"/images/{image2}").json()["subject_pseudonym"] == "SUBJ-0099"


# --- RBAC, review regions and audit -----------------------------------------------------------
def test_role_based_access(env: dict[str, Any]) -> None:
    c, image_id, pid = env["c"], env["image_id"], env["pid"]
    edits = [{"bscan": 0, "png_base64": _png(layered())}]
    assert (
        c["vic"]
        .post(
            f"/images/{image_id}/annotations/edits", {"parent_prediction_id": pid, "edits": edits}
        )
        .status_code
        == 403
    )
    assert c["vic"].put(f"/images/{image_id}/subject", {"pseudonym": "SUBJ-7"}).status_code == 403
    assert c["anna"].get("/learning-queue").status_code == 403
    assert c["rita"].get("/learning-queue").status_code == 200
    bob_draft = _clean_version(c["bob"], image_id, {"parent_prediction_id": pid}, "bob")
    assert (
        c["anna"].post(f"/annotations/{bob_draft['annotation_id']}/submit").status_code == 403
    )  # not the author
    assert c["bob"].post(f"/annotations/{bob_draft['annotation_id']}/submit").status_code == 200
    assert (
        c["anna"]
        .post(
            f"/annotations/{bob_draft['annotation_id']}/approve",
            {"statement": "annotators cannot approve"},
        )
        .status_code
        == 403
    )
    assert c["vic"].get(f"/annotations/{bob_draft['annotation_id']}/history").status_code == 200


def test_review_regions_and_audit_trail(env: dict[str, Any]) -> None:
    c, pid = env["c"], env["pid"]
    rr = c["vic"].get(f"/predictions/{pid}/review-regions?top=5&segment=16").json()
    assert len(rr["uncertainty_ranking"]) <= 5 and "not a validated threshold" in rr["note"]
    scores = [r["score"] for r in rr["uncertainty_ranking"]]
    assert scores == sorted(scores, reverse=True)
    for f in rr["anatomical_findings"]:
        assert f["kind"] in ("layer_order", "fragmented_band") and 0 <= f["bscan"] < Z
    audit = c["audrey"].get("/audit?limit=500").json()["items"]
    actions = {a["action"] for a in audit}
    assert {
        "annotation.create",
        "annotation.submitted",
        "annotation.approved",
        "annotation.rejected",
        "learning_queue.evaluated",
        "learning_queue.withdrawn",
        "image.subject_set",
        "learning_queue.manifest_exported",
    } <= actions
    assert c["audrey"].get("/audit/verify").json()["valid"] is True
