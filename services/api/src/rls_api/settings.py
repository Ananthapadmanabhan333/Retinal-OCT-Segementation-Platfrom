"""Runtime settings from environment variables (no secrets in code, NFR-SEC-002)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}


class SettingsError(RuntimeError):
    """Missing or unsafe configuration."""


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    api_key: str
    model_manifest: Path | None
    host: str = "127.0.0.1"
    port: int = 8765
    chunk_size: int = 8 * 2**20
    max_chunk_size: int = 16 * 2**20
    max_upload_size: int = 2 * 2**30
    max_mc_samples: int = 50
    allow_remote: bool = False
    device: str = "auto"  # auto | cpu | cuda

    @classmethod
    def from_env(cls) -> Settings:
        key = os.environ.get("RLS_API_KEY", "")
        if len(key) < 16:
            raise SettingsError(
                "RLS_API_KEY must be set (>= 16 characters). Generate one with: "
                'python -c "import secrets; print(secrets.token_urlsafe(32))"'
            )
        model = os.environ.get("RLS_API_MODEL")
        settings = cls(
            data_dir=Path(os.environ.get("RLS_API_DATA_DIR", "data/api")),
            api_key=key,
            model_manifest=Path(model) if model else None,
            host=os.environ.get("RLS_API_HOST", "127.0.0.1"),
            port=int(os.environ.get("RLS_API_PORT", "8765")),
            allow_remote=os.environ.get("RLS_API_ALLOW_REMOTE", "") == "1",
            device=os.environ.get("RLS_API_DEVICE", "auto"),
        )
        settings.check_binding()
        if settings.device not in ("auto", "cpu", "cuda"):
            raise SettingsError("RLS_API_DEVICE must be auto, cpu or cuda")
        return settings

    def check_binding(self) -> None:
        if self.host not in LOCAL_HOSTS and not self.allow_remote:
            raise SettingsError(
                f"refusing to bind {self.host}: the development backend (ADR-0017) has no real "
                "authentication; set RLS_API_ALLOW_REMOTE=1 only on an isolated network"
            )
