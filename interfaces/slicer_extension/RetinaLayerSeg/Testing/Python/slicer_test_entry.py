"""Entry point executed *inside* 3D Slicer by scripts/run_slicer_tests.py.

Runs RetinaLayerSegTest, writes a JSON result file (RLS_SLICER_TEST_RESULT) and exits
Slicer with status 0 (all passed or skipped) or 1 (any failure / crash).
"""

import json
import os
import sys
import traceback
from pathlib import Path

import slicer

result_path = os.environ.get("RLS_SLICER_TEST_RESULT", "rls_slicer_test_result.json")
payload = {"slicer_version": slicer.app.applicationVersion, "python": sys.version.split()[0]}
status = 1
try:
    import numpy

    payload["numpy"] = numpy.__version__
    import RetinaLayerSeg

    payload["module_file"] = RetinaLayerSeg.__file__
    test = RetinaLayerSeg.RetinaLayerSegTest()
    results = test.run_collect()
    payload["results"] = [{"name": n, "ok": ok, "detail": d} for n, ok, d in results]
    status = 0 if all(ok is not False for _, ok, _ in results) else 1
except Exception:
    payload["crash"] = traceback.format_exc()
    traceback.print_exc()
payload["status"] = status
with Path(result_path).open("w", encoding="utf-8") as handle:
    json.dump(payload, handle, indent=1)
slicer.util.exit(status)
