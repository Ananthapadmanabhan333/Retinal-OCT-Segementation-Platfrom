"""Unit tests for pure diagnostic logic (no GPU required)."""

from __future__ import annotations

import getpass
import json
import platform
from pathlib import Path

import pytest

from retinaseg.diagnostics import CheckResult, all_passed
from retinaseg.diagnostics.audit import render_markdown
from retinaseg.diagnostics.structure import REQUIRED_DIRS, REQUIRED_FILES, check_structure
from retinaseg.diagnostics.system import (
    arch_compatibility,
    cuda_runtime_supported_by_driver,
    os_info,
    parse_driver_cuda_version,
    total_ram_bytes,
    version_tuple,
)

SM_LIST = ["sm_75", "sm_80", "sm_86", "sm_90", "sm_100", "sm_120"]


@pytest.mark.parametrize(
    ("cc", "arch_list", "ok", "mode_fragment"),
    [
        ("8.6", SM_LIST, True, "native sm_86"),
        ("8.9", SM_LIST, True, "binary-compatible via sm_86"),
        ("8.7", ["sm_80"], True, "binary-compatible via sm_80"),
        ("8.9", ["sm_90", "compute_80"], True, "PTX JIT via compute_80"),
        ("6.1", SM_LIST, False, "no kernels"),
        ("8.0", ["sm_86"], False, "no kernels"),  # newer minor SASS cannot run on older GPU
    ],
)
def test_arch_compatibility(cc: str, arch_list: list[str], ok: bool, mode_fragment: str) -> None:
    passed, mode = arch_compatibility(cc, arch_list)
    assert passed is ok
    assert mode_fragment in mode


@pytest.mark.parametrize(
    ("runtime", "driver", "ok"),
    [
        ("13.0", "13.1", True),
        ("13.1", "13.1", True),
        ("13.2", "13.1", False),
        ("12.6", "13.1", True),
    ],
)
def test_cuda_runtime_vs_driver(runtime: str, driver: str, ok: bool) -> None:
    assert cuda_runtime_supported_by_driver(runtime, driver) is ok


def test_version_tuple() -> None:
    assert version_tuple("13.0") == (13, 0)
    assert version_tuple("2.14.1+cu130") == (2, 14, 1)


def test_parse_driver_cuda_version() -> None:
    sample = "| NVIDIA-SMI 592.82   Driver Version: 592.82   CUDA Version: 13.1 |"
    assert parse_driver_cuda_version(sample) == "13.1"
    assert parse_driver_cuda_version("no version here") is None


def test_system_info_is_plausible_and_pii_free() -> None:
    ram = total_ram_bytes()
    assert ram is None or ram > 2**30
    text = json.dumps(os_info()).lower()
    user, host = getpass.getuser().lower(), platform.node().lower()
    if len(user) >= 3:
        assert user not in text
    if len(host) >= 3:
        assert host not in text


def test_all_passed() -> None:
    assert all_passed([CheckResult("a", True, ""), CheckResult("b", True, "", warning=True)])
    assert not all_passed([CheckResult("a", True, ""), CheckResult("b", False, "")])


def test_check_structure_detects_missing_and_complete(tmp_path: Path) -> None:
    result = check_structure(tmp_path)
    assert not result.passed
    assert set(result.data["missing_dirs"]) == set(REQUIRED_DIRS)

    for d in REQUIRED_DIRS:
        (tmp_path / d).mkdir(parents=True, exist_ok=True)
        if d.startswith("src/"):
            (tmp_path / d / "__init__.py").touch()
    for f in REQUIRED_FILES:
        (tmp_path / f).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / f).touch()
    assert check_structure(tmp_path).passed


def test_render_markdown_reports_failures() -> None:
    check = {"name": "x", "passed": False, "detail": "broken | pipe", "data": {}, "warning": False}
    audit = {
        "notice": "RUO",
        "generated_utc": "2026-01-01T00:00:00+00:00",
        "engine_version": "0",
        "source": {"git_commit": None, "git_dirty": None, "uv_lock_sha256": "sha256:0"},
        "system": {
            "os": {"system": "Linux", "release": "6", "version": "1", "machine": "x86_64"},
            "cpu": {"processor": "cpu", "logical_cores": 4},
            "ram_gib": 8.0,
            "python": "3.11.9",
            "nvidia": {"available": False},
        },
        "throughput": {},
        "checks": {
            "gpu": [check],
            "imports": [],
            "reproducibility": [],
            "structure": [],
            "licences": [
                {"name": "licence_scan", "passed": True, "detail": "", "warning": False, "data": {}}
            ],
        },
        "summary": {"passed": 1, "failed": 1, "warnings": 0, "all_passed": False},
    }
    md = render_markdown(audit)
    assert "CHECKS FAILED" in md
    assert "**FAIL**" in md
    assert "broken \\| pipe" in md  # table-safe escaping
    assert "not detected" in md
