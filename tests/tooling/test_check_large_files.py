"""Tests for the pre-commit large-file / data-file guard."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check_large_files.py"


def _load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_large_files", _SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


guard = _load_script()


@pytest.mark.parametrize(
    "name", ["scan.dcm", "volume.nii", "volume.NII.GZ", "weights.pt", "model.ckpt", "x.npz"]
)
def test_blocked_suffixes_are_rejected(tmp_path: Path, name: str) -> None:
    path = tmp_path / name
    path.write_bytes(b"x")
    assert guard.find_violations([path]) != []


def test_small_source_file_passes(tmp_path: Path) -> None:
    path = tmp_path / "module.py"
    path.write_text("print('ok')\n", encoding="utf-8")
    assert guard.find_violations([path]) == []


def test_oversized_file_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "big.txt"
    path.write_bytes(b"0" * (3 * 1024))
    violations = guard.find_violations([path], max_kb=2)
    assert len(violations) == 1
    assert "exceeds limit" in violations[0]


def test_lockfile_is_size_exempt(tmp_path: Path) -> None:
    path = tmp_path / "uv.lock"
    path.write_bytes(b"0" * (3 * 1024))
    assert guard.find_violations([path], max_kb=2) == []


def test_main_exit_codes(tmp_path: Path) -> None:
    ok = tmp_path / "ok.md"
    ok.write_text("# ok\n", encoding="utf-8")
    bad = tmp_path / "bad.dcm"
    bad.write_bytes(b"x")
    assert guard.main([str(ok)]) == 0
    assert guard.main([str(ok), str(bad)]) == 1
