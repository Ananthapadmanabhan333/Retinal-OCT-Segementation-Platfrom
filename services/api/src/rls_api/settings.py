"""Runtime settings from environment variables / a git-ignored ``.env`` (no secrets in code)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import parse_qs, urlsplit

if TYPE_CHECKING:
    from rls_api.db import Database
    from rls_api.services.blobcrypto import Keyring

LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
REPO_ROOT = Path(__file__).resolve().parents[4]


class SettingsError(RuntimeError):
    """Missing or unsafe configuration."""


def load_env_file(path: Path) -> dict[str, str]:
    """Minimal ``KEY=VALUE`` parser (comments and blank lines ignored; no expansion)."""
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


@dataclass(frozen=True)
class Settings:
    database_url: str
    secret_key: str
    data_dir: Path
    repo_root: Path = REPO_ROOT
    host: str = "127.0.0.1"
    port: int = 8765
    allow_remote: bool = False
    device: str = "auto"  # auto | cpu | cuda
    chunk_size: int = 8 * 2**20
    max_chunk_size: int = 16 * 2**20
    max_upload_size: int = 2 * 2**30
    max_mc_samples: int = 50
    session_idle_minutes: int = 30
    session_absolute_hours: int = 12
    cookie_secure: bool = False  # True behind HTTPS; localhost development uses http
    max_failed_logins: int = 5
    # Sign-in throttling (login, MFA codes, password change) per 5 minutes. Per IP is higher
    # because many users of one site may share an address.
    auth_attempts_per_user_5min: int = 10
    auth_attempts_per_ip_5min: int = 100
    lockout_minutes: int = 15
    serve_web_dir: Path | None = None  # built SPA (interfaces/web_app/dist) served same-origin
    # Encryption at rest (RLS-SEC-001 §5): URL-safe base64 AES-256 keys, never in the database.
    data_key: str | None = None
    data_keys_old: tuple[str, ...] = ()
    allow_plaintext_store: bool = False  # tests / legacy only; reported by `rls_api status`
    backup_key: str | None = None
    # Encryption in transit (RLS-SEC-001 §4): TLS certificate and key for the API listener.
    tls_cert: Path | None = None
    tls_key: Path | None = None
    # Deployment (ADR-0021): remote GPU inference service, metrics scraping, logging.
    inference_url: str | None = None  # e.g. http://inference:8770 (internal network only)
    inference_token: str | None = None  # shared secret between API and inference service
    metrics_token: str | None = None  # bearer token Prometheus uses; /metrics off without it
    log_level: str = "INFO"
    # Container deployment: TLS terminates in the reverse proxy (nginx) on the same internal
    # network; the API binds 0.0.0.0 there and trusts the proxy's X-Forwarded-For.
    behind_proxy: bool = False
    database_password: str | None = None  # from RLS_DATABASE_PASSWORD_FILE (containers)
    component: str = "api"  # api | worker | inference | ops: inference needs no storage keys
    inference_bind: str = "127.0.0.1:8770"
    extra: dict[str, str] = field(default_factory=dict)

    @property
    def tls(self) -> bool:
        return self.tls_cert is not None and self.tls_key is not None

    def database(self) -> Database:
        from rls_api.db import Database

        return Database(self.database_url, self.database_password)

    def keyring(self) -> Keyring | None:
        from rls_api.services.blobcrypto import Keyring

        return Keyring(self.data_key, list(self.data_keys_old)) if self.data_key else None

    @property
    def configs_dir(self) -> Path:
        return self.repo_root / "configs"

    @property
    def checkpoints_dir(self) -> Path:
        return self.repo_root / "checkpoints"

    @property
    def processed_dir(self) -> Path:
        return self.repo_root / "data" / "processed"

    @property
    def reports_dir(self) -> Path:
        return self.repo_root / "reports" / "experiments"

    @property
    def jobs_dir(self) -> Path:
        return self.data_dir / "jobs"

    @classmethod
    def from_env(cls, env_file: Path | None = None) -> Settings:
        file_values = load_env_file(env_file or REPO_ROOT / ".env")

        def get(key: str, default: str = "") -> str:
            """Environment, then ``<KEY>_FILE`` (Docker/Kubernetes secrets), then ``.env``."""
            if key in os.environ:
                return os.environ[key]
            secret_file = os.environ.get(f"{key}_FILE") or file_values.get(f"{key}_FILE")
            if secret_file:
                return Path(secret_file).read_text(encoding="utf-8").strip()
            return file_values.get(key, default)

        url = get("RLS_DATABASE_URL")
        if not url.startswith("postgresql"):
            raise SettingsError(
                "RLS_DATABASE_URL must be set to a PostgreSQL URL "
                "(postgresql+psycopg://rls_app@localhost:5432/rls, password in pgpass), "
                "e.g. in the git-ignored .env"
            )
        secret = get("RLS_SESSION_SECRET")
        if len(secret) < 32 and get("RLS_COMPONENT", "api") != "inference":
            raise SettingsError("RLS_SESSION_SECRET must be set (>= 32 characters)")
        # Installed (container) packages are not inside the repository: RLS_REPO_ROOT says where
        # configs, checkpoints, reports and engine data live.
        repo_root = Path(get("RLS_REPO_ROOT", str(REPO_ROOT)))
        web = get("RLS_WEB_DIR")
        cert, key = get("RLS_TLS_CERT"), get("RLS_TLS_KEY")
        old_keys = tuple(k for k in get("RLS_DATA_KEYS_OLD").split(",") if k.strip())
        settings = cls(
            database_url=url,
            secret_key=secret,
            repo_root=repo_root,
            data_dir=Path(get("RLS_API_DATA_DIR", str(repo_root / "data" / "api"))),
            host=get("RLS_API_HOST", "127.0.0.1"),
            port=int(get("RLS_API_PORT", "8765")),
            allow_remote=get("RLS_API_ALLOW_REMOTE") == "1",
            device=get("RLS_API_DEVICE", "auto"),
            cookie_secure=get("RLS_COOKIE_SECURE") == "1" or bool(cert and key),
            serve_web_dir=Path(web) if web else None,
            data_key=get("RLS_DATA_KEY") or None,
            data_keys_old=old_keys,
            allow_plaintext_store=get("RLS_ALLOW_PLAINTEXT_STORE") == "1",
            backup_key=get("RLS_BACKUP_KEY") or None,
            tls_cert=Path(cert) if cert else None,
            tls_key=Path(key) if key else None,
            inference_url=get("RLS_INFERENCE_URL") or None,
            inference_token=get("RLS_INFERENCE_TOKEN") or None,
            metrics_token=get("RLS_METRICS_TOKEN") or None,
            log_level=get("RLS_LOG_LEVEL", "INFO").upper(),
            behind_proxy=get("RLS_BEHIND_PROXY") == "1",
            database_password=get("RLS_DATABASE_PASSWORD") or None,
            component=get("RLS_COMPONENT", "api"),
            inference_bind=get("RLS_INFERENCE_BIND", "127.0.0.1:8770"),
        )
        settings.check()
        return settings

    def check(self) -> None:
        if self.behind_proxy and not self.cookie_secure:
            raise SettingsError(
                "RLS_BEHIND_PROXY=1 means TLS ends at the proxy: set RLS_COOKIE_SECURE=1"
            )
        if self.host not in LOCAL_HOSTS and not self.allow_remote and not self.behind_proxy:
            raise SettingsError(
                f"refusing to bind {self.host}: development deployment is localhost-only; "
                "set RLS_API_ALLOW_REMOTE=1 only behind TLS on an isolated network"
            )
        if self.device not in ("auto", "cpu", "cuda"):
            raise SettingsError("RLS_API_DEVICE must be auto, cpu or cuda")
        if self.allow_remote and not self.tls and not self.behind_proxy:
            raise SettingsError(
                "RLS_API_ALLOW_REMOTE=1 requires TLS: set RLS_TLS_CERT and RLS_TLS_KEY "
                "(or terminate TLS in a reverse proxy on the same host and keep the API local)"
            )
        if bool(self.tls_cert) != bool(self.tls_key):
            raise SettingsError("set both RLS_TLS_CERT and RLS_TLS_KEY, or neither")
        for path in (self.tls_cert, self.tls_key):
            if path is not None and not path.is_file():
                raise SettingsError(f"TLS file not found: {path}")
        if (
            self.data_key is None
            and not self.allow_plaintext_store
            and self.component != "inference"
        ):
            raise SettingsError(
                "RLS_DATA_KEY must be set: stored images and labels are encrypted at rest "
                "(generate one with `python -m rls_api keygen`). RLS_ALLOW_PLAINTEXT_STORE=1 "
                "disables this for tests only."
            )
        try:
            self.keyring()
        except Exception as exc:
            raise SettingsError(f"invalid data key: {exc}") from exc
        if self.inference_url and (not self.inference_token or len(self.inference_token) < 32):
            raise SettingsError("RLS_INFERENCE_URL needs RLS_INFERENCE_TOKEN (>= 32 characters)")
        if self.metrics_token is not None and len(self.metrics_token) < 32:
            raise SettingsError("RLS_METRICS_TOKEN must be >= 32 characters")
        if self.backup_key is not None and self.backup_key == self.data_key:
            raise SettingsError("RLS_BACKUP_KEY must differ from RLS_DATA_KEY")
        check_database_transport(self.database_url)


def check_database_transport(url: str) -> None:
    """A database on another host must be reached over verified TLS (RLS-SEC-001 §4)."""
    parts = urlsplit(url)
    host = parts.hostname or "localhost"
    if host in LOCAL_HOSTS:
        return
    mode = (parse_qs(parts.query).get("sslmode") or [""])[0]
    if mode not in ("verify-full", "verify-ca"):
        raise SettingsError(
            f"database host {host} is not local: add sslmode=verify-full (with the server's CA) "
            "to RLS_DATABASE_URL"
        )
