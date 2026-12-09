"""Migration ``core0003``: the owner, private spaces and the new tables."""

from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import Engine, inspect, text

from homehub import migrate
from homehub.core.db import make_engine
from tests.conftest import make_settings

NEW_TABLES = {
    "core_spaces",
    "core_space_members",
    "core_invites",
    "core_module_grants",
    "core_audit",
}


@pytest.fixture
def engine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Engine:
    monkeypatch.delenv("HUB_OWNER", raising=False)
    engine = make_engine(make_settings(tmp_path))
    command.upgrade(migrate.make_config(engine, {}), "core0002")
    return engine


def add_users(engine: Engine, *names: str) -> None:
    with engine.begin() as conn:
        for name in names:
            conn.execute(
                text(
                    "INSERT INTO core_users (username, password_hash, is_active, created_at) "
                    "VALUES (:n, 'x', 1, '2026-01-01 00:00:00')"
                ),
                {"n": name},
            )


def version(engine: Engine) -> list[str]:
    with engine.connect() as conn:
        return list(conn.execute(text("SELECT version_num FROM alembic_version")).scalars())


def rows(engine: Engine, sql: str) -> list[tuple[object, ...]]:
    with engine.connect() as conn:
        return [tuple(r) for r in conn.execute(text(sql))]


def test_empty_database(engine: Engine) -> None:
    migrate.upgrade(engine)
    assert version(engine) == ["core0004"]
    assert set(inspect(engine).get_table_names()) >= NEW_TABLES
    columns = {c["name"] for c in inspect(engine).get_columns("core_users")}
    assert {"display_name", "role"} <= columns
    assert rows(engine, "SELECT * FROM core_spaces") == []


def test_one_user_becomes_owner_with_a_private_space(engine: Engine) -> None:
    add_users(engine, "kira")
    migrate.upgrade(engine)
    assert rows(engine, "SELECT username, role, display_name FROM core_users") == [
        ("kira", "owner", None)
    ]
    assert rows(engine, "SELECT id, kind, name, owner_user_id, archived_at FROM core_spaces") == [
        (1, "personal", "", 1, None)
    ]
    assert rows(engine, "SELECT space_id, user_id, role, status FROM core_space_members") == [
        (1, 1, "manager", "active")
    ]


def test_several_users_without_hub_owner_refuse_and_change_nothing(engine: Engine) -> None:
    add_users(engine, "ann", "ben")
    with pytest.raises(RuntimeError, match=r"Several users exist\. Set HUB_OWNER"):
        migrate.upgrade(engine)
    assert version(engine) == ["core0002"]
    assert not NEW_TABLES & set(inspect(engine).get_table_names())
    columns = {c["name"] for c in inspect(engine).get_columns("core_users")}
    assert "role" not in columns


def test_several_users_with_hub_owner(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    add_users(engine, "ann", "ben", "cat")
    monkeypatch.setenv("HUB_OWNER", "ben")
    migrate.upgrade(engine)
    assert rows(engine, "SELECT username, role FROM core_users ORDER BY id") == [
        ("ann", "adult"),
        ("ben", "owner"),
        ("cat", "adult"),
    ]
    assert rows(engine, "SELECT owner_user_id, kind FROM core_spaces ORDER BY id") == [
        (1, "personal"),
        (2, "personal"),
        (3, "personal"),
    ]
    assert rows(engine, "SELECT count(*) FROM core_space_members WHERE status = 'active'") == [(3,)]


def test_wrong_hub_owner_refuses(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    add_users(engine, "ann")
    monkeypatch.setenv("HUB_OWNER", "nobody")
    with pytest.raises(RuntimeError, match="HUB_OWNER names no user"):
        migrate.upgrade(engine)
    assert version(engine) == ["core0002"]


def test_hub_owner_on_an_empty_database_refuses(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HUB_OWNER", "kira")
    with pytest.raises(RuntimeError, match="HUB_OWNER names no user"):
        migrate.upgrade(engine)


def test_only_one_owner_is_possible(engine: Engine) -> None:
    add_users(engine, "kira")
    migrate.upgrade(engine)
    add_users(engine, "other")
    with pytest.raises(Exception, match="UNIQUE"), engine.begin() as conn:
        conn.execute(text("UPDATE core_users SET role = 'owner' WHERE username = 'other'"))


SNAPSHOT = {
    "users": "SELECT id, username, password_hash, is_active, created_at FROM core_users",
    "sessions": "SELECT id, token_hash, user_id, created_at, expires_at FROM core_sessions",
    "layouts": "SELECT user_id, widgets, updated_at FROM core_home_layouts",
}


def snapshot(engine: Engine) -> dict[str, list[tuple[object, ...]]]:
    return {name: rows(engine, sql + " ORDER BY 1") for name, sql in SNAPSHOT.items()}


def test_upgrade_downgrade_upgrade_keeps_users_sessions_and_layouts(engine: Engine) -> None:
    add_users(engine, "kira")
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO core_sessions (token_hash, user_id, created_at, expires_at) "
                "VALUES (:h, 1, '2026-01-01 00:00:00', '2099-01-01 00:00:00')"
            ),
            {"h": "a" * 64},
        )
        conn.execute(
            text(
                "INSERT INTO core_home_layouts (user_id, widgets, updated_at) "
                """VALUES (1, '[{"id": "budget:summary"}]', '2026-01-01 00:00:00')"""
            )
        )
    before = snapshot(engine)
    migrate.upgrade(engine)
    assert snapshot(engine) == before
    migrate.downgrade(engine, {}, "core@core0002")
    assert version(engine) == ["core0002"]
    assert snapshot(engine) == before
    assert not NEW_TABLES & set(inspect(engine).get_table_names())
    assert "role" not in {c["name"] for c in inspect(engine).get_columns("core_users")}
    assert rows(engine, "PRAGMA foreign_key_check") == []
    migrate.upgrade(engine)
    assert version(engine) == ["core0004"]
    assert snapshot(engine) == before
    assert rows(engine, "SELECT role FROM core_users") == [("owner",)]
    with engine.connect() as conn:
        assert conn.exec_driver_sql("PRAGMA foreign_keys").scalar() == 1
