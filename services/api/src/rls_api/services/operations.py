"""Backup, verified restore, and retention operations (RLS-OPS-001).

Backup = one directory:

    manifest.json        what was backed up, hashes of every file, database revision,
                         audit-chain head, record counts, key ids (never keys)
    manifest.hmac        HMAC-SHA256 of manifest.json under the backup key
    database.dump.rlse   pg_dump (custom format), encrypted with the BACKUP key
    blobs/..             the blob store as stored: already encrypted with the DATA key

Restoring therefore needs **both** keys, which are held outside the backup (key escrow is a
procedure, RLS-OPS-001 §2). A restore always verifies the manifest signature, every file
hash, the audit chain, and that every referenced blob decrypts to its content hash.

Retention: the tool **reports** how long records have been kept against the retention
policy, and purges only **transient** data (expired sessions, abandoned upload parts, stale
work folders, finished learning-export bundles). Records (images, predictions, annotations,
audit) are never deleted by a tool: disposal is a controlled, approved procedure pending
legal review of the retention periods.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import shutil
import subprocess
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import func, select, text

from rls_api.db import Database, audit
from rls_api.db.models import (
    Annotation,
    AuditRecord,
    Image,
    Job,
    Prediction,
    Session,
    Upload,
    utcnow,
)
from rls_api.services.blobcrypto import Keyring, decrypt_file, encrypt_file, key_id
from rls_api.services.store import BlobStore
from rls_api.settings import Settings

ACTOR = (None, "operations")
PG_BIN_DEFAULT = Path("C:/Program Files/PostgreSQL/17/bin")
RECORD_TABLES = (
    "users",
    "images",
    "predictions",
    "annotations",
    "annotation_events",
    "learning_queue_entries",
    "models",
    "model_events",
    "gate_reports",
    "audit_log",
)


class OperationError(RuntimeError):
    """The operation cannot be completed safely."""


def pg_tool(name: str) -> str:
    env = os.environ.get("RLS_PG_BIN")
    for base in ([Path(env)] if env else []) + [PG_BIN_DEFAULT]:
        candidate = base / (name + (".exe" if os.name == "nt" else ""))
        if candidate.is_file():
            return str(candidate)
    found = shutil.which(name)
    if not found:
        raise OperationError(f"{name} not found (set RLS_PG_BIN to PostgreSQL's bin folder)")
    return found


def _pg_env(settings: Settings) -> dict[str, str]:
    """Environment for pg_dump/pg_restore: the password (if any) goes only to the child."""
    env = dict(os.environ)
    if settings.database_password:
        env["PGPASSWORD"] = settings.database_password
    return env


def libpq_url(url: str) -> str:
    """SQLAlchemy URL -> libpq URL (passwords come from pgpass, never the command line)."""
    return url.replace("postgresql+psycopg://", "postgresql://", 1)


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return "sha256:" + h.hexdigest()


def _backup_keyring(settings: Settings) -> Keyring:
    if not settings.backup_key:
        raise OperationError("RLS_BACKUP_KEY is not set (generate with `rls_api keygen`)")
    return Keyring(settings.backup_key)


def _sign(manifest: bytes, keyring: Keyring) -> str:
    return hmac.new(keyring.current, manifest, hashlib.sha256).hexdigest()


def _counts(db: Database) -> dict[str, int]:
    out = {}
    with db.engine.connect() as conn:
        for t in RECORD_TABLES:
            out[t] = int(conn.execute(text(f"SELECT count(*) FROM {t}")).scalar() or 0)  # noqa: S608 - fixed table names
    return out


def backup(settings: Settings, db: Database, out_root: Path) -> Path:
    from rls_api.db.migrate import current

    keyring = _backup_keyring(settings)
    store = BlobStore(settings.data_dir / "blobs", settings.keyring())
    plaintext = [b for b in store.blobs() if store.needs_encryption(b)]
    if plaintext:
        raise OperationError(
            f"{len(plaintext)} blobs are not encrypted under the current data key; "
            "run `rls_api encrypt-blobs` before backing up"
        )
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    target = out_root / f"rls-backup-{stamp}"
    target.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory() as tmp:
        dump = Path(tmp) / "database.dump"
        subprocess.run(  # noqa: S603 - fixed tool, URL from settings, no shell
            [
                pg_tool("pg_dump"),
                "--format=custom",
                f"--file={dump}",
                libpq_url(settings.database_url),
            ],
            check=True,
            capture_output=True,
            env=_pg_env(settings),
        )
        encrypt_file(dump, target / "database.dump.rlse", keyring, b"rls-backup|database.dump")
    # Ordering (review M2): the dump is taken first, blobs are content-addressed and append-only,
    # so every blob the dump references is in the copy; later blobs are harmless extras.
    shutil.copytree(store.root, target / "blobs", ignore=shutil.ignore_patterns("*.tmp", "tmp*"))
    models = _copy_model_artifacts(settings, db, target / "models")
    tracking = settings.repo_root / "mlruns" / "mlflow.db"
    if tracking.is_file():  # experiment tracking (metrics and parameters, no personal data)
        (target / "tracking").mkdir()
        import sqlite3

        # online backup API: consistent even while a training run writes to the database
        src = sqlite3.connect(f"file:{tracking.as_posix()}?mode=ro", uri=True)
        dst = sqlite3.connect(target / "tracking" / "mlflow.db")
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
    with db.session() as s:
        chain = audit.verify(s)
    files = {
        p.relative_to(target).as_posix(): _sha(p) for p in sorted(target.rglob("*")) if p.is_file()
    }
    manifest = {
        "kind": "rls-backup",
        "format": 1,
        "created_utc": datetime.now(UTC).replace(microsecond=0).isoformat(),
        "database_revision": current(db.engine),
        "audit": chain,
        "counts": _counts(db),
        "data_key_id": (settings.keyring() or keyring).current_id.hex(),
        "backup_key_id": keyring.current_id.hex(),
        "files": files,
        "models": models,
        "note": "Restoring needs the backup key AND the data key; neither is in this folder.",
    }
    raw = json.dumps(manifest, indent=1, sort_keys=True).encode()
    (target / "manifest.json").write_bytes(raw)
    (target / "manifest.hmac").write_text(_sign(raw, keyring), encoding="utf-8")
    with db.session() as s:
        audit.record(
            s, ACTOR, "backup.created", "system", target.name, {"files": len(files), "audit": chain}
        )
    return target


def verify_backup(folder: Path, settings: Settings) -> dict[str, Any]:
    keyring = _backup_keyring(settings)
    raw = (folder / "manifest.json").read_bytes()
    claimed = (folder / "manifest.hmac").read_text(encoding="utf-8").strip()
    if not hmac.compare_digest(_sign(raw, keyring), claimed):
        raise OperationError("manifest signature invalid: wrong backup key or modified backup")
    manifest = json.loads(raw)
    for rel, digest in manifest["files"].items():
        path = folder / rel
        if not path.is_file() or _sha(path) != digest:
            raise OperationError(f"backup file missing or modified: {rel}")
    extra = {
        p.relative_to(folder).as_posix()
        for p in folder.rglob("*")
        if p.is_file()
        and p.relative_to(folder).as_posix() not in ("manifest.json", "manifest.hmac")
    } - set(manifest["files"])
    if extra:
        raise OperationError(f"unexpected files in backup: {sorted(extra)[:5]}")
    return dict(manifest)


def _copy_model_artifacts(settings: Settings, db: Database, dest: Path) -> list[dict[str, str]]:
    """Weights, manifest and config of every registered model (registry without weights is
    useless for recovery and rollback)."""
    from rls_api.db.models import Model

    out = []
    with db.session() as s:
        rows = s.execute(select(Model.id, Model.manifest_path, Model.weights_sha256)).all()
    for model_id, rel, weights in rows:
        manifest = settings.repo_root / rel
        if not manifest.is_file():
            raise OperationError(f"model {model_id}: manifest missing at {rel}")
        meta = json.loads(manifest.read_text(encoding="utf-8"))
        for name in (manifest.name, meta["weights_file"], "config.json"):
            src = manifest.parent / name
            if not src.is_file():
                raise OperationError(f"model {model_id}: {name} missing next to {rel}")
            out_path = dest / Path(rel).parent / name
            out_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, out_path)
        if _sha(dest / Path(rel).parent / meta["weights_file"]) != weights:
            raise OperationError(f"model {model_id}: weights on disk do not match the registry")
        out.append({"id": model_id, "manifest": rel, "weights_sha256": weights})
    return out


def restore(
    folder: Path,
    settings: Settings,
    target_url: str,
    target_data_dir: Path,
    allow_non_test: bool = False,
    models_root: Path | None = None,
) -> dict[str, Any]:
    """Restore into an EMPTY or test database and a new data folder, then verify everything."""
    from rls_api.db.migrate import current

    manifest = verify_backup(folder, settings)
    keyring = _backup_keyring(settings)
    name = target_url.rsplit("/", 1)[-1].split("?")[0]
    if "test" not in name and not allow_non_test:
        raise OperationError(
            f"refusing to restore into '{name}': only databases whose name contains 'test', "
            "unless --allow-non-test is given for a new, empty database"
        )
    target_db = Database(target_url, settings.database_password)
    with target_db.engine.begin() as conn:
        tables = conn.execute(
            text("SELECT count(*) FROM information_schema.tables WHERE table_schema='public'")
        ).scalar()
        if tables and "test" not in name:
            raise OperationError(f"'{name}' is not empty; restore only into an empty database")
        conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))
    blobs_dir = target_data_dir / "blobs"
    if blobs_dir.exists() and any(blobs_dir.iterdir()):
        raise OperationError(f"{blobs_dir} is not empty")
    with tempfile.TemporaryDirectory() as tmp:
        dump = Path(tmp) / "database.dump"
        decrypt_file(folder / "database.dump.rlse", dump, keyring, b"rls-backup|database.dump")
        subprocess.run(  # noqa: S603 - fixed tool, verified input, no shell
            [
                pg_tool("pg_restore"),
                "--no-owner",
                "--exit-on-error",
                f"--dbname={libpq_url(target_url)}",
                str(dump),
            ],
            check=True,
            capture_output=True,
            env=_pg_env(settings),
        )
    shutil.copytree(folder / "blobs", blobs_dir, dirs_exist_ok=True)
    model_errors = []
    if models_root is not None and (folder / "models").is_dir():
        for m in manifest.get("models", []):
            src_dir = folder / "models" / Path(m["manifest"]).parent
            dst_dir = models_root / Path(m["manifest"]).parent
            for src in src_dir.iterdir():
                dst = dst_dir / src.name
                if dst.exists() and _sha(dst) != _sha(src):
                    model_errors.append(f"{dst} exists with different content; not overwritten")
                    continue
                dst.parent.mkdir(parents=True, exist_ok=True)
                if not dst.exists():
                    shutil.copy2(src, dst)
            meta = json.loads((dst_dir / Path(m["manifest"]).name).read_text(encoding="utf-8"))
            if _sha(dst_dir / meta["weights_file"]) != m["weights_sha256"]:
                model_errors.append(f"model {m['id']}: restored weights hash mismatch")
    report: dict[str, Any] = {"backup": folder.name, "created_utc": manifest["created_utc"]}
    report["revision_ok"] = current(target_db.engine) == manifest["database_revision"]
    with target_db.session() as s:
        chain = audit.verify(s)
    report["audit_ok"] = chain.get("valid") is True and chain.get("head") == manifest["audit"].get(
        "head"
    )
    report["counts_ok"] = _counts(target_db) == manifest["counts"]
    store = BlobStore(blobs_dir, settings.keyring())
    referenced = _referenced_blobs(target_db)
    bad = []
    for b in sorted(referenced):
        try:
            for _ in store.iter_chunks(b):
                pass
        except Exception as exc:
            bad.append(f"{b}: {exc}")
    report["blobs_checked"] = len(referenced)
    report["blob_errors"] = bad[:20]
    report["models_restored"] = len(manifest.get("models", [])) if models_root else 0
    report["model_errors"] = model_errors
    report["ok"] = all(
        (report["revision_ok"], report["audit_ok"], report["counts_ok"], not bad, not model_errors)
    )
    target_db.dispose()
    return report


def _referenced_blobs(db: Database) -> set[str]:
    out: set[str] = set()
    with db.session() as s:
        out |= {b for (b,) in s.execute(select(Image.blob)) if b}
        for row in s.execute(
            select(Prediction.labels_blob, Prediction.entropy_blob, Prediction.mi_blob)
        ):
            out |= {b for b in row if b}
        for ann in s.execute(select(Annotation.labels_blob, Annotation.boundaries_blob)):
            out |= {b for b in ann if b}
    return out


# --- retention ----------------------------------------------------------------------------------


def load_retention_policy(settings: Settings) -> dict[str, Any]:
    path = settings.configs_dir / "governance" / "retention_policy.yaml"
    with path.open(encoding="utf-8") as f:
        return dict(yaml.safe_load(f))


def retention_report(settings: Settings, db: Database) -> dict[str, Any]:
    """How long records have been kept, against the policy. Read-only."""
    policy = load_retention_policy(settings)
    now = utcnow()
    categories: dict[str, Any] = {}
    with db.session() as s:
        for name, model, column in (
            ("images", Image, Image.created_at),
            ("predictions", Prediction, Prediction.created_at),
            ("annotations", Annotation, Annotation.created_at),
            ("audit_log", AuditRecord, AuditRecord.ts),
        ):
            n, oldest = s.execute(select(func.count(), func.min(column))).one()
            rule = (policy.get("records") or {}).get(name, {})
            days = rule.get("retain_days")
            over = 0
            if days:
                over = int(
                    s.execute(
                        select(func.count()).where(column < now - timedelta(days=int(days)))
                    ).scalar()
                    or 0
                )
            categories[name] = {
                "records": int(n),
                "oldest": oldest.isoformat() if oldest else None,
                "retain_days": days,
                "policy_status": rule.get("status", "undecided"),
                "beyond_retention": over,
                "_model": model.__name__,
            }
    return {
        "generated_utc": now.isoformat(),
        "policy_version": policy.get("version"),
        "policy_status": policy.get("status"),
        "categories": {
            k: {kk: vv for kk, vv in v.items() if kk != "_model"} for k, v in categories.items()
        },
        "transient": purge_transient(settings, db, apply=False),
        "note": "Records are never deleted by this tool; disposal follows RLS-OPS-001 §4.",
    }


def purge_transient(settings: Settings, db: Database, apply: bool) -> dict[str, Any]:
    """Expired sessions, abandoned uploads, stale work folders, finished learning bundles."""
    policy = load_retention_policy(settings).get("transient") or {}
    now = utcnow()
    sess_cut = now - timedelta(days=int(policy.get("expired_sessions_days", 7)))
    upl_cut = now - timedelta(hours=int(policy.get("abandoned_uploads_hours", 24)))
    work_cut = (now - timedelta(hours=int(policy.get("work_dirs_hours", 24)))).timestamp()
    out: dict[str, Any] = {"applied": apply}
    with db.session() as s:
        sessions = (
            s.execute(
                select(Session).where(
                    (Session.expires_at < sess_cut) | (Session.revoked_at < sess_cut)
                )
            )
            .scalars()
            .all()
        )
        uploads = (
            s.execute(select(Upload).where(Upload.status == "open", Upload.created_at < upl_cut))
            .scalars()
            .all()
        )
        parts = [settings.data_dir / "uploads" / f"{u.id}.part" for u in uploads]
        finished = {
            j.id
            for j in s.execute(
                select(Job).where(Job.kind == "learn", Job.finished_at.is_not(None))
            ).scalars()
        }
        bundles = [
            d
            for d in (settings.data_dir / "learning").glob("*")
            if d.is_dir() and d.name in finished
        ]
        work = [d for d in (settings.data_dir / "work").glob("*") if d.stat().st_mtime < work_cut]
        out |= {
            "expired_sessions": len(sessions),
            "abandoned_uploads": len(uploads),
            "learning_bundles": len(bundles),
            "stale_work_items": len(work),
        }
        if apply:
            for sess in sessions:
                s.delete(sess)
            for u in uploads:
                u.status = "expired"
            for p in parts:
                p.unlink(missing_ok=True)
            for d in bundles + work:
                if d.is_dir():
                    shutil.rmtree(d, ignore_errors=True)
                else:
                    d.unlink(missing_ok=True)
            audit.record(s, ACTOR, "retention.transient_purged", "system", "-", dict(out))
    return out


def blob_key_id(settings: Settings) -> str | None:
    kr = settings.keyring()
    return key_id(kr.current).hex() if kr else None
