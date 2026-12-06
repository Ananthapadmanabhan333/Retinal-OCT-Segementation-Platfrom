"""Record-level locks for append-only tables.

A row lock (``SELECT ... FOR UPDATE`` or ``FOR SHARE``) needs the UPDATE privilege. The
application role deliberately lacks it on append-only tables (``grant_app_role``, ADR-0021),
so state transitions recorded in an event table are serialised with a transaction-scoped
advisory lock instead. The lock is released at commit or rollback.
"""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.orm import Session

# first key of pg_advisory_xact_lock(int4, int4); the audit chain uses the one-key (bigint)
# form, which PostgreSQL keeps in a separate key space
NAMESPACES = {"annotation": 0x524C01, "learning_queue_entry": 0x524C02}


def lock_record(s: Session, kind: str, record_id: str) -> None:
    """Block until no other transaction holds the lock for this record."""
    s.execute(
        text("SELECT pg_advisory_xact_lock(:ns, hashtext(:id))"),
        {"ns": NAMESPACES[kind], "id": record_id},
    )
