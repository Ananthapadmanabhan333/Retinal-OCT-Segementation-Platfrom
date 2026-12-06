"""Error tracking (ADR-0021): grouped unhandled errors.

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-21

Additive. ``error_events`` is operational data (counts are updated), not a record of
evidence, so it is not append-only; it holds no request data or personal data.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "error_events",
        sa.Column("fingerprint", sa.String(16), primary_key=True),
        sa.Column("component", sa.String(24), nullable=False),
        sa.Column("error_type", sa.String(120), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("frames", postgresql.JSONB(), nullable=False),
        sa.Column("route", sa.String(200), nullable=False),
        sa.Column("count", sa.BigInteger(), nullable=False),
        sa.Column("first_seen", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_request_id", sa.String(64), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_error_events_last_seen", "error_events", ["last_seen"])


def downgrade() -> None:
    op.drop_index("ix_error_events_last_seen", "error_events")
    op.drop_table("error_events")
