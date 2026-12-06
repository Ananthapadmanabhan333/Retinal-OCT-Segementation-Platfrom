"""Champion-challenger model lifecycle (ADR-0020): model events, gate reports, lineage.

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-21

Additive: two nullable model columns and two append-only tables. Existing models get one
backfilled event describing their current state; an already-active model is recorded as
"activated before ADR-0020 gates" (it was never gated). No existing row is changed.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

APPEND_ONLY = ("model_events", "gate_reports")


def upgrade() -> None:
    op.add_column("models", sa.Column("parent_model_id", sa.String(32), sa.ForeignKey("models.id")))
    op.add_column("models", sa.Column("lineage", postgresql.JSONB()))
    op.create_table(
        "model_events",
        sa.Column("seq", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("model_id", sa.String(32), sa.ForeignKey("models.id"), nullable=False),
        sa.Column("event", sa.String(32), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("actor_id", sa.String(32)),
        sa.Column("actor_name", sa.String(64), nullable=False),
        sa.Column("statement", sa.Text(), nullable=False),
        sa.Column("details", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_model_events_model_id", "model_events", ["model_id"])
    op.create_table(
        "gate_reports",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("model_id", sa.String(32), sa.ForeignKey("models.id"), nullable=False),
        sa.Column("champion_id", sa.String(32), sa.ForeignKey("models.id"), nullable=False),
        sa.Column("job_id", sa.String(32)),
        sa.Column("passed", sa.Boolean(), nullable=False),
        sa.Column("policy_version", sa.String(40), nullable=False),
        sa.Column("policy_status", sa.String(16), nullable=False),
        sa.Column("policy_hash", sa.String(71), nullable=False),
        sa.Column("gate_set_uses", sa.Integer(), nullable=False),
        sa.Column("report_path", sa.Text(), nullable=False),
        sa.Column("report", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_gate_reports_model_id", "gate_reports", ["model_id"])
    for table in APPEND_ONLY:
        op.execute(
            f"CREATE TRIGGER {table}_append_only BEFORE UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION rls_append_only()"
        )
        op.execute(
            f"CREATE TRIGGER {table}_no_truncate BEFORE TRUNCATE ON {table} "
            "FOR EACH STATEMENT EXECUTE FUNCTION rls_append_only()"
        )
    op.execute(
        """
        INSERT INTO model_events
            (model_id, event, status, actor_id, actor_name, statement, details, created_at)
        SELECT id,
               CASE WHEN status = 'active' THEN 'activated' ELSE status END,
               status, NULL, 'migration 0003',
               CASE WHEN status = 'active'
                    THEN 'activated before ADR-0020 gates; never gated or approved under ADR-0020'
                    ELSE 'state at the introduction of the ADR-0020 lifecycle' END,
               jsonb_build_object('backfilled', true, 'pre_adr_0020', true),
               now()
        FROM models
        """
    )


def downgrade() -> None:
    raise RuntimeError("append-only records: revision 0003 cannot be downgraded")
