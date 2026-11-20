"""Tests for retinaseg.provenance.hashing (FR-ING-004, NFR-REP-001)."""

from __future__ import annotations

import hashlib
import math
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from retinaseg.provenance import (
    IntegrityError,
    canonical_json,
    is_valid_hash,
    sha256_bytes,
    sha256_file,
    sha256_json,
    verify_file,
)

# Known-answer test vector: SHA-256 of the empty byte string.
EMPTY_SHA256 = "sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"


def test_sha256_bytes_known_answer() -> None:
    assert sha256_bytes(b"") == EMPTY_SHA256
    assert sha256_bytes(b"abc") == "sha256:" + hashlib.sha256(b"abc").hexdigest()


def test_sha256_file_matches_bytes_and_streams_in_chunks(tmp_path: Path) -> None:
    payload = bytes(range(256)) * 5000  # > several chunks at chunk_size=1000
    path = tmp_path / "blob.bin"
    path.write_bytes(payload)
    assert sha256_file(path, chunk_size=1000) == sha256_bytes(payload)


def test_is_valid_hash() -> None:
    assert is_valid_hash(EMPTY_SHA256)
    assert not is_valid_hash(EMPTY_SHA256.upper())
    assert not is_valid_hash("md5:abc")
    assert not is_valid_hash(EMPTY_SHA256[:-1])


def test_canonical_json_ignores_key_order() -> None:
    a = {"b": 1, "a": {"y": [1, 2], "x": "é"}}
    b = {"a": {"x": "é", "y": [1, 2]}, "b": 1}
    assert canonical_json(a) == canonical_json(b)
    assert canonical_json(a) == '{"a":{"x":"é","y":[1,2]},"b":1}'.encode()


def test_canonical_json_rejects_nan() -> None:
    with pytest.raises(ValueError, match="JSON"):
        canonical_json({"x": math.nan})


json_values = st.recursive(
    st.none()
    | st.booleans()
    | st.integers()
    | st.floats(allow_nan=False, allow_infinity=False)
    | st.text(),
    lambda children: st.lists(children) | st.dictionaries(st.text(), children),
    max_leaves=20,
)


@given(json_values)
def test_sha256_json_is_deterministic(value: object) -> None:
    assert sha256_json(value) == sha256_json(value)


def test_verify_file(tmp_path: Path) -> None:
    path = tmp_path / "x.bin"
    path.write_bytes(b"content")
    verify_file(path, sha256_bytes(b"content"))
    with pytest.raises(IntegrityError, match="mismatch"):
        verify_file(path, sha256_bytes(b"tampered"))
    with pytest.raises(IntegrityError, match="Malformed"):
        verify_file(path, "not-a-hash")
