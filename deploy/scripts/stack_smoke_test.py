"""End-to-end check of a running Compose stack (RLS-DEPLOY-001 §10). SYNTHETIC DATA ONLY.

What it does, in order:
1. creates three test accounts (annotator, reviewer, ML engineer) in the stack's database.
   This uses a one-off runtime container on the internal network. The passwords are random,
   held only in this process's memory, and passed on stdin: never printed, never written;
2. through the TLS proxy only (https://127.0.0.1:8443):
   - security headers;
   - sign-in;
   - model registration, second-person approval and activation of an existing checkpoint;
   - upload of a synthetic layered volume (no patient data);
   - segmentation with uncertainty;
   - whole-volume B-scan loading (rate limits);
   - correction, review and the learning queue;
3. inside the stack:
   - database connections use TLS and plaintext is refused;
   - Prometheus scrapes the API;
   - Grafana is healthy;
   - an encrypted backup is written and verifies.

Usage (repository root, stack running):
    uv run python deploy/scripts/stack_smoke_test.py --checkpoint <run>/best.json
Writes reports/audit/stack_smoke.json. Exit code 0 only if every check passed.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import http.cookiejar
import io
import json
import secrets
import ssl
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np

REPO = Path(__file__).resolve().parents[2]
COMPOSE = ["docker", "compose", "-f", str(REPO / "deploy" / "compose.yaml"), "--env-file"]
COMPOSE += [str(REPO / "deploy" / ".env")]
BASE = "https://127.0.0.1:8443"
SUFFIX = secrets.token_hex(3)
USERS = {
    "annotator": f"smoke-anna-{SUFFIX}",
    "reviewer": f"smoke-rita-{SUFFIX}",
    "ml_engineer": f"smoke-max-{SUFFIX}",
}
Z, H, W = 4, 128, 96
results: list[dict[str, Any]] = []
PROJECT: list[str] = []  # compose project name (default: the file's `name: rls`)


def check(name: str, ok: bool, detail: str = "") -> bool:
    results.append({"check": name, "status": "passed" if ok else "failed", "detail": detail})
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  ({detail})" if detail else ""), flush=True)
    return ok


def skip(name: str, why: str) -> None:
    """Not exercised in this run: never counted as passed."""
    results.append({"check": name, "status": "skipped", "detail": why})
    print(f"SKIP  {name}  ({why})", flush=True)


def compose(
    *args: str, stdin: str | None = None, timeout: int = 600
) -> subprocess.CompletedProcess[str]:
    project = ["-p", PROJECT[0]] if PROJECT else []
    return subprocess.run(  # noqa: S603 - fixed tool and arguments
        [*COMPOSE, *project, *args], input=stdin, capture_output=True, text=True, timeout=timeout
    )


CREATE_USERS = """
import json, sys
from rls_api.settings import Settings
from rls_api.db.models import User
from rls_api.security.crypto import hash_password
spec = json.loads(sys.stdin.read())
db = Settings.from_env().database()
with db.session() as s:
    for name, (role, pw) in spec.items():
        s.add(User(username=name, display_name=name, roles=[role],
                   password_hash=hash_password(pw), must_change_password=False))
