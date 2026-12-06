"""Database access: engine/session factory, schema migrations and the audit chain."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker


class Database:
    def __init__(self, url: str, password: str | None = None) -> None:
        """``password`` comes from a secret file (containers); otherwise libpq uses pgpass.
        It is never part of the URL, so it cannot leak through logs or error messages."""
        connect_args = {"password": password} if password else {}
        self.engine: Engine = create_engine(
            url,
            pool_pre_ping=True,
            pool_size=10,
            max_overflow=5,
            connect_args=connect_args,
            hide_parameters=True,  # bound values (user data) never appear in errors or logs
        )
        self.factory = sessionmaker(self.engine, expire_on_commit=False)

    @contextmanager
    def session(self) -> Iterator[Session]:
        """One transaction: commit on success, roll back on any error."""
        with self.factory() as session, session.begin():
            yield session

    def dispose(self) -> None:
        self.engine.dispose()
