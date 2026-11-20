"""Tests for retinaseg.provenance.environment (NFR-REP-002, NFR-PRV-002)."""

from __future__ import annotations

import getpass
import json
import platform
from pathlib import Path

from retinaseg.provenance import capture_environment, package_versions


def test_capture_environment_is_json_serialisable_and_structured() -> None:
    env = capture_environment()
    json.dumps(env)  # must not raise
    assert env["schema_version"] == 1
    assert env["python"]["version"] == platform.python_version()
    assert set(env) == {"schema_version", "python", "os", "packages", "accelerator"}
    assert "torch_installed" in env["accelerator"]
    assert isinstance(env["accelerator"]["cuda_available"], bool)


def test_package_versions_reports_missing_as_none() -> None:
    versions = package_versions(["pydantic", "definitely-not-an-installed-package-xyz"])
    assert versions["pydantic"] is not None
    assert versions["definitely-not-an-installed-package-xyz"] is None


def test_captured_environment_contains_no_personal_identifiers() -> None:
    text = json.dumps(capture_environment()).lower()
    forbidden = {
        "user name": getpass.getuser().lower(),
        "host name": platform.node().lower(),
        "home directory": str(Path.home()).lower(),
    }
    for label, value in forbidden.items():
        if len(value) >= 3:  # avoid false positives on trivially short values
            assert value not in text, f"environment record leaks the {label}"
