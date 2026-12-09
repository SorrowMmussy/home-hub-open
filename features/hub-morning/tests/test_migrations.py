"""``morning0002``: every existing row goes to the owner's private space, and back again.

``morning0003`` only adds ``morning_day.did_it``: old rows, columns and checks stay as they are.
"""

from collections.abc import Iterator
from datetime import date
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from homehub import migrate
from homehub.core.db import make_engine, make_session_factory
from homehub.core.migration_helpers import NO_OWNER
from homehub.core.models import User
from homehub.core.scope import scoped_session
from homehub.core.spaces import ensure_personal_space
from sqlalchemy import Engine

from homehub_morning import MIGRATIONS
from homehub_morning.models import Day, MorningSettings
from tests.conftest import make_settings

MODULES = {"morning": MIGRATIONS}
TABLES = ["morning_settings", "morning_day", "morning_item", "morning_mit"]
OLD_ROWS = [
    "INSERT INTO morning_settings VALUES(1,'Europe/Vilnius','07:00','09:00','17:30','morning',"
    "'09:00','11:30',4.0,10,'08:30','21:00','deep,admin',1,1,0,1,1,'2026-11-01 08:00:00')",
    "INSERT INTO morning_day(date,mode,step,mood,good_thing,lesson) VALUES"
    " ('2026-11-20','full','done',4,'a walk','sleep earlier'),"
    " ('2026-11-21','short',NULL,NULL,NULL,NULL)",
    "INSERT INTO morning_item(id,title,tag,state,source,created_at,updated_at) VALUES"
    " (1,'Report','deep','done','dump','2026-11-20','2026-11-20'),"
    " (2,'Bank','admin','leftover','quick','2026-11-20','2026-11-21')",
    "INSERT INTO morning_mit(id,date,item_id,rank,estimate_min,outcome,actual_min,created_at)"
    " VALUES (1,'2026-11-20',1,1,45,'done',60,'2026-11-20'),"
    " (2,'2026-11-20',2,2,30,'missed',NULL,'2026-11-20')",
]


@pytest.fixture
def engine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Engine]:
    monkeypatch.delenv("HUB_OWNER", raising=False)
    engine = make_engine(make_settings(tmp_path))
    yield engine
    engine.dispose()


def at_0001(engine: Engine, *, users: list[str]) -> None:
    """The Hub as it was before families: core0002, morning0001, the rows above."""
    config = migrate.make_config(engine, MODULES)
    command.upgrade(config, "core0002")
    command.upgrade(config, "morning0001")
    with engine.begin() as conn:
        for name in users:
            conn.execute(
                sa.text(
                    "INSERT INTO core_users(username,password_hash,is_active,created_at)"
                    " VALUES(:n,'x',1,'2026-01-01')"
                ),
                {"n": name},
            )
        for statement in OLD_ROWS:
            conn.execute(sa.text(statement))


def rows(
    engine: Engine, table: str, *, without: frozenset[str] = frozenset()
) -> list[tuple[object, ...]]:
    with engine.connect() as conn:
        names = [c["name"] for c in sa.inspect(conn).get_columns(table) if c["name"] not in without]
        cols = ", ".join(names)
        return [tuple(r) for r in conn.execute(sa.text(f"SELECT {cols} FROM {table}"))]  # noqa: S608


def old_rows(engine: Engine) -> dict[str, list[tuple[object, ...]]]:
    """Every row as the old ritual wrote it: without its space (settings without its id = 1 key)
    and without the one column the simple flow added."""
    keys = frozenset({"id", "space_id"})
    return {
        t: sorted(
            rows(
                engine,
                t,
                without=keys if t == "morning_settings" else frozenset({"space_id", "did_it"}),
            ),
            key=repr,
        )
        for t in TABLES
    }


def owner_space(engine: Engine) -> int:
    with engine.connect() as conn:
        return int(
            conn.execute(
                sa.text(
                    "SELECT s.id FROM core_spaces s JOIN core_users u ON u.id = s.owner_user_id"
                    " WHERE u.role = 'owner' AND s.kind = 'personal'"
                )
            ).scalar_one()
        )


