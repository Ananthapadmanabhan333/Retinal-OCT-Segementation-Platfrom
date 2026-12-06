"""Process-wide application context (settings, database, blob store, caches)."""

from __future__ import annotations

import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from fastapi import HTTPException
from sqlalchemy import select

from rls_api.db import Database
from rls_api.db.models import SystemSetting
from rls_api.security.crypto import SecretBox
from rls_api.security.ratelimit import RateLimiter
from rls_api.services.imaging import VolumeCache
from rls_api.services.inference import ModelRegistryCache
from rls_api.services.inference_backend import LocalInference, RemoteInference
from rls_api.services.store import BlobStore
from rls_api.services.volumes import VolumeError, read_volume
from rls_api.settings import Settings

DEFAULT_SYSTEM_SETTINGS: dict[str, Any] = {
    "inference.default_mc_samples": 10,
    "inference.max_mc_samples": 30,
    "security.require_mfa_for_admins": True,
    "uploads.max_size_mib": 1024,
}


@dataclass
class AppContext:
    settings: Settings
    db: Database
    store: BlobStore = field(init=False)
    box: SecretBox = field(init=False)
    models: LocalInference | RemoteInference = field(init=False)
    volumes: VolumeCache = field(default_factory=VolumeCache)
    user_limiter: RateLimiter = field(init=False)
    ip_limiter: RateLimiter = field(init=False)

    def __post_init__(self) -> None:
        self.store = BlobStore(self.settings.data_dir / "blobs", self.settings.keyring())
        self.box = SecretBox(self.settings.secret_key)
        if self.settings.inference_url and self.settings.inference_token:
            self.models = RemoteInference(
                self.settings.inference_url, self.settings.inference_token
            )
        else:
            self.models = LocalInference(ModelRegistryCache(self.settings.device))
        self.user_limiter = RateLimiter(self.settings.auth_attempts_per_user_5min, 300)
        self.ip_limiter = RateLimiter(self.settings.auth_attempts_per_ip_5min, 300)
        for sub in ("uploads", "work", "jobs"):
            (self.settings.data_dir / sub).mkdir(parents=True, exist_ok=True)

    @property
    def uploads_dir(self) -> Path:
        return self.settings.data_dir / "uploads"

    @property
    def work_dir(self) -> Path:
        return self.settings.data_dir / "work"

    def read_blob_volume(
        self, blob: str, fmt: str
    ) -> tuple[np.ndarray[Any, Any], dict[str, Any], str]:
        """Read a stored volume; the declared format supplies the file extension SimpleITK needs."""
        with tempfile.TemporaryDirectory(dir=self.work_dir) as tmp:
            path = Path(tmp) / f"volume.{fmt}"
            self.store.export_to(blob, path)
            try:
                return read_volume(path)
            except VolumeError as exc:
                raise HTTPException(422, str(exc)) from exc

    def array(self, blob: str, fmt: str) -> np.ndarray[Any, Any]:
        return self.volumes.get(blob, lambda: self.read_blob_volume(blob, fmt)[0])

    def system_setting(self, key: str) -> Any:
        with self.db.session() as s:
            row = s.get(SystemSetting, key)
            return row.value["v"] if row else DEFAULT_SYSTEM_SETTINGS[key]

    def all_system_settings(self) -> dict[str, Any]:
        values = dict(DEFAULT_SYSTEM_SETTINGS)
        with self.db.session() as s:
            for row in s.execute(select(SystemSetting)).scalars():
                if row.key in values:
                    values[row.key] = row.value["v"]
        return values
