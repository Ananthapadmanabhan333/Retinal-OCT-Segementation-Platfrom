"""Content-addressed, create-only blob store (ADR-0008; local-filesystem dev backend)."""

from __future__ import annotations

import hashlib
import shutil
from pathlib import Path


class BlobStore:
    def __init__(self, root: Path) -> None:
        self.root = root
        root.mkdir(parents=True, exist_ok=True)

    def path(self, sha256: str) -> Path:
        digest = sha256.removeprefix("sha256:")
        if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
            raise ValueError(f"malformed hash {sha256!r}")
        return self.root / digest[:2] / digest[2:4] / digest

    def exists(self, sha256: str) -> bool:
        return self.path(sha256).is_file()

    def put_file(self, src: Path, expected_sha256: str | None = None) -> str:
        """Move ``src`` into the store; returns ``sha256:<hex>``. Existing content is kept."""
        h = hashlib.sha256()
        with src.open("rb") as handle:
            while chunk := handle.read(1 << 20):
                h.update(chunk)
        digest = "sha256:" + h.hexdigest()
        if expected_sha256 is not None and digest != expected_sha256:
            raise ValueError(f"content hash {digest} != declared {expected_sha256}")
        target = self.path(digest)
        if target.exists():
            src.unlink()
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_suffix(".tmp")
            shutil.move(str(src), tmp)
            tmp.replace(target)  # atomic within the store
        return digest

    def put_bytes(self, data: bytes) -> str:
        digest = "sha256:" + hashlib.sha256(data).hexdigest()
        target = self.path(digest)
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_suffix(".tmp")
            tmp.write_bytes(data)
            tmp.replace(target)
        return digest