def space_ids(engine: Engine) -> dict[str, set[int]]:
    with engine.connect() as conn:
        return {
            t: set(conn.execute(sa.text(f"SELECT DISTINCT space_id FROM {t}")).scalars())  # noqa: S608
            for t in TABLES
        }


def checks(engine: Engine) -> list[str]:
    with engine.connect() as conn:
        sql = conn.execute(
            sa.text("SELECT sql FROM sqlite_master WHERE type='table' AND name LIKE 'morning_%'")
        ).scalars()
        return sorted(part.split(")")[0] for s in sql for part in s.split("CHECK (")[1:])


def test_fresh_database(engine: Engine) -> None:
    migrate.upgrade(engine, MODULES)
    inspector = sa.inspect(engine)
    for table in TABLES:
        assert "space_id" in {c["name"] for c in inspector.get_columns(table)}, table
        fks = inspector.get_foreign_keys(table)
        assert any(fk["referred_table"] == "core_spaces" for fk in fks), table
    assert inspector.get_pk_constraint("morning_settings")["constrained_columns"] == ["space_id"]
    assert inspector.get_pk_constraint("morning_day")["constrained_columns"] == ["space_id", "date"]
    assert "id" not in {c["name"] for c in inspector.get_columns("morning_settings")}
    for table in ("morning_item", "morning_mit"):
        assert f"ix_{table}_space_id" in {i["name"] for i in inspector.get_indexes(table)}
    assert {u["column_names"][0] for u in inspector.get_unique_constraints("morning_mit")} == {
        "date"
    }


def test_owner_keeps_every_row_in_their_space(engine: Engine) -> None:
    at_0001(engine, users=["kira"])
    before, checks_before = old_rows(engine), checks(engine)
    migrate.upgrade(engine, MODULES)
    assert old_rows(engine) == before
    space = owner_space(engine)
    assert space_ids(engine) == {t: {space} for t in TABLES}
    # Every check of morning0001 is still there, minus the one on the old settings key.
    assert checks(engine) == sorted(c for c in checks_before if c != "id = 1")
    # The owner's settings are untouched: nudges stay on.
    with make_session_factory(engine)() as lookup:
        owner = lookup.scalars(sa.select(User).where(User.username == "kira")).one()
        assert owner.role == "owner"
    with scoped_session(make_session_factory(engine), space, can_write=False) as db:
        settings = db.get(MorningSettings, space)
        assert settings is not None
        assert (settings.nudge_morning, settings.nudge_evening, settings.tags) == (
            "08:30",
            "21:00",
            "deep,admin",
        )
        assert db.get(Day, (space, date(2026, 11, 20))) is not None


def test_rows_without_an_owner_refuse(engine: Engine) -> None:
    at_0001(engine, users=[])
    with pytest.raises(RuntimeError, match="no owner"):
        migrate.upgrade(engine, MODULES)
    assert NO_OWNER.startswith("Rows exist but the Hub has no owner")
    with engine.connect() as conn:  # nothing half-done: the old shape and rows are all there
        assert "space_id" not in {c["name"] for c in sa.inspect(conn).get_columns("morning_day")}
        assert conn.execute(sa.text("SELECT COUNT(*) FROM morning_mit")).scalar_one() == 2


def test_up_down_up_keeps_rows(engine: Engine) -> None:
    at_0001(engine, users=["kira"])
    before, checks_before = old_rows(engine), checks(engine)
    migrate.upgrade(engine, MODULES)
    migrate.downgrade(engine, MODULES, "morning0001")
    assert old_rows(engine) == before
    assert checks(engine) == checks_before
    with engine.connect() as conn:
        assert conn.execute(sa.text("SELECT id FROM morning_settings")).scalars().all() == [1]
        assert "space_id" not in {c["name"] for c in sa.inspect(conn).get_columns("morning_mit")}
    migrate.upgrade(engine, MODULES)
    assert old_rows(engine) == before
    assert space_ids(engine) == {t: {owner_space(engine)} for t in TABLES}