print("created", len(spec))
"""


class Client:
    def __init__(self, ctx: ssl.SSLContext) -> None:
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            urllib.request.HTTPSHandler(context=ctx),
            urllib.request.HTTPCookieProcessor(self.jar),
        )
        self.csrf = ""

    def call(
        self, method: str, path: str, body: Any = None, raw: bytes | None = None
    ) -> tuple[int, Any, dict[str, str]]:
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        headers = {"Accept": "application/json"}
        if body is not None:
            headers["Content-Type"] = "application/json"
        if raw is not None:
            headers["Content-Type"] = "application/octet-stream"
        if self.csrf and method != "GET":
            headers["X-CSRF-Token"] = self.csrf
        req = urllib.request.Request(BASE + path, data=data, method=method, headers=headers)  # noqa: S310
        try:
            with self.opener.open(req, timeout=900) as r:
                payload = r.read()
                status, hdrs = r.status, dict(r.headers)
        except urllib.error.HTTPError as e:
            payload, status, hdrs = e.read(), e.code, dict(e.headers)
        ctype = hdrs.get("Content-Type", "")
        out: Any = json.loads(payload) if "json" in ctype and payload else payload
        return status, out, hdrs

    def login(self, user: str, password: str) -> bool:
        status, out, _ = self.call(
            "POST", "/api/v1/auth/login", {"username": user, "password": password}
        )
        if status == 200 and out.get("stage") == "full":
            self.csrf = out["csrf_token"]
            return True
        return False


def synthetic_volume() -> bytes:
    """A layered phantom: 6 horizontal bands with noise. Software test input, not anatomy."""
    import SimpleITK as sitk  # noqa: N813

    rng = np.random.default_rng(7)
    edges = [0, 24, 48, 68, 80, 92, H]
    vol = np.zeros((Z, H, W), np.float32)
    for b, level in enumerate((10, 160, 90, 200, 230, 30)):
        vol[:, edges[b] : edges[b + 1]] = level
    vol = np.clip(vol + rng.normal(0, 12, vol.shape), 0, 255).astype(np.uint8)
    img = sitk.GetImageFromArray(vol)
    img.SetSpacing((0.0117, 0.0039, 0.12))  # type: ignore[no-untyped-call]
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "phantom.nrrd"
        sitk.WriteImage(img, str(path), True)
        return path.read_bytes()


def labels_png() -> str:
    from PIL import Image

    edges = [0, 24, 48, 68, 80, 92, H]
    a = np.zeros((H, W), np.uint8)
    for b in range(6):
        a[edges[b] : edges[b + 1]] = b + 1
    buf = io.BytesIO()
    Image.fromarray(a, mode="L").save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--checkpoint", required=True, help="path under checkpoints/ to a best.json")
    ap.add_argument("--skip-backup", action="store_true")
    ap.add_argument("--project", default="", help="compose project name (default rls)")
    args = ap.parse_args()
    if args.project:
        PROJECT.append(args.project)
    ctx = ssl.create_default_context(cafile=str(REPO / "deploy" / "secrets" / "tls_cert.pem"))

    # 1. test accounts (passwords never leave this process except on the container's stdin)
    passwords = {name: secrets.token_urlsafe(24) for name in USERS.values()}
    spec = {name: [role, passwords[name]] for role, name in USERS.items()}
    r = compose(
        "run",
        "--rm",
        "-T",
        "--no-deps",
        "--entrypoint",
        "python",
        "api",
        "-c",
        CREATE_USERS,
        stdin=json.dumps(spec),
    )
    if not check(
        "test accounts created in the stack database",
        r.returncode == 0,
        r.stdout.strip()[-80:] or r.stderr.strip()[-300:],
    ):
        return finish()

    # 2. through the TLS proxy
    anon = Client(ctx)
    status, _, hdrs = anon.call("GET", "/")
    csp = hdrs.get("Content-Security-Policy", "")
    check("web app served over verified TLS", status == 200)
    check(
        "CSP allows WebAssembly compile only",
        "'wasm-unsafe-eval'" in csp
        and "'unsafe-eval'" not in csp.replace("'wasm-unsafe-eval'", ""),
    )
    check(
        "HSTS and frame headers on the app shell",
        "max-age" in hdrs.get("Strict-Transport-Security", "")
        and hdrs.get("X-Frame-Options") == "DENY",
    )
    status, _, _ = anon.call("GET", "/metrics")
    check("metrics not exposed through the proxy", status == 404)
    status, out, _ = anon.call("GET", "/api/v1/health")
    check("API health through the proxy", status == 200, str(out)[:120])
    status, _, _ = anon.call(
        "POST",
        "/api/v1/auth/login",
        {"username": USERS["annotator"], "password": "wrong-password-123"},
    )
    check("wrong password refused", status == 401)

    c = {role: Client(ctx) for role in USERS}
    for role, name in USERS.items():
        check(f"sign-in ({role})", c[role].login(name, passwords[name]))
    passwords.clear()

    # model governance: register -> approve (second person) -> activate
    ml, rev, ann = c["ml_engineer"], c["reviewer"], c["annotator"]
    status, model, _ = ml.call(
        "POST", "/api/v1/models", {"path": args.checkpoint, "notes": "stack smoke test"}
    )
    fresh = status == 201
    if status == 409:  # registered by an earlier run on this stack: the flow cannot be re-run
        run_name = Path(args.checkpoint).parent.name
        status, models, _ = ml.call("GET", "/api/v1/models")
        model = (
            next((m for m in models if m.get("run_name") == run_name), None)
            if status == 200
            else None
        )
        check(
            "checkpoint already registered and active from an earlier run",
            model is not None and model.get("status") == "active",
            str(model.get("status") if model else None),
        )
        for name in (
            "checkpoint registered (hash-verified)",
            "activation without approval refused",
            "second-person approval",
            "approved model activated",
        ):
            skip(name, "governance flow already exercised on this stack; needs a fresh stack")
    else:
        check(
            "checkpoint registered (hash-verified)",
            fresh,
            str(model)[:160] if not fresh else model.get("version", ""),
        )
    mid = model["id"] if isinstance(model, dict) else ""
    status, out, _ = ml.call(
        "POST",
        f"/api/v1/models/{mid}/approve",
        {"statement": "Self approval must be refused.", "acknowledge_policy": True},
    )
    check("ML engineer cannot approve (no model:approve)", status == 403)
    if fresh:
        status, out, _ = ml.call(
            "POST",
            f"/api/v1/models/{mid}/activate",
            {"statement": "Activation before approval must fail."},
        )
        check(
            "activation without approval refused",
            status == 409 and "approved" in str(out),
            str(out)[:120],
        )
        status, out, _ = rev.call(
            "POST",
            f"/api/v1/models/{mid}/approve",
            {
                "statement": "Smoke test: no champion yet, no gates applied.",
                "acknowledge_policy": True,
            },
        )
        check("second-person approval", status == 200, str(out)[:160])
        status, out, _ = ml.call(
            "POST",
            f"/api/v1/models/{mid}/activate",
            {"statement": "Smoke test activation of approved model."},
        )
        check("approved model activated", status == 200, str(out)[:160])

    # upload a synthetic volume
    data = synthetic_volume()
    status, up, _ = ann.call(
        "POST",
        "/api/v1/uploads",
        {
            "size": len(data),
            "sha256": "sha256:" + hashlib.sha256(data).hexdigest(),
            "kind": "image",
            "format": "nrrd",
        },
    )
    ok = status in (200, 201)
    if ok:
        status, _, _ = ann.call("PUT", f"/api/v1/uploads/{up['upload_id']}?offset=0", raw=data)
        status, _, _ = ann.call("POST", f"/api/v1/uploads/{up['upload_id']}/complete")
        ok = status == 200
    check("chunked, hash-checked upload", ok)
    status, img, _ = ann.call(
        "POST",
        "/api/v1/images",
        {
            "upload_id": up["upload_id"],
            "case_label": f"SMOKE-{SUFFIX}",
            "subject_pseudonym": f"SYNTH-{SUFFIX}",
        },
    )
    check(
        "image created (encrypted at rest)", status == 201, str(img)[:120] if status != 201 else ""
    )
    iid = img.get("image_id", "") if isinstance(img, dict) else ""
    t0 = time.perf_counter()
    status, pred, _ = ann.call(
        "POST", f"/api/v1/images/{iid}/predictions", {"n_samples": 4, "seed": 0}
    )
    check(
        "segmentation with MC-dropout uncertainty (CPU, in-process)",
        status in (200, 201),
        f"{time.perf_counter() - t0:.1f}s" if status in (200, 201) else str(pred)[:160],
    )
    pid = pred.get("prediction_id", "") if isinstance(pred, dict) else ""

    # whole-volume loading: many B-scan requests in a burst must not be rate-limited
    codes = []
    for _ in range(15):
        for k in range(Z):
            codes.append(ann.call("GET", f"/api/v1/images/{iid}/bscans/{k}.png")[0])
            codes.append(ann.call("GET", f"/api/v1/predictions/{pid}/bscans/{k}/labels.png")[0])
    check(
        "120 B-scan requests in a burst served (no 429)",
        all(x == 200 for x in codes),
        f"statuses {sorted(set(codes))}",
    )

    # correction -> submit -> review -> learning queue
    edits = [{"bscan": k, "png_base64": labels_png()} for k in range(Z)]
    status, ver, _ = ann.call(
        "POST",
        f"/api/v1/images/{iid}/annotations/edits",
        {"parent_prediction_id": pid, "note": "smoke", "edits": edits},
    )
    check(
        "correction saved as a new immutable version",
        status == 201,
        str(ver)[:160] if status != 201 else "",
    )
    aid = ver.get("annotation_id", "") if isinstance(ver, dict) else ""
    status, _, _ = ann.call("POST", f"/api/v1/annotations/{aid}/submit")
    check("correction submitted for review", status == 200)
    status, out, _ = ann.call(
        "POST", f"/api/v1/annotations/{aid}/approve", {"statement": "Self review must fail."}
    )
    check("annotator cannot approve own correction", status == 403, str(status))
    status, out, _ = rev.call(
        "POST", f"/api/v1/annotations/{aid}/approve", {"statement": "Smoke test review."}
    )
    check("reviewer approves correction", status == 200, str(out)[:120] if status != 200 else "")
    status, q, _ = ml.call("GET", "/api/v1/learning-queue?status=queued")
    check(
        "approved correction enters the learning queue",
        status == 200 and any(e.get("annotation_id") == aid for e in q.get("items", [])),
    )

    # 3. inside the stack
    # the superuser password is read from the secret file INSIDE the container
    sql = (
        "SELECT count(*) FILTER (WHERE s.ssl), count(*) FROM pg_stat_ssl s "
        "JOIN pg_stat_activity a USING (pid) WHERE a.usename IN ('rls_app','rls_owner')"
    )
    r = compose(
        "exec",
        "-T",
        "postgres",
        "sh",
        "-c",
        'PGPASSWORD="$(cat /run/secrets/db_superuser_password)" '
        f'psql -h 127.0.0.1 -U postgres -d rls -At -c "{sql}"',
    )
    on, total = [*r.stdout.strip().split("|"), "0", "0"][:2] if r.returncode == 0 else ["0", "0"]
    check(
        "application database connections use TLS",
        r.returncode == 0 and on == total and int(total) > 0,
        f"{on}/{total} connections",
    )
    plain = (
        "import psycopg, os\n"
        "pw = open('/run/secrets/db_app_password').read().strip()\n"
        "try:\n"
        "    psycopg.connect(host='postgres', dbname='rls', user='rls_app', password=pw,\n"
        "                    sslmode='disable', connect_timeout=5)\n"
        "    print('CONNECTED')\n"
        "except Exception as e:\n"
        "    print('REFUSED', type(e).__name__)\n"
    )
    r = compose("exec", "-T", "api", "python", "-c", plain)
    check("plaintext database connection refused", "REFUSED" in r.stdout, r.stdout.strip()[:80])
    r = compose(
        "exec",
        "-T",
        "prometheus",
        "wget",
        "-qO-",
        "http://localhost:9090/api/v1/targets?state=active",
    )
    try:
        targets = json.loads(r.stdout)["data"]["activeTargets"]
        api_up = any(t["labels"].get("job") == "api" and t["health"] == "up" for t in targets)
    except (ValueError, KeyError):
        api_up = False
    check("Prometheus scrapes the API (bearer token)", api_up)
    r = compose("exec", "-T", "grafana", "wget", "-qO-", "http://localhost:3000/api/health")
    check(
        "Grafana healthy",
        '"database": "ok"' in r.stdout or '"database":"ok"' in r.stdout,
        r.stdout.strip()[:80],
    )
    if not args.skip_backup:
        r = compose("--profile", "ops", "run", "--rm", "-T", "backup", timeout=900)
        folder = next((ln.split()[-1] for ln in r.stdout.splitlines() if "/backups/" in ln), "")
        check("encrypted backup written", r.returncode == 0, folder or r.stderr.strip()[-200:])
        if folder:
            r = compose(
                "--profile",
                "ops",
                "run",
                "--rm",
                "-T",
                "backup",
                "verify-backup",
                folder.rstrip("."),
                timeout=900,
            )
            check(
                "backup verifies (signature and hashes)",
                r.returncode == 0,
                (r.stdout or r.stderr).strip()[-160:],
            )
    return finish()


def finish() -> int:
    out = REPO / "reports" / "audit" / "stack_smoke.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    n_pass = sum(r["status"] == "passed" for r in results)
    n_fail = sum(r["status"] == "failed" for r in results)
    n_skip = sum(r["status"] == "skipped" for r in results)
    passed = n_fail == 0 and n_pass > 0
    out.write_text(
        json.dumps(
            {
                "generated_utc": datetime.now(UTC).replace(microsecond=0).isoformat(),
                "synthetic_data_only": True,
                "passed": passed,
                "checks": results,
            },
            indent=1,
        ),
        encoding="utf-8",
    )
    print(
        f"{n_pass} passed, {n_fail} failed, {n_skip} skipped (not counted as passed); written {out}"
    )
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
