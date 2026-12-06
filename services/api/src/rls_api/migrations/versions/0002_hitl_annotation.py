"""Human-in-the-loop annotation (ADR-0019): annotation lineage, quality, pseudonyms, learning queue.

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-21

Additive only: new nullable columns and new append-only tables. Existing records are not
modified (the append-only triggers stay in force).
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

APPEND_ONLY = ("image_subjects", "learning_queue_entries", "learning_queue_events")


def upgrade() -> None:
    op.add_column(
        "annotations",
        sa.Column("root_prediction_id", sa.String(32), sa.ForeignKey("predictions.id")),
    )
    op.add_column("annotations", sa.Column("model_version", sa.String(80)))
    op.add_column("annotations", sa.Column("revision", sa.Integer()))
    op.add_column("annotations", sa.Column("quality", postgresql.JSONB()))
    op.add_column("annotations", sa.Column("boundaries_blob", sa.String(71)))
    op.add_column("annotation_events", sa.Column("details", postgresql.JSONB()))
    op.create_table(
        "image_subjects",
        sa.Column("seq", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("image_id", sa.String(32), sa.ForeignKey("images.id"), nullable=False),
        sa.Column("pseudonym", sa.String(40), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("actor_id", sa.String(32), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_image_subjects_image_id", "image_subjects", ["image_id"])
    op.create_table(
        "learning_queue_entries",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column(
            "annotation_id",
            sa.String(32),
            sa.ForeignKey("annotations.id"),
            nullable=False,
            unique=True,
        ),
        sa.Column("image_id", sa.String(32), sa.ForeignKey("images.id"), nullable=False),
        sa.Column("eligible", sa.Boolean(), nullable=False),
        sa.Column("reasons", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.Column("provenance", postgresql.JSONB(), nullable=False),
        sa.Column("criteria_version", sa.String(32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_learning_queue_entries_image_id", "learning_queue_entries", ["image_id"])
    op.create_table(
        "learning_queue_events",
        sa.Column("seq", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column(
            "entry_id", sa.String(32), sa.ForeignKey("learning_queue_entries.id"), nullable=False
        ),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("actor_id", sa.String(32)),
        sa.Column("actor_name", sa.String(64), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_learning_queue_events_entry_id", "learning_queue_events", ["entry_id"])
    for table in APPEND_ONLY:
        op.execute(
            f"CREATE TRIGGER {table}_append_only BEFORE UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION rls_append_only()"
        )
        op.execute(
            f"CREATE TRIGGER {table}_no_truncate BEFORE TRUNCATE ON {table} "
            "FOR EACH STATEMENT EXECUTE FUNCTION rls_append_only()"
        )


def downgrade() -> None:
    raise RuntimeError("append-only records: revision 0002 cannot be downgraded")
