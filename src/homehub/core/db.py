"""Database engine, session factory and declarative base."""

from collections.abc import Iterator
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.engine import make_url
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from homehub.core import guard as _guard  # noqa: F401  (registers the session guard)
from homehub.core.config import Settings


class Base(DeclarativeBase):
    """Base class for core models. Modules should use their own tables prefix."""


def make_engine(settings: Settings) -> Engine:
    url = make_url(settings.database_url.get_secret_value())
    is_sqlite = url.get_backend_name() == "sqlite"
    if is_sqlite and url.database and url.database != ":memory:":
        Path(url.database).parent.mkdir(parents=True, exist_ok=True)

    engine = create_engine(url)
    if is_sqlite:
        busy_ms = settings.sqlite_busy_timeout_ms

        @event.listens_for(engine, "connect")
        def _sqlite_pragmas(dbapi_connection: Any, _record: Any) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA foreign_keys=ON")
            # Wait for a competing writer instead of failing after pysqlite's 5 s default.
            cursor.execute(f"PRAGMA busy_timeout={int(busy_ms)}")
            # WAL + NORMAL is the SQLite-recommended pair: no corruption risk, fsync only at
            # checkpoints; a power cut may lose the last commits, not the database.
            cursor.execute("PRAGMA synchronous=NORMAL")
            cursor.close()

    return engine


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False)


def session_scope(factory: sessionmaker[Session]) -> Iterator[Session]:
    with factory() as session:
        yield session
