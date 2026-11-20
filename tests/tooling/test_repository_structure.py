"""Repository-level checks: structure, git-ignore behaviour, lock and requirements sync."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from retinaseg.diagnostics.audit import (
    check_lock_up_to_date,
    check_python_version,
    check_requirements_in_sync,
)
from retinaseg.diagnostics.structure import check_structure

REPO_ROOT = Path(__file__).resolve().parents[2]
needs_git = pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
needs_uv = pytest.mark.skipif(shutil.which("uv") is None, reason="uv not installed")


def test_repository_structure_is_complete() -> None:
    result = check_structure(REPO_ROOT)
    assert result.passed, result.detail


def test_python_version_matches_pin() -> None:
    result = check_python_version(REPO_ROOT)
    assert result.passed, result.detail


@needs_uv
def test_uv_lock_is_up_to_date() -> None:
    result = check_lock_up_to_date(REPO_ROOT)
    assert result.passed, result.detail


@needs_uv
def test_requirements_files_match_lock() -> None:
    result = check_requirements_in_sync(REPO_ROOT)
    assert result.passed, f"{result.detail} — run scripts/export_requirements.py"


def _index_lines(name: str) -> list[str]:
    text = (REPO_ROOT / name).read_text(encoding="utf-8")
    return [line for line in text.splitlines() if "index-url" in line]


def test_torch_requirements_use_only_the_cuda_index() -> None:
    text = (REPO_ROOT / "requirements-torch.txt").read_text(encoding="utf-8")
    assert _index_lines("requirements-torch.txt") == [
        "--index-url https://download.pytorch.org/whl/cu130"
    ]
    assert "torch==2.14.1+cu130" in text
    assert "torchvision==0.29.1+cu130" in text
    assert "--hash=sha256:" in text


@pytest.mark.parametrize("name", ["requirements.txt", "requirements-dev.txt"])
def test_other_requirements_use_only_pypi(name: str) -> None:
    # A single PyPI index (no --extra-index-url) prevents cross-index package substitution.
    assert _index_lines(name) == ["--index-url https://pypi.org/simple"]
    assert "--hash=sha256:" in (REPO_ROOT / name).read_text(encoding="utf-8")


def test_runtime_requirements_pin_the_cuda_torch_build() -> None:
    text = (REPO_ROOT / "requirements.txt").read_text(encoding="utf-8")
    assert "torch==2.14.1+cu130" in text
    assert "monai==1.6.1" in text


def _is_ignored(relpath: str) -> bool:
    proc = subprocess.run(  # noqa: S603 - fixed args
        ["git", "-C", str(REPO_ROOT), "check-ignore", "--no-index", "-q", relpath],  # noqa: S607
        check=False,
    )
    return proc.returncode == 0


@needs_git
@pytest.mark.parametrize(
    "path",
    [
        "data/raw/dataset/scan.dcm",
        "data/processed/vol.nii.gz",
        "data/splits/manifest.json",
        "checkpoints/model.pt",
        ".env",
        "mlruns/0/meta.yaml",
    ],
)
def test_data_and_secrets_are_ignored(path: str) -> None:
    assert _is_ignored(path), f"{path} must be git-ignored"


@needs_git
@pytest.mark.parametrize(
    "path",
    [
        "data/README.md",
        "data/raw/.gitkeep",
        "data/processed/.gitkeep",
        "data/splits/.gitkeep",
        "checkpoints/.gitkeep",
        ".env.example",
        "reports/environment_audit.md",
        "src/retinaseg/models/__init__.py",
    ],
)
def test_skeleton_files_are_tracked(path: str) -> None:
    assert not _is_ignored(path), f"{path} must NOT be git-ignored"
