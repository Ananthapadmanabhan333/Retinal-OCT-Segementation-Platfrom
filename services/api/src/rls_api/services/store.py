"""Content-addressed, create-only blob store, encrypted at rest (ADR-0008, RLS-SEC-001 §5).

The address of a blob is the SHA-256 of its **plaintext**, so lineage, audit records and
hashes shown to users do not depend on encryption. On disk every blob is an RLSE file
(chunked AES-256-GCM, see :mod:`rls_api.services.blobcrypto`) bound to that address.
Reads always decrypt and re-check the plaintext hash, so a modified, swapped or truncated
file is detected.

Without a keyring the store runs in **plaintext mode** (tests and legacy data only); the
platform's settings refuse that outside explicit opt-in, and ``rls_api status`` reports it.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING

from rls_api.services.blobcrypto import (
    CryptoError,
    Keyring,
    decrypt_chunks,
    encrypt_stream,
    is_encrypted,
)

if TYPE_CHECKING:
    from fastapi.responses import StreamingResponse


class BlobIntegrityError(Exception):
    """Stored content does not match its address."""


class BlobStore:
    def __init__(self, root: Path, keyring: Keyring | None = None) -> None:
        self.root = root
        self.keyring = keyring
        root.mkdir(parents=True, exist_ok=True)

    @property
    def encrypted(self) -> bool:
        return self.keyring is not None

    def path(self, sha256: str) -> Path:
        """On-disk location (ciphertext when encrypted). Not for reading content directly."""
        digest = sha256.removeprefix("sha256:")
        if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
            raise ValueError(f"malformed hash {sha256!r}")
        return self.root / digest[:2] / digest[2:4] / digest

    def exists(self, sha256: str) -> bool:
        return self.path(sha256).is_file()

    # --- writing ---------------------------------------------------------------------------------

    def _write(self, src: Path, digest: str) -> None:
        target = self.path(digest)
        if target.exists():
            return
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(prefix=target.name[:8], suffix=".tmp", dir=target.parent)
        os.close(fd)
        tmp = Path(name)
        tmp.unlink()  # recreated below with exclusive creation
        try:
            if self.keyring is None:
                shutil.copyfile(src, tmp)
            else:
                with src.open("rb") as fi, tmp.open("xb") as fo:
                    encrypt_stream(fi, fo, self.keyring, digest.encode())
            tmp.replace(target)  # atomic within the store
        finally:
            tmp.unlink(missing_ok=True)

    def put_file(self, src: Path, expected_sha256: str | None = None) -> str:
        """Store ``src`` (then delete it); returns ``sha256:<hex>``. Existing content is kept."""
        h = hashlib.sha256()
        with src.open("rb") as handle:
            while chunk := handle.read(1 << 20):
                h.update(chunk)
        digest = "sha256:" + h.hexdigest()
        if expected_sha256 is not None and digest != expected_sha256:
            src.unlink(missing_ok=True)  # never leave unverified plaintext behind
            raise ValueError(f"content hash {digest} != declared {expected_sha256}")
        self._write(src, digest)
        src.unlink()
        return digest

    def put_bytes(self, data: bytes) -> str:
        digest = "sha256:" + hashlib.sha256(data).hexdigest()
        if not self.exists(digest):
            with tempfile.TemporaryDirectory(dir=self.root) as tmp:
                src = Path(tmp) / "blob"
                src.write_bytes(data)
                self._write(src, digest)
        return digest

    # --- reading ---------------------------------------------------------------------------------

    def iter_chunks(self, sha256: str) -> Iterator[bytes]:
        """Plaintext in chunks; raises :class:`BlobIntegrityError` at the end on a mismatch."""
        path = self.path(sha256)
        digest = "sha256:" + sha256.removeprefix("sha256:")
        h = hashlib.sha256()
        with path.open("rb") as f:
            if f.read(4) == b"RLSE":
                if self.keyring is None:
                    raise BlobIntegrityError("blob is encrypted but no data key is configured")
                f.seek(0)
                try:
                    for chunk in decrypt_chunks(f, self.keyring, digest.encode()):
                        h.update(chunk)
                        yield chunk
                except CryptoError as exc:
                    raise BlobIntegrityError(f"{digest}: {exc}") from exc
            else:  # legacy plaintext blob (before encryption was enabled)
                f.seek(0)
                while chunk := f.read(1 << 20):
                    h.update(chunk)
                    yield chunk
        if "sha256:" + h.hexdigest() != digest:
            raise BlobIntegrityError(f"{digest}: content hash mismatch")

    def read_bytes(self, sha256: str) -> bytes:
        return b"".join(self.iter_chunks(sha256))

    def export_to(self, sha256: str, dest: Path) -> Path:
        """Decrypt to ``dest`` (a new file) after verifying the content hash."""
        with dest.open("xb") as fo:
            for chunk in self.iter_chunks(sha256):
                fo.write(chunk)
        return dest

    # --- maintenance -----------------------------------------------------------------------------

    def blobs(self) -> Iterator[str]:
        for p in sorted(self.root.glob("??/??/*")):
            if p.is_file() and len(p.name) == 64:
                yield "sha256:" + p.name

    def needs_encryption(self, sha256: str) -> bool:
        """Plaintext, or encrypted under a key that is not the current one."""
        path = self.path(sha256)
        if not is_encrypted(path):
            return True
        if self.keyring is None:
            return False
        with path.open("rb") as f:
            head = f.read(13)
        return head[5:13] != self.keyring.current_id

    def encrypt_existing(self) -> dict[str, int]:
        """Encrypt legacy plaintext blobs and re-encrypt blobs under old keys (rotation).

        Each blob is decrypted and hash-verified first, then replaced atomically.
        """
        if self.keyring is None:
            raise BlobIntegrityError("no data key configured")
        counts = {"checked": 0, "encrypted": 0, "already_current": 0}
        for digest in list(self.blobs()):
            counts["checked"] += 1
            if not self.needs_encryption(digest):
                counts["already_current"] += 1
                continue
            with tempfile.TemporaryDirectory(dir=self.root) as tmp:
                plain = self.export_to(digest, Path(tmp) / "plain")
                target = self.path(digest)
                enc = Path(tmp) / "enc"
                with plain.open("rb") as fi, enc.open("xb") as fo:
                    encrypt_stream(fi, fo, self.keyring, digest.encode())
                enc.replace(target)
            for _ in self.iter_chunks(digest):  # read back: decrypts and re-checks the hash
                pass
            counts["encrypted"] += 1
        return counts


def blob_response(store: BlobStore, sha256: str, filename: str) -> StreamingResponse:
    """Download of a stored blob, decrypted on the fly (no plaintext copy on disk)."""
    from fastapi.responses import StreamingResponse

    safe = "".join(ch for ch in filename if ch.isalnum() or ch in "._-") or "download"
    return StreamingResponse(
        store.iter_chunks(sha256),
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f'attachment; filename="{safe}"',
            "X-RLS-Content-SHA256": sha256,
        },
    )
