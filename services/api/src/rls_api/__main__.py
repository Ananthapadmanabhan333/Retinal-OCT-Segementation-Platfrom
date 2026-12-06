"""``rls-api`` command line: serve, migrate, create-admin, worker, status, keys, backups,
retention (RLS-OPS-001)."""

from __future__ import annotations

import argparse
import getpass
import sys


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="rls-api", description="RLS research platform backend (ADR-0018)."
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("serve", help="run the API (localhost by default)")
    mg = sub.add_parser("migrate", help="apply database migrations")
    mg.add_argument(
        "--grant-app-role",
        metavar="ROLE",
        help="then give ROLE least-privilege access (run as the schema owner)",
    )
    admin = sub.add_parser(
        "create-admin", help="create the first administrator (password prompted)"
    )
    admin.add_argument("--username", required=True)
    admin.add_argument("--display-name", required=True)
    worker = sub.add_parser("worker", help="run the GPU job worker")
    worker.add_argument(
        "--no-gpu-wait", action="store_true", help="do not wait for other GPU processes"
    )
    worker.add_argument("--once", action="store_true", help="process at most one polling cycle")
    sub.add_parser("status", help="database revision, audit chain, encryption at rest")
    sub.add_parser("inference", help="run the internal GPU inference service (ADR-0021)")
    md = sub.add_parser("model", help="champion status, or roll back to a previous champion")
    md.add_argument("action", choices=("status", "rollback"))
    md.add_argument("--to", help="model id to roll back to (must have been an approved champion)")
    md.add_argument("--statement", help="reason, at least 10 characters (recorded)")
    sub.add_parser("keygen", help="print a new random AES-256 key (for RLS_DATA_KEY etc.)")
    sub.add_parser(
        "encrypt-blobs", help="encrypt plaintext blobs / re-encrypt under the current data key"
    )
    bk = sub.add_parser("backup", help="encrypted, signed backup of database and blob store")
    bk.add_argument("--out", required=True, help="folder that receives the backup")
    vb = sub.add_parser("verify-backup", help="check a backup's signature and file hashes")
    vb.add_argument("folder")
    rs = sub.add_parser("restore", help="restore a backup into a TEST or empty database")
    rs.add_argument("folder")
    rs.add_argument("--database-url", required=True)
    rs.add_argument("--data-dir", required=True)
    rs.add_argument("--allow-non-test", action="store_true")
    rs.add_argument("--models-dir", help="where to restore model artefacts (repository root)")
    rt = sub.add_parser("retention", help="retention report, or purge transient data")
    rt.add_argument("action", choices=("report", "purge"))
    rt.add_argument("--apply", action="store_true", help="purge: actually delete (default dry run)")
    args = parser.parse_args(argv)

    if args.command == "keygen":
        from rls_api.services.blobcrypto import new_key

        print(new_key())
        return 0

    from rls_api.settings import Settings, SettingsError

    try:
        settings = Settings.from_env()
    except SettingsError as exc:
        print(f"configuration error: {exc}", file=sys.stderr)
        return 2

    from rls_api.db.migrate import current, upgrade

    db = settings.database()
    if args.command == "migrate":
        upgrade(db.engine)
        print(f"database at revision {current(db.engine)}")
        if args.grant_app_role:
            from rls_api.db.migrate import grant_app_role

            grant_app_role(db.engine, args.grant_app_role)
            print(f"least-privilege grants applied to {args.grant_app_role}")
        return 0
    if current(db.engine) is None:
        print("database not migrated: run `rls-api migrate` first", file=sys.stderr)
        return 2
    from rls_api.observability import configure_logging

    if args.command == "inference":
        import uvicorn

        from rls_api.inference_app import create_inference_app

        configure_logging("inference", settings.log_level)
        host, _, port = settings.inference_bind.rpartition(":")
        uvicorn.run(
            create_inference_app(settings, db),
            host=host,
            port=int(port),
            log_config=None,
            server_header=False,
        )
        return 0
    if args.command == "model":
        return _model_command(args, settings, db)
    if args.command == "serve":
        import uvicorn

        from rls_api.app import create_app

        configure_logging("api", settings.log_level)

        scheme = "https" if settings.tls else "http"
        print(f"RLS API on {scheme}://{settings.host}:{settings.port}/api/v1 - RESEARCH USE ONLY")
        tls: dict[str, str] = (
            {"ssl_certfile": str(settings.tls_cert), "ssl_keyfile": str(settings.tls_key)}
            if settings.tls
            else {}
        )
        uvicorn.run(
            create_app(settings, db),
            host=settings.host,
            port=settings.port,
            log_config=None,
            proxy_headers=settings.behind_proxy,
            forwarded_allow_ips="*" if settings.behind_proxy else None,
            server_header=False,
            **tls,  # type: ignore[arg-type]
        )
        return 0
    if args.command == "create-admin":
        return _create_admin(db, args.username, args.display_name)
    if args.command == "worker":
        from rls_api.services.jobs import Worker

        configure_logging("worker", settings.log_level)
        print("job worker started - waits for an idle GPU unless --no-gpu-wait")
        Worker(settings, db, wait_for_idle_gpu=not args.no_gpu_wait).run_forever(once=args.once)
        return 0
    if args.command == "status":
        from rls_api.db import audit
        from rls_api.services.store import BlobStore

        store = BlobStore(settings.data_dir / "blobs", settings.keyring())
        pending = sum(1 for b in store.blobs() if store.needs_encryption(b))
        with db.session() as s:
            print(
                {
                    "revision": current(db.engine),
                    "audit": audit.verify(s),
                    "encryption_at_rest": "on" if store.encrypted else "OFF (plaintext mode)",
                    "blobs_not_under_current_key": pending,
                    "tls": settings.tls,
                }
            )
        return 0
    return _operations(args, settings, db)


