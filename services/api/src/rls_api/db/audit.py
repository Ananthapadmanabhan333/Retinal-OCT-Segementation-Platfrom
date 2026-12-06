"""Append-only, hash-chained audit log (FR-AUD-001). No PHI in details."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from rls_api.db.models import AuditRecord, utcnow

GENESIS = "sha256:" + "0" * 64
_CHAIN_LOCK = 0x524C53  # pg_advisory_xact_lock key: serialises appends to the chain


def _digest(
    ts: datetime,
    actor_id: str | None,
    actor_name: str,
    action: str,
    object_type: str,
    object_id: str,
    details: dict[str, Any],
    prev_hash: str,
) -> str:
    body = json.dumps(
        {
            "ts": ts.astimezone(UTC).isoformat(),
            "actor_id": actor_id,
            "actor_name": actor_name,
            "action": action,
            "object_type": object_type,
            "object_id": object_id,
            "details": details,
            "prev_hash": prev_hash,
        },
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return "sha256:" + hashlib.sha256(body.encode()).hexdigest()


def record_now(
    db: Any,
    actor: tuple[str | None, str],
    action: str,
    object_type: str,
    object_id: str,
    details: dict[str, Any] | None = None,
    ip: str | None = None,
) -> None:
    """Append one record in its OWN transaction, committed immediately.

    For security events that are followed by an error response (denials, lockouts, failed
    checks): a record written in the request's transaction would be rolled back with it.
    """
    with db.session() as s:
        record(s, actor, action, object_type, object_id, details, ip)


def record(
    session: Session,
    actor: tuple[str | None, str],
    action: str,
    object_type: str,
    object_id: str,
    details: dict[str, Any] | None = None,
    ip: str | None = None,
) -> AuditRecord:
    """Append one record inside the caller's transaction (it commits or rolls back with it)."""
    session.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _CHAIN_LOCK})
    prev = session.execute(
        select(AuditRecord.hash).order_by(AuditRecord.seq.desc()).limit(1)
    ).scalar()
    prev_hash = prev or GENESIS
    ts = utcnow().replace(microsecond=0)
    clean = json.loads(json.dumps(details or {}, default=str))
    rec = AuditRecord(
        ts=ts,
        actor_id=actor[0],
        actor_name=actor[1],
        action=action,
        object_type=object_type,
        object_id=object_id,
        details=clean,
        ip=ip,
        prev_hash=prev_hash,
        hash=_digest(ts, actor[0], actor[1], action, object_type, object_id, clean, prev_hash),
    )
    session.add(rec)
    session.flush()
    return rec


def verify(session: Session, batch: int = 5000) -> dict[str, Any]:
    prev_hash, count, last_seq = GENESIS, 0, 0
    while True:
        rows = (
            session.execute(
                select(AuditRecord)
                .where(AuditRecord.seq > last_seq)
                .order_by(AuditRecord.seq)
                .limit(batch)
            )
            .scalars()
            .all()
        )
        if not rows:
            break
        for r in rows:
            expected = _digest(
                r.ts,
                r.actor_id,
                r.actor_name,
                r.action,
                r.object_type,
                r.object_id,
                r.details,
                r.prev_hash,
            )
            if r.prev_hash != prev_hash or r.hash != expected:
                return {"valid": False, "records": count, "broken_at_seq": r.seq}
            prev_hash, count, last_seq = r.hash, count + 1, r.seq
    return {"valid": True, "records": count, "head": prev_hash}
