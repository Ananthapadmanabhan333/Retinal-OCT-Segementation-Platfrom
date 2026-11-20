"""Content hashing and canonical JSON (ADR-0008, ADR-0009, FR-ING-004).

All hashes are SHA-256 and rendered as ``"sha256:<64 lowercase hex chars>"`` so the
algorithm is explicit wherever a hash is stored.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
from pathlib import Path

HASH_PREFIX = "sha256:"
_HASH_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
_CHUNK_SIZE = 1 << 20  # 1 MiB


class IntegrityError(Exception):
    """Content does not match its expected hash."""


def is_valid_hash(value: str) -> bool:
    """Return True if ``value`` is a well-formed ``sha256:<hex>`` string."""
    return bool(_HASH_RE.match(value))


def sha256_bytes(data: bytes) -> str:
    """Hash raw bytes."""
    return HASH_PREFIX + hashlib.sha256(data).hexdigest()


def sha256_file(path: Path, chunk_size: int = _CHUNK_SIZE) -> str:
    """Hash a file by streaming it in chunks (safe for large volumes)."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(chunk_size):
            digest.update(chunk)
    return HASH_PREFIX + digest.hexdigest()


def canonical_json(obj: object) -> bytes:
    """Serialise ``obj`` to canonical JSON bytes.

    Keys are sorted, separators are compact, output is UTF-8, and NaN/Infinity are
    rejected (they have no canonical JSON form). The same logical object therefore
    always yields the same bytes, independent of dict insertion order or platform.
    """
    text = json.dumps(
        obj,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )
    return text.encode("utf-8")


def sha256_json(obj: object) -> str:
    """Hash the canonical JSON form of ``obj``."""
    return sha256_bytes(canonical_json(obj))


def verify_file(path: Path, expected: str) -> None:
    """Raise :class:`IntegrityError` unless the file's hash equals ``expected``."""
    if not is_valid_hash(expected):
        raise IntegrityError(f"Malformed expected hash: {expected!r}")
    actual = sha256_file(path)
    if not hmac.compare_digest(actual, expected):
        raise IntegrityError(f"Hash mismatch for {path.name}: expected {expected}, got {actual}")
