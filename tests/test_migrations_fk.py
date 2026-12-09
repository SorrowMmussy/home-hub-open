"""SQLite migrations run with foreign keys off and check them at the end (``migrations/env.py``)."""

from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import Engine, text

from homehub import migrate
from homehub.core.db import make_engine
from tests.conftest import make_settings

FOLDER = Path(__file__).parent / "fk_migrations"
REBUILD, BROKEN, LATER = FOLDER / "rebuild", FOLDER / "broken", FOLDER / "later"


@pytest.fixture
def engine(tmp_path: Path) -> Engine:
    return make_engine(make_settings(tmp_path))


def scalar(engine: Engine, sql: str) -> object:
    with engine.connect() as conn:
        return conn.exec_driver_sql(sql).scalar()


def test_batch_rebuild_of_a_parent_keeps_every_child(engine: Engine) -> None:
    migrate.upgrade(engine)
    config = migrate.make_config(engine, {"fkr": REBUILD})
    command.upgrade(config, "fkr0001")
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO fkr_parent (id, name) VALUES (1, 'a'), (2, 'b')"))
        conn.execute(text("INSERT INTO fkr_child_cascade (parent_id) VALUES (1), (1), (2)"))
        conn.execute(text("INSERT INTO fkr_child_plain (parent_id) VALUES (1), (2)"))
    migrate.upgrade(engine, {"fkr": REBUILD})
    assert scalar(engine, "SELECT count(*) FROM fkr_child_cascade") == 3
    assert scalar(engine, "SELECT count(*) FROM fkr_child_plain") == 2
    assert scalar(engine, "SELECT sum(space_id) FROM fkr_parent") == 2
    with engine.connect() as conn:
        assert conn.exec_driver_sql("PRAGMA foreign_key_check").fetchall() == []
    # The children still point at the rebuilt parent: a cascade works afterwards.
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM fkr_child_plain WHERE parent_id = 1"))
        conn.execute(text("DELETE FROM fkr_parent WHERE id = 1"))
    assert scalar(engine, "SELECT count(*) FROM fkr_child_cascade") == 1
    migrate.downgrade(engine, {"fkr": REBUILD}, "fkr@fkr0001")
    assert scalar(engine, "SELECT count(*) FROM fkr_child_cascade") == 1


def test_a_dangling_reference_fails_the_migration(engine: Engine) -> None:
    migrate.upgrade(engine)
    with pytest.raises(RuntimeError, match=r"migration left 1 broken foreign keys") as exc:
        migrate.upgrade(engine, {"fkb": BROKEN})
    assert "fkb_child" in str(exc.value)
    assert "row-secret-xyz" not in str(exc.value)
    assert "999" not in str(exc.value)
    with engine.connect() as conn:
        tables = {r[0] for r in conn.exec_driver_sql("SELECT name FROM sqlite_master")}
        versions = set(conn.exec_driver_sql("SELECT version_num FROM alembic_version").scalars())
    assert "fkb_child" not in tables  # rolled back
    assert versions == {"core0004"}


def test_an_old_violation_does_not_block_later_migrations(engine: Engine) -> None:
    migrate.upgrade(engine)
    with engine.connect() as conn:
        conn.exec_driver_sql("PRAGMA foreign_keys=OFF")
        conn.commit()
        conn.exec_driver_sql(
            "INSERT INTO core_sessions (token_hash, user_id, created_at, expires_at) "
            "VALUES ('h', 42, '2026-01-01', '2026-01-02')"
        )
        conn.commit()
        conn.exec_driver_sql("PRAGMA foreign_keys=ON")
        conn.commit()
    migrate.upgrade(engine, {"fkl": LATER})
    assert scalar(engine, "SELECT count(*) FROM fkl_items") == 0


def test_foreign_keys_are_back_on_after_a_run(engine: Engine) -> None:
    migrate.upgrade(engine, {"fkr": REBUILD})
    for _ in range(3):
        assert scalar(engine, "PRAGMA foreign_keys") == 1
    with pytest.raises(RuntimeError):
        migrate.upgrade(engine, {"fkr": REBUILD, "fkb": BROKEN})
    assert scalar(engine, "PRAGMA foreign_keys") == 1
