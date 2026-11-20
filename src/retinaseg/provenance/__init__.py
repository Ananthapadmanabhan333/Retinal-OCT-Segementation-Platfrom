"""Provenance primitives: hashing, canonical JSON, environment and source capture."""

from __future__ import annotations

from retinaseg.provenance.environment import (
    DEFAULT_PACKAGES,
    accelerator_info,
    capture_environment,
    package_versions,
)
from retinaseg.provenance.git import GitInfo, git_info
from retinaseg.provenance.hashing import (
    HASH_PREFIX,
    IntegrityError,
    canonical_json,
    is_valid_hash,
    sha256_bytes,
    sha256_file,
    sha256_json,
    verify_file,
)

__all__ = [
    "DEFAULT_PACKAGES",
    "HASH_PREFIX",
    "GitInfo",
    "IntegrityError",
    "accelerator_info",
    "canonical_json",
    "capture_environment",
    "git_info",
    "is_valid_hash",
    "package_versions",
    "sha256_bytes",
    "sha256_file",
    "sha256_json",
    "verify_file",
]
