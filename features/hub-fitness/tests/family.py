"""What the family tests share: a fresh app per world and one member's data.

:func:`member_snapshot` is the harness's view of a person: every row of every member table (the
map export and delete use, ``account.scopes()``), raw column values with sealed bytes as they are,
ordered by primary key; the member row and the audit rows about them; their rows in the two
global tables that are keyed by them (the "announced" PR keys and their private chat's outbox);
and their photo files with sizes and SHA-256. The other global tables (``GLOBAL_TABLES``) are left
out. Values never leave this dict: the harness reports table names and counts only.
"""

import hashlib
import os
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from homehub import migrate
from homehub.app import create_app
from homehub.core.db import make_engine
from homehub.core.models import User
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from homehub_fitness import MIGRATIONS
from homehub_fitness.models import Audit, BotOutbox, BotPost, Member
from homehub_fitness.services import account, members, photos
from tests.conftest import FITNESS, TODAY, data_key, make_settings

# The worlds' fixed clock: the conftest's Monday, 07:30 UTC.
NOW = datetime(TODAY.year, TODAY.month, TODAY.day, 7, 30)

Snapshot = dict[str, list[tuple[Any, ...]]]


@contextmanager
def _env(values: dict[str, str]) -> Iterator[None]:
    """Set environment variables while the app registers its modules (read once there)."""
    old = {k: os.environ.get(k) for k in values}
    os.environ.update(values)
    try:
        yield
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def make_app(folder: Path) -> FastAPI:
    """A fresh app on a new SQLite file in ``folder``: migrated, fitness loaded, no users, its
    own data key and photo folder, and the fixed clock (both worlds see the same day)."""
    folder.mkdir(parents=True, exist_ok=True)
    settings = make_settings(folder)
    engine = make_engine(settings)
    migrate.upgrade(engine, {"fitness": MIGRATIONS})
    engine.dispose()
    env = {
        "HUB_FITNESS_PLAN_ITERATIONS": "200",
        "HUB_FITNESS_DATA_KEY_FILE": str(data_key(folder)),
        "HUB_FITNESS_DATA_DIR": str(folder / "fitness-data"),
    }
    with _env(env):
        app = create_app(settings, eps=[FITNESS])
    app.state.fitness_clock = lambda: TODAY
    app.state.fitness_now = lambda: NOW
    return app


def core_user_id(app: FastAPI, username: str) -> int:
    with app.state.session_factory() as db:
        uid = db.scalar(select(User.id).where(User.username == username))
    if uid is None:
        raise AssertionError(f"no Hub user {username!r}")
    return int(uid)


def member_id_of(app: FastAPI, username: str) -> int | None:
    with app.state.session_factory() as db:
        row = members.by_core_user(db, core_user_id(app, username))
        return None if row is None else row.id


def _rows(db: Session, query: Any) -> list[tuple[Any, ...]]:
    return [tuple(r) for r in db.execute(query).all()]


def member_snapshot(app: FastAPI, member_id: int) -> dict[str, Any]:
    """Everything kept for one member, raw (see the module docstring)."""
    out: dict[str, Any] = {}
    with app.state.session_factory() as db:
        for name, scope in account.scopes().items():
            t = scope.table
            query = select(t).where(scope.where(member_id)).order_by(*t.primary_key.columns)
            out[name] = _rows(db, query)
        out[Member.__tablename__] = _rows(
            db, select(Member.__table__).where(Member.id == member_id)
        )
        who = or_(Audit.actor_id == member_id, Audit.subject_id == member_id)
        out[Audit.__tablename__] = _rows(db, select(Audit.__table__).where(who).order_by(Audit.id))
        out["fitness_bot_posts (theirs)"] = _rows(
            db, select(BotPost.__table__).where(BotPost.key.startswith(f"pr:{member_id}:"))
        )
        tg = db.scalar(select(Member.tg_user_id).where(Member.id == member_id))
        out["fitness_bot_outbox (theirs)"] = (
            []
            if tg is None
            else _rows(
                db,
                select(BotOutbox.__table__).where(BotOutbox.chat_id == tg).order_by(BotOutbox.id),
            )
        )
    out["photo files"] = photo_files(app.state.fitness_config.data_dir, member_id)
    return out


def photo_files(data_dir: Path, member_id: int) -> list[tuple[Any, ...]]:
    """(name, size, sha256) of every file in the member's photo folder, by name."""
    where = photos.folder(data_dir, member_id)
    if not where.is_dir():
        return []
    return [
        (p.name, p.stat().st_size, hashlib.sha256(p.read_bytes()).hexdigest())
        for p in sorted(where.iterdir())
        if p.is_file()
    ]


def snapshot(app: FastAPI, username: str) -> dict[str, Any]:
    """The harness's ``snapshot``: the data of that Hub user's member (none yet: empty)."""
    member_id = member_id_of(app, username)
    return {} if member_id is None else member_snapshot(app, member_id)


def filled(dump: dict[str, Any]) -> set[str]:
    """The parts of a snapshot that hold something."""
    return {k for k, v in dump.items() if v}
