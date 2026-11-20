"""Tests for retinaseg.provenance.git (FR-MOD-001)."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from retinaseg.provenance import git_info

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")


@pytest.fixture(autouse=True)
def _isolate_from_enclosing_repos(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # The temp directory may itself sit inside an unrelated git repository (e.g. a
    # home directory under version control). Stop git's upward repository discovery
    # at tmp_path so each test sees only the repo it creates.
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))


def _git(repo: Path, *args: str) -> None:
    subprocess.run(  # noqa: S603 - fixed args in a temp test repo
        [  # noqa: S607 - "git" resolved from PATH in tests
            "git",
            "-C",
            str(repo),
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.invalid",
            "-c",
            "commit.gpgsign=false",
            *args,
        ],
        check=True,
        capture_output=True,
    )


def test_not_a_repository_returns_none(tmp_path: Path) -> None:
    assert git_info(tmp_path) is None


def test_repository_without_commits_returns_none(tmp_path: Path) -> None:
    _git(tmp_path, "init", "-q")
    assert git_info(tmp_path) is None


def test_clean_and_dirty_states(tmp_path: Path) -> None:
    _git(tmp_path, "init", "-q")
    tracked = tmp_path / "file.txt"
    tracked.write_text("v1\n", encoding="utf-8")
    _git(tmp_path, "add", "file.txt")
    _git(tmp_path, "commit", "-q", "-m", "initial")

    clean = git_info(tmp_path)
    assert clean is not None
    assert len(clean.commit) == 40
    assert clean.dirty is False

    tracked.write_text("v2\n", encoding="utf-8")
    modified = git_info(tmp_path)
    assert modified is not None
    assert modified.dirty is True
    assert modified.commit == clean.commit

    subdir = tmp_path / "engine"
    subdir.mkdir()
    from_subdir = git_info(subdir)
    assert from_subdir is not None
    assert from_subdir.commit == clean.commit  # subdirectories resolve to the enclosing repo

    _git(tmp_path, "checkout", "-q", "--", "file.txt")
    (tmp_path / "untracked.yaml").write_text("x: 1\n", encoding="utf-8")
    untracked = git_info(tmp_path)
    assert untracked is not None
    assert untracked.dirty is True
