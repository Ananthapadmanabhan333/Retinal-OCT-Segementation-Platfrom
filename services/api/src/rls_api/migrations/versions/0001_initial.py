"""Initial platform schema (ADR-0018) with append-only triggers.

Revision ID: 0001
Revises:
Create Date: 2026-11-21

The schema is frozen as plain SQL (``0001_initial_schema.sql``, dumped from a database created
by the original revision), so later changes to the ORM models can never alter this revision.
Every change after it is its own reviewed revision. ``tests/integration/test_platform_api.py``
checks that the fully migrated schema matches the models.
"""

from __future__ import annotations

from pathlib import Path

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

SCHEMA = Path(__file__).with_name("0001_initial_schema.sql")


def upgrade() -> None:
    # Raw driver execution without parameters, so '%' and '::' in the SQL are taken literally.
    # It runs on the migration's own connection and therefore inside its transaction.
    driver = op.get_bind().connection.driver_connection
    driver.execute(SCHEMA.read_text(encoding="utf-8"))  # type: ignore[union-attr]


def downgrade() -> None:
    raise RuntimeError("the initial revision cannot be downgraded (append-only records)")
