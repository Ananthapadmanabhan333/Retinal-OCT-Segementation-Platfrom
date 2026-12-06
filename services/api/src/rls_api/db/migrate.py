"""Run Alembic migrations programmatically (``rls-api migrate``)."""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import Engine

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"


def alembic_config(engine: Engine) -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS))
    cfg.attributes["engine"] = engine
    return cfg


def upgrade(engine: Engine, revision: str = "head") -> None:
    cfg = alembic_config(engine)
    with engine.begin() as connection:
        cfg.attributes["connection"] = connection
        command.upgrade(cfg, revision)


def current(engine: Engine) -> str | None:
    from alembic.runtime.migration import MigrationContext

    with engine.connect() as connection:
        return MigrationContext.configure(connection).get_current_revision()


def grant_app_role(engine: Engine, role: str) -> list[str]:
    """Least privilege for the application role (closes RLS-SEC-001 gap G-02 in deployments
    where migrations run as a separate owner role).

    The app role gets DML on ordinary tables, but only SELECT/INSERT on append-only tables,
    no ownership (so it cannot disable triggers or alter tables), and read-only access to the
    migration table. Run as the schema owner after every migration.
    """
    import re

    from sqlalchemy import text

    from rls_api.db.models import (
        APPEND_ONLY_TABLES,
        APPEND_ONLY_TABLES_0002,
        APPEND_ONLY_TABLES_0003,
    )

    if not re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", role):
        raise ValueError(f"invalid role name {role!r}")
    append_only = (*APPEND_ONLY_TABLES, *APPEND_ONLY_TABLES_0002, *APPEND_ONLY_TABLES_0003)
    statements = [
        f"GRANT USAGE ON SCHEMA public TO {role}",
        f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {role}",
        f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {role}",
        *(f"REVOKE UPDATE, DELETE, TRUNCATE ON {t} FROM {role}" for t in append_only),
        f"REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON alembic_version FROM {role}",
        f"REVOKE CREATE ON SCHEMA public FROM {role}",
    ]
    with engine.begin() as conn:
        owner = conn.execute(
            text("SELECT tableowner FROM pg_tables WHERE tablename = 'audit_log'")
        ).scalar()
        if owner == role:
            raise ValueError(
                f"{role} owns the schema; run migrations as a separate owner role first"
            )
        for stmt in statements:
            conn.execute(text(stmt))
    return statements
