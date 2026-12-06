"""Encryption at rest, blob integrity, and configuration safety checks (RLS-SEC-001)."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from rls_api.services.blobcrypto import (
    CHUNK,
    CryptoError,
    Keyring,
    decrypt_file,
    encrypt_file,
    is_encrypted,
    new_key,
)
from rls_api.services.store import BlobIntegrityError, BlobStore
from rls_api.settings import Settings, SettingsError, check_database_transport

DB = "postgresql+psycopg://rls_app@localhost:5432/rls_test"


def big(n: int, seed: int = 0) -> bytes:
    return hashlib.shake_256(seed.to_bytes(4, "big")).digest(n)


def test_round_trip_multi_chunk_and_empty(tmp_path: Path) -> None:
    kr = Keyring(new_key())
    for i, data in enumerate((b"", b"x", big(CHUNK * 2 + 123))):
        src, enc, out = tmp_path / f"s{i}", tmp_path / f"e{i}", tmp_path / f"o{i}"
        src.write_bytes(data)
        encrypt_file(src, enc, kr, b"ctx")
        assert is_encrypted(enc)
        if data:
            assert data[:64] not in enc.read_bytes()  # no plaintext on disk
        decrypt_file(enc, out, kr, b"ctx")
        assert out.read_bytes() == data


@pytest.mark.parametrize("attack", ["flip", "truncate", "drop_last_chunk", "context", "key"])
def test_tampering_wrong_context_or_key_is_detected(tmp_path: Path, attack: str) -> None:
    kr = Keyring(new_key())
    src, enc = tmp_path / "s", tmp_path / "e"
    src.write_bytes(big(CHUNK + 1000))
    encrypt_file(src, enc, kr, b"ctx")
    raw = bytearray(enc.read_bytes())
    context, keyring = b"ctx", kr
    if attack == "flip":
        raw[100] ^= 1
    elif attack == "truncate":
        raw = raw[:-10]
    elif attack == "drop_last_chunk":
        first_len = int.from_bytes(raw[21:25], "big")
        raw = raw[: 21 + 4 + first_len]
    elif attack == "context":
        context = b"other-blob"
    else:
        keyring = Keyring(new_key())
    enc.write_bytes(bytes(raw))
    with pytest.raises(CryptoError):
        decrypt_file(enc, tmp_path / "out", keyring, context)


def test_rotated_keys_still_decrypt_and_reencrypt(tmp_path: Path) -> None:
    old, new = new_key(), new_key()
    store_old = BlobStore(tmp_path / "blobs", Keyring(old))
    digest = store_old.put_bytes(b"volume bytes")
    rotated = BlobStore(tmp_path / "blobs", Keyring(new, [old]))
    assert rotated.read_bytes(digest) == b"volume bytes"
    assert rotated.needs_encryption(digest)
    assert rotated.encrypt_existing()["encrypted"] == 1
    assert not rotated.needs_encryption(digest)
    with pytest.raises(BlobIntegrityError):  # the old key alone no longer opens it
        BlobStore(tmp_path / "blobs", Keyring(old)).read_bytes(digest)


def test_store_encrypts_verifies_and_migrates_plaintext(tmp_path: Path) -> None:
    plain = BlobStore(tmp_path / "blobs")  # legacy plaintext mode
    digest = plain.put_bytes(b"legacy content")
    assert plain.path(digest).read_bytes() == b"legacy content"
    store = BlobStore(tmp_path / "blobs", Keyring(new_key()))
    assert store.read_bytes(digest) == b"legacy content"  # legacy readable
    assert store.encrypt_existing() == {"checked": 1, "encrypted": 1, "already_current": 0}
    assert b"legacy content" not in store.path(digest).read_bytes()
    assert store.read_bytes(digest) == b"legacy content"
    d2 = store.put_bytes(b"new content")
    assert is_encrypted(store.path(d2))
    # swapping two stored files is detected (each file is bound to its own address)
    a, b = store.path(digest), store.path(d2)
    tmp = a.read_bytes()
    a.write_bytes(b.read_bytes())
    b.write_bytes(tmp)
    with pytest.raises(BlobIntegrityError):
        store.read_bytes(digest)


def test_encrypted_blob_without_key_is_refused(tmp_path: Path) -> None:
    digest = BlobStore(tmp_path / "b", Keyring(new_key())).put_bytes(b"x")
    with pytest.raises(BlobIntegrityError, match="no data key"):
        BlobStore(tmp_path / "b").read_bytes(digest)


def _settings(tmp_path: Path, **kw: object) -> Settings:
    base: dict[str, object] = {
        "database_url": DB,
        "secret_key": "s" * 48,
        "data_dir": tmp_path,
        "data_key": new_key(),
    }
    base.update(kw)
    return Settings(**base)  # type: ignore[arg-type]


def test_settings_refuse_unsafe_configurations(tmp_path: Path) -> None:
    _settings(tmp_path).check()
    with pytest.raises(SettingsError, match="RLS_DATA_KEY"):
        _settings(tmp_path, data_key=None).check()
    _settings(tmp_path, data_key=None, allow_plaintext_store=True).check()
    with pytest.raises(SettingsError, match="invalid data key"):
        _settings(tmp_path, data_key="not-a-key").check()
    with pytest.raises(SettingsError, match="requires TLS"):
        _settings(tmp_path, host="0.0.0.0", allow_remote=True).check()  # noqa: S104
    with pytest.raises(SettingsError, match="both"):
        _settings(tmp_path, tls_cert=tmp_path / "c.pem").check()
    key = new_key()
    with pytest.raises(SettingsError, match="differ"):
        _settings(tmp_path, data_key=key, backup_key=key).check()


def test_remote_database_needs_verified_tls() -> None:
    check_database_transport(DB)
    with pytest.raises(SettingsError, match="verify-full"):
        check_database_transport("postgresql+psycopg://rls_app@db.internal:5432/rls")
    with pytest.raises(SettingsError):
        check_database_transport("postgresql+psycopg://u@db.internal/rls?sslmode=require")
    check_database_transport("postgresql+psycopg://u@db.internal/rls?sslmode=verify-full")


def test_keys_are_random_and_never_derived_from_each_other() -> None:
    keys = {new_key() for _ in range(20)}
    assert len(keys) == 20
    assert all(len(k) == 44 for k in keys)


def test_no_row_locks_on_append_only_tables() -> None:
    """Row locks need UPDATE privilege, which the app role lacks on append-only tables
    (grant_app_role). Found by the container smoke test: review approval failed with
    'permission denied for table annotations'. Use rls_api.db.locks.lock_record instead."""
    import re
    from pathlib import Path

    from rls_api.db import models

    append_only = {
        *models.APPEND_ONLY_TABLES,
        *models.APPEND_ONLY_TABLES_0002,
        *models.APPEND_ONLY_TABLES_0003,
    }
    root = Path(models.__file__).resolve().parents[1]
    offenders = []
    for path in root.rglob("*.py"):
        src = path.read_text(encoding="utf-8")
        for m in re.finditer(r"with_for_update", src):
            window = src[max(0, m.start() - 300) : m.start()]
            names = re.findall(r"(?:select\(|\.get\()(\w+)", window)
            if not names:
                continue
            cls = getattr(models, names[-1], None)
            table = getattr(cls, "__tablename__", None)
            if table in append_only:
                offenders.append(f"{path.name}: {names[-1]} ({table})")
    assert offenders == [], offenders
