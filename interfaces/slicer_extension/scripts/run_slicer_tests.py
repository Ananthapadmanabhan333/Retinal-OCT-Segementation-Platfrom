"""Run the RetinaLayerSeg functional tests in 3D Slicer against a live development server.

Runs in the *backend* environment (``uv run --frozen python ...``). It:

1. creates an UNTRAINED tiny test checkpoint (random weights, clearly labelled), unless
   ``--model`` points at a real ``best.json``;
2. starts the ADR-0017 development API on 127.0.0.1 (random port, CPU, temp data dir,
   random API key);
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
    from rls_api.devtools import make_untrained_checkpoint
    from rls_api.settings import Settings

    work = Path(tempfile.mkdtemp(prefix="rls_slicer_test_"))
    env = {k: v for k, v in os.environ.items() if k not in SCRUB}
    env["RLS_SLICER_TEST_RESULT"] = str(work / "result.json")
    server = thread = None
    if not args.no_server:
        manifest = args.model or make_untrained_checkpoint(work / "model", REPO)
        key = secrets.token_urlsafe(24)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        settings = Settings(
            data_dir=work / "api",
            api_key=key,
            model_manifest=manifest,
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
        env["RLS_TEST_API_KEY"] = key
        print(f"dev server on 127.0.0.1:{port}  model={manifest}")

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