def _model_command(args: argparse.Namespace, settings: object, db: object) -> int:
    """Operator path to the champion (works when the web UI is down). Audited."""
    import getpass

    from rls_api.db import Database, audit
    from rls_api.services import model_lifecycle as lifecycle
    from rls_api.services.inference_backend import NotDeployableError, check_deployable

    if not isinstance(db, Database):
        raise TypeError("expected a Database")
    actor = (None, f"cli:{getpass.getuser()}")
    with db.session() as s:
        if args.action == "status":
            champ = lifecycle.champion(s)
            if champ is None:
                print({"champion": None})
                return 1
            try:
                check_deployable(s, champ.id, champ.weights_sha256)
                deployable = "yes"
            except NotDeployableError as exc:
                deployable = f"NO: {exc}"
            print(
                {
                    "champion": champ.id,
                    "version": champ.version,
                    "deployable": deployable,
                    "history": [
                        (e.event, e.created_at.isoformat()) for e in lifecycle.events(s, champ.id)
                    ],
                }
            )
            return 0
        if not args.to or not args.statement or len(args.statement.strip()) < 10:
            print(
                "rollback needs --to MODEL_ID and --statement (>= 10 characters)", file=sys.stderr
            )
            return 2
        from rls_api.db.models import Model

        target = s.get(Model, args.to)
        if target is None:
            print("model not found", file=sys.stderr)
            return 2
        try:
            result = lifecycle.activate(s, target, actor, args.statement.strip(), rollback=True)
        except lifecycle.LifecycleError as exc:
            print(f"refused: {exc}", file=sys.stderr)
            return 2
        audit.record(
            s,
            actor,
            "model.rolled_back",
            "model",
            target.id,
            {"version": target.version, "previous": result["previous"], "via": "cli"},
        )
    print(f"rolled back: {target.version} is the champion again (previous {result['previous']})")
    print("restart or reload the inference service if it caches the previous model")
    return 0


def _operations(args: argparse.Namespace, settings: object, db: object) -> int:
    from pathlib import Path

    from rls_api.db import Database
    from rls_api.services import operations as ops
    from rls_api.settings import Settings

    if not isinstance(settings, Settings) or not isinstance(db, Database):
        raise TypeError("expected Settings and Database")
    try:
        if args.command == "encrypt-blobs":
            from rls_api.services.store import BlobStore

            store = BlobStore(settings.data_dir / "blobs", settings.keyring())
            print(store.encrypt_existing())
            return 0
        if args.command == "backup":
            print(f"backup: {ops.backup(settings, db, Path(args.out))}")
            return 0
        if args.command == "verify-backup":
            m = ops.verify_backup(Path(args.folder), settings)
            print(f"backup verified: {len(m['files'])} files, created {m['created_utc']}")
            return 0
        if args.command == "restore":
            report = ops.restore(
                Path(args.folder),
                settings,
                args.database_url,
                Path(args.data_dir),
                allow_non_test=args.allow_non_test,
                models_root=Path(args.models_dir) if args.models_dir else None,
            )
            print(report)
            return 0 if report["ok"] else 1
        if args.command == "retention":
            if args.action == "report":
                print(ops.retention_report(settings, db))
            else:
                print(ops.purge_transient(settings, db, apply=args.apply))
            return 0
    except ops.OperationError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    return 1


def _create_admin(db: object, username: str, display_name: str) -> int:
    from sqlalchemy import func, select

    from rls_api.db import Database
    from rls_api.db import audit as audit_log
    from rls_api.db.models import User
    from rls_api.security.crypto import PasswordPolicyError, check_password_policy, hash_password

    if not isinstance(db, Database):
        raise TypeError("expected a Database")
    password = getpass.getpass(
        "Temporary password (min 12 characters; must be changed at first sign-in): "
    )
    if password != getpass.getpass("Repeat: "):
        print("passwords differ", file=sys.stderr)
        return 2
    try:
        check_password_policy(password, username)
    except PasswordPolicyError as exc:
        print(exc, file=sys.stderr)
        return 2
    with db.session() as s:
        if s.execute(select(User).where(func.lower(User.username) == username.lower())).first():
            print("user exists", file=sys.stderr)
            return 2
        user = User(
            username=username.lower(),
            display_name=display_name,
            roles=["admin"],
            password_hash=hash_password(password),
            must_change_password=True,
        )
        s.add(user)
        s.flush()
        audit_log.record(
            s,
            (None, "cli"),
            "user.created",
            "user",
            user.id,
            {"username": user.username, "roles": ["admin"], "via": "create-admin"},
        )
    print(f"administrator '{username}' created; sign in to change the password and enrol MFA")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
