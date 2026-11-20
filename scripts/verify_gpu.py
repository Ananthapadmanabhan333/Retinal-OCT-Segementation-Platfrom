"""Verify GPU acceleration: CUDA build, driver compatibility, and correct GPU computation.

Exit code 0 only if every check passes.

Usage: uv run python scripts/verify_gpu.py [--json]
"""

from __future__ import annotations

import argparse
import json

from retinaseg import RUO_NOTICE
from retinaseg.diagnostics import all_passed
from retinaseg.diagnostics.gpu import run_gpu_checks


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="print machine-readable JSON")
    args = parser.parse_args()

    results = run_gpu_checks()
    ok = all_passed(results)
    if args.json:
        print(json.dumps({"passed": ok, "checks": [r.to_dict() for r in results]}, indent=2))
    else:
        print(RUO_NOTICE)
        for r in results:
            print(f"[{'PASS' if r.passed else 'FAIL'}] {r.name}: {r.detail}")
        print("GPU verification PASSED" if ok else "GPU verification FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
