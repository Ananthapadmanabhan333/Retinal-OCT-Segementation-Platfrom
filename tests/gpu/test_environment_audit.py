"""End-to-end test of the environment audit (the same code path as the audit script)."""

from __future__ import annotations

import getpass
import json
import platform
from pathlib import Path

import pytest

from retinaseg.diagnostics.audit import collect_audit, render_markdown

pytestmark = pytest.mark.gpu

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_full_audit_passes_and_report_is_pii_free() -> None:
    audit = collect_audit(REPO_ROOT, include_throughput=False)
    failed = [
        f"{c['name']}: {c['detail']}"
        for checks in audit["checks"].values()
        for c in checks
        if not c["passed"]
    ]
    assert audit["summary"]["all_passed"], failed

    md = render_markdown(audit)
    blob = (json.dumps(audit) + md).lower()
    for label, value in {
        "user name": getpass.getuser().lower(),
        "host name": platform.node().lower(),
        "home dir": str(Path.home()).lower(),
        "repo path": str(REPO_ROOT).lower(),
    }.items():
        if len(value) >= 3:
            assert value not in blob, f"audit leaks {label}"
    assert "ALL CHECKS PASSED" in md
