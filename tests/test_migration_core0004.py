"""Migration ``core0004``: people and spaces never get an id that was used before."""

from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import Engine, text

from homehub import migrate
from homehub.core.db import make_engine
from tests.conftest import make_settings

TABLES = ("core_users", "core_spaces")
ROWS = {
    "users": "SELECT id, username, password_hash, is_active, created_at, display_name, role "
    "FROM core_users",
    "spaces": "SELECT id, kind, name, owner_user_id, created_at, archived_at FROM core_spaces",
    "members": "SELECT space_id, user_id, role, status FROM core_space_members",
    "sessions": "SELECT id, user_id FROM core_sessions",
}


@pytest.fixture
def engine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Engine:
    monkeypatch.delenv("HUB_OWNER", raising=False)
    engine = make_engine(make_settings(tmp_path))
    command.upgrade(migrate.make_config(engine, {}), "core0003")
    return engine


def run(engine: Engine, sql: str) -> list[tuple[object, ...]]:
    with engine.begin() as conn:
        result = conn.execute(text(sql))
        return [tuple(r) for r in result] if result.returns_rows else []


def schema(engine: Engine, name: str) -> str:
    (sql,) = run(engine, f"SELECT sql FROM sqlite_master WHERE name = '{name}'")[0]  # noqa: S608
    return str(sql)


def snapshot(engine: Engine) -> dict[str, list[tuple[object, ...]]]:
    return {name: run(engine, sql + " ORDER BY 1, 2") for name, sql in ROWS.items()}


def household(engine: Engine) -> None:
    """An owner, two adults, a shared space, a session; then the newest person and space go,
    as ``purge`` leaves it."""
    for sql in (
        "INSERT INTO core_users (username, password_hash, is_active, created_at, role) VALUES "
        "('kira', 'x', 1, '2026-01-01 00:00:00', 'owner'), "
        "('ana', 'x', 1, '2026-01-02 00:00:00', 'adult'), "
        "('bo', 'x', 0, '2026-01-03 00:00:00', 'adult'), "
        "('gone', 'x', 0, '2026-01-04 00:00:00', 'adult')",
        "INSERT INTO core_spaces (kind, name, owner_user_id, created_at) VALUES "
        "('personal', '', 1, '2026-01-01 00:00:00'), "
        "('personal', '', 2, '2026-01-02 00:00:00'), "
        "('personal', '', 3, '2026-01-03 00:00:00'), "
        "('shared', 'Home', NULL, '2026-01-05 00:00:00'), "
        "('shared', 'Gone', NULL, '2026-01-06 00:00:00')",
        "INSERT INTO core_space_members (space_id, user_id, role, status, created_at) VALUES "
        "(1, 1, 'manager', 'active', '2026-01-01 00:00:00'), "
        "(4, 2, 'manager', 'active', '2026-01-05 00:00:00'), "
        "(4, 1, 'editor', 'invited', '2026-01-05 00:00:00')",
        "INSERT INTO core_sessions (token_hash, user_id, created_at, expires_at) VALUES "
        "('" + "a" * 64 + "', 2, '2026-01-02 00:00:00', '2099-01-01 00:00:00')",
        "DELETE FROM core_spaces WHERE id = 5",
        "DELETE FROM core_users WHERE id = 4",
    ):
        run(engine, sql)


def test_upgrade_keeps_every_row_index_and_key(engine: Engine) -> None:
    household(engine)
    before = snapshot(engine)
    migrate.upgrade(engine)

    assert snapshot(engine) == before
    for table in TABLES:
        assert "AUTOINCREMENT" in schema(engine, table)
    assert "WHERE role = 'owner'" in schema(engine, "uq_core_users_owner")
    assert "WHERE kind = 'personal'" in schema(engine, "uq_core_spaces_personal")
    assert "UNIQUE INDEX" in schema(engine, "ix_core_users_username")
    assert "ON DELETE CASCADE" in schema(engine, "core_spaces")
    assert run(engine, "PRAGMA foreign_key_check") == []
    with engine.connect() as conn:
        assert conn.exec_driver_sql("PRAGMA foreign_keys").scalar() == 1


def test_after_the_upgrade_a_deleted_id_is_never_given_again(engine: Engine) -> None:
    household(engine)
    migrate.upgrade(engine)
    run(engine, "DELETE FROM core_users WHERE id = 3")  # the newest left now
    run(
        engine,
        "INSERT INTO core_users (username, password_hash, is_active, created_at) "
        "VALUES ('cleo', 'x', 1, '2026-02-01 00:00:00')",
    )
    run(engine, "DELETE FROM core_spaces WHERE id = 4")
    run(engine, "INSERT INTO core_spaces (kind, name, created_at) VALUES ('shared', 'New', '2026')")
    assert run(engine, "SELECT id FROM core_users WHERE username = 'cleo'") == [(4,)]
    assert run(engine, "SELECT id FROM core_spaces WHERE name = 'New'") == [(5,)]


def test_the_rules_of_the_tables_still_hold(engine: Engine) -> None:
    household(engine)
    migrate.upgrade(engine)
    with pytest.raises(Exception, match="UNIQUE"):
        run(engine, "UPDATE core_users SET role = 'owner' WHERE username = 'ana'")
    with pytest.raises(Exception, match="UNIQUE"):
        run(
            engine,
            "INSERT INTO core_spaces (kind, name, owner_user_id, created_at) "
            "VALUES ('personal', '', 1, '2026')",
        )
    with pytest.raises(Exception, match="UNIQUE"):
        run(
            engine,
            "INSERT INTO core_users (username, password_hash, is_active, created_at) "
            "VALUES ('ana', 'x', 1, '2026')",
        )
    run(engine, "DELETE FROM core_users WHERE id = 2")  # cascades still work after the rebuild
    assert run(engine, "SELECT count(*) FROM core_sessions") == [(0,)]
    assert run(engine, "SELECT count(*) FROM core_spaces WHERE owner_user_id = 2") == [(0,)]


def test_downgrade_and_upgrade_again(engine: Engine) -> None:
    household(engine)
    before = snapshot(engine)
    migrate.upgrade(engine)
    migrate.downgrade(engine, {}, "core@core0003")
    assert snapshot(engine) == before
    for table in TABLES:
        assert "AUTOINCREMENT" not in schema(engine, table)
    assert "WHERE role = 'owner'" in schema(engine, "uq_core_users_owner")
    assert run(engine, "PRAGMA foreign_key_check") == []
    migrate.upgrade(engine)
    assert snapshot(engine) == before
    assert all("AUTOINCREMENT" in schema(engine, table) for table in TABLES)