def test_empty_tables_up_and_down(engine: Engine) -> None:
    migrate.upgrade(engine, MODULES)  # no users at all: nothing to place, nothing refused
    migrate.downgrade(engine, MODULES, "morning0001")
    migrate.upgrade(engine, MODULES)
    assert all(not rows(engine, t) for t in TABLES)


def two_people(engine: Engine) -> tuple[int, int]:
    """After the upgrade: the owner's rows, plus a second person with settings and the same day."""
    at_0001(engine, users=["kira"])
    migrate.upgrade(engine, MODULES)
    factory = make_session_factory(engine)
    with factory() as lookup:
        ann = User(username="ann", password_hash="x", role="adult")
        lookup.add(ann)
        lookup.flush()
        ann_space = ensure_personal_space(lookup, ann).id
    with scoped_session(factory, ann_space) as db:
        db.add(MorningSettings())
        db.add(Day(date=date(2026, 11, 20), mode="full", good_thing="ann's day"))
        db.commit()
    return owner_space(engine), ann_space


def test_two_people_have_their_own_settings_and_the_same_date(engine: Engine) -> None:
    owner, ann = two_people(engine)
    factory = make_session_factory(engine)
    for space, good in ((owner, "a walk"), (ann, "ann's day")):
        with scoped_session(factory, space, can_write=False) as db:
            day = db.get(Day, (space, date(2026, 11, 20)))
            assert day is not None and day.good_thing == good
            assert db.scalar(sa.select(sa.func.count()).select_from(MorningSettings)) == 1
    with scoped_session(factory, ann, can_write=False) as db:
        settings = db.get(MorningSettings, ann)
        assert settings is not None
        assert (settings.nudge_morning, settings.nudge_evening) == (None, None)


def test_downgrade_refuses_two_peoples_rows(engine: Engine) -> None:
    two_people(engine)
    with pytest.raises(RuntimeError, match="more than one person"):
        migrate.downgrade(engine, MODULES, "morning0001")
    assert len(rows(engine, "morning_settings")) == 2  # nothing changed


# ------------------------------------------------------------------------- morning0003


def columns(engine: Engine, table: str) -> set[str]:
    with engine.connect() as conn:
        return {c["name"] for c in sa.inspect(conn).get_columns(table)}


def test_0003_only_adds_the_evening_answer(engine: Engine) -> None:
    at_0001(engine, users=["kira"])
    config = migrate.make_config(engine, MODULES)
    command.upgrade(config, "core@head")
    command.upgrade(config, "morning0002")
    before = {t: columns(engine, t) for t in TABLES}
    rows_before, checks_before = old_rows(engine), checks(engine)
    command.upgrade(config, "morning0003")
    after = {t: columns(engine, t) for t in TABLES}
    assert after == before | {"morning_day": before["morning_day"] | {"did_it"}}
    assert old_rows(engine) == rows_before  # nothing rewritten, nothing dropped
    assert checks(engine) == checks_before
    with engine.connect() as conn:
        assert conn.execute(sa.text("SELECT DISTINCT did_it FROM morning_day")).scalars().all() == [
            None
        ]


def test_0003_down_and_up_keeps_old_rows(engine: Engine) -> None:
    at_0001(engine, users=["kira"])
    migrate.upgrade(engine, MODULES)
    space = owner_space(engine)
    with scoped_session(make_session_factory(engine), space) as db:
        day = db.get(Day, (space, date(2026, 11, 20)))
        assert day is not None
        day.did_it = "partly"
        db.commit()
    before = old_rows(engine)
    migrate.downgrade(engine, MODULES, "morning0002")
    assert "did_it" not in columns(engine, "morning_day")
    assert old_rows(engine) == before
    migrate.upgrade(engine, MODULES)
    assert old_rows(engine) == before
    with scoped_session(make_session_factory(engine), space, can_write=False) as db:
        day = db.get(Day, (space, date(2026, 11, 20)))
        assert day is not None and (day.did_it, day.good_thing) == (None, "a walk")
