from pathlib import Path

from sqlalchemy import inspect, text

from homehub import migrate
from homehub.core.db import make_engine
from tests.conftest import make_settings
from tests.fake_module import MIGRATIONS


def test_core_migrations_apply_to_empty_sqlite(tmp_path: Path) -> None:
    engine = make_engine(make_settings(tmp_path))
    migrate.upgrade(engine)
    tables = set(inspect(engine).get_table_names())
    assert {"core_users", "core_sessions", "alembic_version"} <= tables
    with engine.connect() as conn:
        assert conn.execute(text("PRAGMA journal_mode")).scalar() == "wal"
        versions = conn.execute(text("SELECT version_num FROM alembic_version")).scalars().all()
    assert versions == ["core0004"]


def test_migrations_are_idempotent(tmp_path: Path) -> None:
    engine = make_engine(make_settings(tmp_path))
    migrate.upgrade(engine)
    migrate.upgrade(engine)


def test_module_branch_migrates_independently(tmp_path: Path) -> None:
    engine = make_engine(make_settings(tmp_path))
    migrate.upgrade(engine, {"fake": MIGRATIONS})
    assert "fake_items" in inspect(engine).get_table_names()
    with engine.connect() as conn:
        versions = conn.execute(text("SELECT version_num FROM alembic_version")).scalars().all()
    assert sorted(versions) == ["core0004", "fake0001"]
