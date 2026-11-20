"""Generate the environment audit report (reports/environment_audit.{md,json}).

Exit code 0 only if every acceptance check passes.

Usage: uv run python scripts/environment_audit.py [--out-dir reports] [--no-throughput]
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from retinaseg.diagnostics.audit import collect_audit, render_markdown

REPO_ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", type=Path, default=REPO_ROOT / "reports")
    parser.add_argument("--no-throughput", action="store_true")
    args = parser.parse_args()

    audit = collect_audit(REPO_ROOT, include_throughput=not args.no_throughput)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "environment_audit.json").write_text(
        json.dumps(audit, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
    )
    (args.out_dir / "environment_audit.md").write_text(
        render_markdown(audit) + "\n", encoding="utf-8", newline="\n"
    )
    s = audit["summary"]
    print(f"passed={s['passed']} failed={s['failed']} warnings={s['warnings']}")
    print(f"wrote {args.out_dir.name}/environment_audit.md and .json")
    return 0 if s["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
