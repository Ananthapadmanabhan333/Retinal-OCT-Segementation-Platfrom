"""Run the RetinaLayerSeg functional tests in 3D Slicer against a live platform server.

Runs in the *backend* environment (``uv run --frozen python ...``). It:

1. resets the PostgreSQL TEST database (``RLS_TEST_DATABASE_URL``): schema, an active
   UNTRAINED test model (random weights, clearly labelled), and an annotator and a reviewer
   account with API tokens;
2. starts the platform API on 127.0.0.1 (random port, CPU, temporary data directory);
3. launches Slicer with the module on ``--additional-module-paths`` and runs
   ``RetinaLayerSegTest`` (synthetic phantom data only);
4. prints the per-test result and exits non-zero on any failure.

Slicer's own Python runs the module; the backend environment variables are removed from
the Slicer process so the two interpreters never mix.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
MODULE_DIR = REPO / "interfaces" / "slicer_extension" / "RetinaLayerSeg"
DEFAULT_SLICER = (
    Path(os.environ.get("LOCALAPPDATA", "")) / "slicer.org" / "Slicer 5.12.4" / "Slicer.exe"
)
SCRUB = ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV", "UV_PROJECT_ENVIRONMENT", "CONDA_PREFIX")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--slicer", type=Path, default=Path(os.environ.get("SLICER_EXE", DEFAULT_SLICER))
    )
    parser.add_argument(
        "--model", type=Path, help="best.json of a real checkpoint (default: untrained test model)"
    )
    parser.add_argument("--device", default="cpu", choices=["cpu", "cuda", "auto"])
    parser.add_argument("--timeout", type=float, default=900)
    parser.add_argument("--no-server", action="store_true", help="run only the offline tests")
    args = parser.parse_args()
    if not args.slicer.is_file():
        print(f"Slicer not found at {args.slicer} (use --slicer or SLICER_EXE)", file=sys.stderr)
        return 2

    sys.path.insert(0, str(REPO / "services" / "api" / "src"))
    import uvicorn

    from rls_api.app import create_app
    from rls_api.devtools import bootstrap_test_platform
    from rls_api.settings import Settings, load_env_file

    work = Path(tempfile.mkdtemp(prefix="rls_slicer_test_"))
    env = {k: v for k, v in os.environ.items() if k not in SCRUB}
    env["RLS_SLICER_TEST_RESULT"] = str(work / "result.json")
    server = thread = None
    if not args.no_server:
        db_url = os.environ.get("RLS_TEST_DATABASE_URL") or load_env_file(REPO / ".env").get(
            "RLS_TEST_DATABASE_URL", ""
        )
        if not db_url.startswith("postgresql"):
            print("RLS_TEST_DATABASE_URL is not set (environment or .env)", file=sys.stderr)
            return 2
        # Resets the TEST database: schema, active UNTRAINED test model, users with API tokens.
        boot = bootstrap_test_platform(db_url, work / "api", REPO, work)
        tokens = boot["tokens"]
        assert isinstance(tokens, dict)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        from rls_api.services.blobcrypto import new_key

        settings = Settings(
            data_key=new_key(),  # encryption at rest on, fresh key per run
            database_url=db_url,
            secret_key=secrets.token_urlsafe(48),
            data_dir=work / "api",
            repo_root=work,
            port=port,
            device=args.device,
            chunk_size=64 * 1024,  # small chunks exercise multi-chunk upload
        )
        server = uvicorn.Server(
            uvicorn.Config(create_app(settings), host="127.0.0.1", port=port, log_level="warning")
        )
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        while not server.started:
            time.sleep(0.05)
        env["RLS_TEST_API_URL"] = f"http://127.0.0.1:{port}"
        env["RLS_TEST_TOKEN_AUTHOR"] = tokens["author.test"]
        env["RLS_TEST_TOKEN_REVIEWER"] = tokens["reviewer.test"]
        print(f"test server on 127.0.0.1:{port} (PostgreSQL test database, untrained test model)")

    cmd = [
        str(args.slicer),
        "--no-splash",
        "--disable-settings",
        "--additional-module-paths",
        str(MODULE_DIR),
        "--python-script",
        str(MODULE_DIR / "Testing" / "Python" / "slicer_test_entry.py"),
    ]
    print("running:", " ".join(cmd))
    try:
        proc = subprocess.run(  # noqa: S603 - fixed argv, no shell
            cmd, env=env, timeout=args.timeout, capture_output=True, text=True
        )
    finally:
        if server is not None:
            server.should_exit = True
            thread.join(10)
    log = work / "slicer_output.log"
    log.write_text(proc.stdout + "\n--- stderr ---\n" + proc.stderr, encoding="utf-8")
    result_file = work / "result.json"
    if not result_file.is_file():
        print(f"Slicer exited {proc.returncode} without a result file; log: {log}", file=sys.stderr)
        print(proc.stdout[-4000:], proc.stderr[-4000:], sep="\n")
        return 1
    result = json.loads(result_file.read_text(encoding="utf-8"))
    print(
        f"Slicer {result.get('slicer_version')} / Python {result.get('python')} / "
        f"numpy {result.get('numpy')}"
    )
    for r in result.get("results", []):
        tag = {True: "PASS", False: "FAIL", None: "SKIP"}[r["ok"]]
        print(f"[{tag}] {r['name']} {r['detail']}")
    if "crash" in result:
        print(result["crash"])
    print(f"exit status {result['status']} (Slicer process {proc.returncode}); log: {log}")
    return int(result["status"])


if __name__ == "__main__":
    raise SystemExit(main())
