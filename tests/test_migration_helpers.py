"""Helpers for module migrations (``homehub.core.migration_helpers``)."""

from pathlib import Path

import pytest
from sqlalchemy import Engine, text

from homehub import migrate
from homehub.core.db import make_engine, make_session_factory
from homehub.core.migration_helpers import (
    NO_OWNER,
    backfill_space,
    owner_personal_space_id,
    require_owner_space,
)
from homehub.core.models import User
from homehub.core.spaces import ensure_personal_space
from tests.conftest import make_settings


@pytest.fixture
def engine(tmp_path: Path) -> Engine:
    engine = make_engine(make_settings(tmp_path))
    migrate.upgrade(engine)
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE mod_items (id INTEGER PRIMARY KEY, space_id INTEGER)"))
        conn.execute(text("CREATE TABLE mod_empty (id INTEGER PRIMARY KEY, space_id INTEGER)"))
    return engine


def add_people(engine: Engine, *roles: str) -> list[int]:
    ids = []
    with make_session_factory(engine)() as db:
        for n, role in enumerate(roles):
            user = User(username=f"u{n}", password_hash="x", role=role)
            db.add(user)
            db.commit()
            ensure_personal_space(db, user)
            ids.append(user.id)
    return ids


def test_no_owner(engine: Engine) -> None:
    add_people(engine, "adult")
    with engine.begin() as conn:
        assert owner_personal_space_id(conn) is None
        assert require_owner_space(conn, ["mod_items", "mod_empty"]) is None
        conn.execute(text("INSERT INTO mod_items (id) VALUES (1)"))
        with pytest.raises(RuntimeError) as exc:
            require_owner_space(conn, ["mod_empty", "mod_items"])
    assert str(exc.value) == NO_OWNER


def test_owner_space_and_backfill(engine: Engine) -> None:
    add_people(engine, "adult", "owner")
    with make_session_factory(engine)() as db:
        owner_space = db.execute(
            text("SELECT id FROM core_spaces WHERE owner_user_id = 2")
        ).scalar_one()
    with engine.begin() as conn:
        assert owner_personal_space_id(conn) == owner_space
        conn.execute(
            text("INSERT INTO mod_items (id, space_id) VALUES (1, NULL), (2, NULL), (3, 7)")
        )
        assert require_owner_space(conn, ["mod_items"]) == owner_space
        assert backfill_space(conn, "mod_items", owner_space) == 2
        assert backfill_space(conn, "mod_items", owner_space) == 0
        spaces = sorted(conn.execute(text("SELECT space_id FROM mod_items")).scalars())
    assert spaces == sorted([owner_space, owner_space, 7])


def test_table_names_are_checked(engine: Engine) -> None:
    with engine.begin() as conn, pytest.raises(ValueError):
        backfill_space(conn, "mod_items; DROP TABLE core_users", 1)
