"""Alembic environment (connection supplied by rls_api.db.migrate)."""

from __future__ import annotations

from alembic import context

from rls_api.db.models import Base

connection = context.config.attributes["connection"]
context.configure(connection=connection, target_metadata=Base.metadata, compare_type=True)
with context.begin_transaction():
    context.run_migrations()
