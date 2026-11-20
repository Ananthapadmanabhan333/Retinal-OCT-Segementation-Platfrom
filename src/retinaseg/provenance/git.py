"""Source-revision capture for lineage records (FR-MOD-001, ADR-0010)."""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

_GIT_TIMEOUT_S = 10


@dataclass(frozen=True)
class GitInfo:
    """Commit SHA and whether the working tree had uncommitted changes."""

    commit: str
    dirty: bool


def _run_git(git: str, repo_dir: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - executable resolved via shutil.which, args are fixed
        [git, "-C", str(repo_dir), *args],
        capture_output=True,
        text=True,
        timeout=_GIT_TIMEOUT_S,
        check=False,
    )


def git_info(repo_dir: Path) -> GitInfo | None:
    """Return git revision info for ``repo_dir``.

    Returns ``None`` if git is unavailable, the directory is not a repository, or the
    repository has no commits yet. A run recorded without git info must be treated as
    not reproducible from source.

    ``dirty`` includes untracked (non-ignored) files, because an untracked config or
    module can change behaviour just as much as a modified tracked file.
    """
    git = shutil.which("git")
    if git is None:
        return None
    head = _run_git(git, repo_dir, "rev-parse", "--verify", "HEAD")
    if head.returncode != 0:
        return None
    status = _run_git(git, repo_dir, "status", "--porcelain")
    if status.returncode != 0:
        return None
    return GitInfo(commit=head.stdout.strip(), dirty=bool(status.stdout.strip()))
