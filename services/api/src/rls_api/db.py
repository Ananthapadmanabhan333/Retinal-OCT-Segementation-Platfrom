"""SQLite metadata store with an append-only, hash-chained audit log (ADR-0017 dev slice).

Immutability is enforced in the database itself: triggers abort any UPDATE or DELETE
on ``audit``, ``images``, ``predictions``, ``annotations`` and ``annotation_events``.
Annotation review state is derived from its (append-only) events.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS uploads (
    upload_id TEXT PRIMARY KEY, kind TEXT NOT NULL, format TEXT NOT NULL, size INTEGER NOT NULL,
    sha256 TEXT NOT NULL, received INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL,
    actor TEXT NOT NULL, created_utc TEXT NOT NULL, blob TEXT
);
CREATE TABLE IF NOT EXISTS images (
    image_id TEXT PRIMARY KEY, blob TEXT NOT NULL, format TEXT NOT NULL,
    geometry TEXT NOT NULL, dtype TEXT NOT NULL, created_utc TEXT NOT NULL, actor TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS predictions (
    prediction_id TEXT PRIMARY KEY, image_id TEXT NOT NULL REFERENCES images(image_id),
    model_version TEXT NOT NULL, weights_sha256 TEXT NOT NULL, n_samples INTEGER NOT NULL,
    labels_blob TEXT NOT NULL, entropy_blob TEXT NOT NULL, mi_blob TEXT NOT NULL,
    metadata TEXT NOT NULL, created_utc TEXT NOT NULL, actor TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS annotations (
    annotation_id TEXT PRIMARY KEY, image_id TEXT NOT NULL REFERENCES images(image_id),
    parent_prediction_id TEXT REFERENCES predictions(prediction_id),
    parent_annotation_id TEXT REFERENCES annotations(annotation_id),
    labels_blob TEXT NOT NULL, author TEXT NOT NULL, note TEXT NOT NULL,
    created_utc TEXT NOT NULL, summary TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS annotation_events (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    annotation_id TEXT NOT NULL REFERENCES annotations(annotation_id),
    status TEXT NOT NULL, actor TEXT NOT NULL, statement TEXT NOT NULL, created_utc TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit (
    seq INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, actor TEXT NOT NULL,
    action TEXT NOT NULL, object_type TEXT NOT NULL, object_id TEXT NOT NULL,
    details TEXT NOT NULL, prev_hash TEXT NOT NULL, hash TEXT NOT NULL
);
"""
IMMUTABLE = ("audit", "images", "predictions", "annotations", "annotation_events")
GENESIS = "sha256:" + "0" * 64


def now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:16]}"


class Database:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.lock = threading.RLock()
        self.conn.executescript(SCHEMA)
        for table in IMMUTABLE:
            for op in ("UPDATE", "DELETE"):
                self.conn.execute(
                    f"CREATE TRIGGER IF NOT EXISTS {table}_no_{op.lower()} BEFORE {op} ON {table} "
                    f"BEGIN SELECT RAISE(ABORT, '{table} is append-only'); END"
                )

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        with self.lock:
            self.conn.execute("BEGIN IMMEDIATE")
            try:
                yield self.conn
            except BaseException:
                self.conn.execute("ROLLBACK")
                raise
            self.conn.execute("COMMIT")

    def one(self, sql: str, *args: Any) -> dict[str, Any] | None:
        with self.lock:
            row = self.conn.execute(sql, args).fetchone()
        return dict(row) if row else None

    def all(self, sql: str, *args: Any) -> list[dict[str, Any]]:
        with self.lock:
            return [dict(r) for r in self.conn.execute(sql, args).fetchall()]

    # --- audit --------------------------------------------------------------------------
    def audit(
        self,
        conn: sqlite3.Connection,
        actor: str,
        action: str,
        otype: str,
        oid: str,
        details: dict[str, Any],
    ) -> None:
        """Append one hash-chained audit record (call inside :meth:`tx`). No PHI in details."""
        prev = conn.execute("SELECT hash FROM audit ORDER BY seq DESC LIMIT 1").fetchone()
        prev_hash = prev["hash"] if prev else GENESIS
        ts = now()
        body = json.dumps(
            {
                "ts": ts,
                "actor": actor,
                "action": action,
                "object_type": otype,
                "object_id": oid,
                "details": details,
                "prev_hash": prev_hash,
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        digest = "sha256:" + hashlib.sha256(body.encode()).hexdigest()
        conn.execute(
            "INSERT INTO audit (ts, actor, action, object_type, object_id, details, prev_hash, "
            "hash) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (ts, actor, action, otype, oid, json.dumps(details, sort_keys=True), prev_hash, digest),
        )

    def verify_audit(self) -> dict[str, Any]:
        prev_hash = GENESIS
        rows = self.all("SELECT * FROM audit ORDER BY seq")
        for r in rows:
            body = json.dumps(
                {
                    "ts": r["ts"],
                    "actor": r["actor"],
                    "action": r["action"],
                    "object_type": r["object_type"],
                    "object_id": r["object_id"],
                    "details": json.loads(r["details"]),
                    "prev_hash": r["prev_hash"],
                },
                sort_keys=True,
                separators=(",", ":"),
            )
            expected = "sha256:" + hashlib.sha256(body.encode()).hexdigest()
            if r["prev_hash"] != prev_hash or r["hash"] != expected:
                return {"valid": False, "records": len(rows), "broken_at_seq": r["seq"]}
            prev_hash = r["hash"]
        return {"valid": True, "records": len(rows), "head": prev_hash}
