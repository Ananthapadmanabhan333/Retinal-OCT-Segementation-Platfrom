"""Authenticated encryption of stored files (encryption at rest, RLS-SEC-001 §5).

Format ``RLSE`` version 1, chunked AES-256-GCM (a STREAM-style construction):

    magic "RLSE" | version (1 byte) | key id (8 bytes) | nonce prefix (8 bytes)
    then for each chunk: length (4 bytes, big-endian) | ciphertext+tag

* nonce = prefix (8 bytes) || chunk index (4 bytes); a fresh random prefix per file.
* associated data = context || chunk index || final-chunk flag, where the context is the
  blob's plaintext SHA-256 (or a backup file name). A chunk therefore cannot be moved to
  another file, reordered, or the file truncated or extended, without failing
  authentication.
* key id = first 8 bytes of SHA-256(key), so rotated keys can still decrypt older files.

Keys are 32 random bytes, configured as URL-safe base64 in the git-ignored ``.env``
(``RLS_DATA_KEY``, optionally ``RLS_DATA_KEYS_OLD`` comma-separated for rotation). They are
never derived from the session secret and never written to the database or logs.
"""

from __future__ import annotations

import base64
import hashlib
import os
import secrets
import struct
from collections.abc import Iterator
from pathlib import Path
from typing import BinaryIO

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MAGIC = b"RLSE"
VERSION = 1
CHUNK = 4 << 20  # 4 MiB plaintext per chunk
HEADER = len(MAGIC) + 1 + 8 + 8


class CryptoError(Exception):
    """Wrong key, corrupted or tampered file."""


def new_key() -> str:
    return base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()


def parse_key(value: str) -> bytes:
    try:
        raw = base64.urlsafe_b64decode(value.strip().encode())
    except (ValueError, TypeError) as exc:
        raise CryptoError("key is not URL-safe base64") from exc
    if len(raw) != 32:
        raise CryptoError("key must decode to 32 bytes (AES-256)")
    return raw


def key_id(key: bytes) -> bytes:
    return hashlib.sha256(b"rls-key-id|" + key).digest()[:8]


class Keyring:
    """The current key (encrypts) plus older keys (decrypt only)."""

    def __init__(self, current: str, older: list[str] | None = None) -> None:
        self.current = parse_key(current)
        self.keys = {key_id(self.current): self.current}
        for k in older or []:
            raw = parse_key(k)
            self.keys.setdefault(key_id(raw), raw)

    @property
    def current_id(self) -> bytes:
        return key_id(self.current)


def _aad(context: bytes, index: int, final: bool) -> bytes:
    return context + struct.pack(">I?", index, final)


def is_encrypted(path: Path) -> bool:
    with path.open("rb") as f:
        return f.read(len(MAGIC)) == MAGIC


def encrypt_stream(src: BinaryIO, dst: BinaryIO, keyring: Keyring, context: bytes) -> None:
    prefix = os.urandom(8)
    aes = AESGCM(keyring.current)
    dst.write(MAGIC + bytes([VERSION]) + keyring.current_id + prefix)
    index = 0
    chunk = src.read(CHUNK)
    while True:
        nxt = src.read(CHUNK)
        final = not nxt
        ct = aes.encrypt(prefix + struct.pack(">I", index), chunk, _aad(context, index, final))
        dst.write(struct.pack(">I", len(ct)) + ct)
        if final:
            return
        chunk, index = nxt, index + 1


def decrypt_chunks(src: BinaryIO, keyring: Keyring, context: bytes) -> Iterator[bytes]:
    head = src.read(HEADER)
    if len(head) != HEADER or head[:4] != MAGIC:
        raise CryptoError("not an RLSE-encrypted file")
    if head[4] != VERSION:
        raise CryptoError(f"unsupported RLSE version {head[4]}")
    kid, prefix = head[5:13], head[13:21]
    key = keyring.keys.get(kid)
    if key is None:
        raise CryptoError("file was encrypted with a key that is not configured")
    aes = AESGCM(key)
    index = 0
    while True:
        raw_len = src.read(4)
        if len(raw_len) != 4:
            raise CryptoError("truncated file (missing final chunk)")
        (n,) = struct.unpack(">I", raw_len)
        if n > CHUNK + 16:
            raise CryptoError("corrupted chunk length")
        ct = src.read(n)
        if len(ct) != n:
            raise CryptoError("truncated chunk")
        final = _at_end(src)
        try:
            pt = aes.decrypt(prefix + struct.pack(">I", index), ct, _aad(context, index, final))
        except InvalidTag as exc:
            raise CryptoError("authentication failed: wrong key, or file modified") from exc
        yield pt
        if final:
            return
        index += 1


def _at_end(src: BinaryIO) -> bool:
    pos = src.tell()
    more = src.read(1)
    src.seek(pos)
    return more == b""


def encrypt_file(src: Path, dst: Path, keyring: Keyring, context: bytes) -> None:
    with src.open("rb") as fi, dst.open("xb") as fo:
        encrypt_stream(fi, fo, keyring, context)


def decrypt_file(src: Path, dst: Path, keyring: Keyring, context: bytes) -> None:
    with src.open("rb") as fi, dst.open("xb") as fo:
        for chunk in decrypt_chunks(fi, keyring, context):
            fo.write(chunk)
