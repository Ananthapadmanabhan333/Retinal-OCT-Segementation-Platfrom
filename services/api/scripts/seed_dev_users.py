"""Create one development account per role (local development only).

Passwords are random and written to ``data/api/dev-credentials.txt`` (git-ignored); each
account must change its password at first sign-in. Refuses to run against a database that
already has users, so it can never reset real accounts.

    uv run --frozen python services/api/scripts/seed_dev_users.py
"""

from __future__ import annotations

import secrets
import sys
from pathlib import Path

from sqlalchemy import func, select

from rls_api.db import Database, audit
from rls_api.db.models import User
from rls_api.security.crypto import hash_password
from rls_api.settings import Settings

ACCOUNTS = [
    ("admin.dev", "Admin (dev)", ["admin"]),
    ("annotator.dev", "Annette Annotator (dev)", ["annotator"]),
    ("reviewer.dev", "Dr Rhea Reviewer (dev)", ["reviewer"]),
    ("mleng.dev", "Mo ML Engineer (dev)", ["ml_engineer"]),
    ("auditor.dev", "Aud Itor (dev)", ["auditor"]),
]


def main() -> int:
    settings = Settings.from_env()
    db = Database(settings.database_url)
    out = settings.data_dir / "dev-credentials.txt"
    with db.session() as s:
        if s.execute(select(func.count()).select_from(User)).scalar_one():
            print("users already exist; not seeding", file=sys.stderr)
            return 1
        lines = [
            "# Development accounts (git-ignored). Temporary passwords: change at first sign-in."
        ]
        for username, name, roles in ACCOUNTS:
            password = secrets.token_urlsafe(15)
            user = User(
                username=username,
                display_name=name,
                roles=roles,
                password_hash=hash_password(password),
                must_change_password=True,
            )
            s.add(user)
            s.flush()
            audit.record(
                s,
                (None, "seed-dev"),
                "user.created",
                "user",
                user.id,
                {"username": username, "roles": roles, "via": "seed_dev_users"},
            )
            lines.append(f"{username}\t{password}\t{','.join(roles)}")
    out.parent.mkdir(parents=True, exist_ok=True)
    Path(out).write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"created {len(ACCOUNTS)} accounts; credentials in {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
