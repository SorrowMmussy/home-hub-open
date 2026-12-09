"""Migration fitness0003 (members, audit) keeps every existing row and schema."""

from datetime import datetime
from pathlib import Path

import pytest
from alembic import command
from homehub import migrate
from homehub.core.db import make_engine, make_session_factory
from homehub.core.models import User
from homehub.core.security import hash_password
from sqlalchemy import Engine, inspect, select, text

from homehub_fitness import MIGRATIONS
from homehub_fitness.models import Member, Weight
from homehub_fitness.services import members
from tests.conftest import PASSWORD, TODAY, make_settings
from tests.members_data import (
    ADDED_COLUMNS,
    NEW_TABLES,
    add_importer_price,
    columns,
    dump,
    fill_member,
    schema,
)

WORKOUTS = "fitness_workouts"  # it gains ``rpe`` (fitness0012): compared column by column

LOCATIONS = {"fitness": MIGRATIONS}
TODAY_NOON = datetime(2026, 11, 30, 12)


def _engine_at_fitness0002(tmp_path: Path) -> Engine:
    engine = make_engine(make_settings(tmp_path))
    migrate.upgrade(engine, LOCATIONS)
    command.downgrade(migrate.make_config(engine, LOCATIONS), "fitness0002")
    assert not NEW_TABLES & set(inspect(engine).get_table_names())
    return engine


def _core_users(engine: Engine, *names: str) -> None:
    with make_session_factory(engine)() as db:
        db.add_all(User(username=n, password_hash=hash_password(PASSWORD)) for n in names)
        db.commit()


def test_migration_keeps_every_existing_row(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HUB_FITNESS_PLAN_ITERATIONS", "30")
    engine = _engine_at_fitness0002(tmp_path)
    _core_users(engine, "alice", "bob")
    with make_session_factory(engine)() as db:
        fill_member(db, 1, TODAY, audit=False)
        fill_member(db, 2, TODAY, audit=False)
        add_importer_price(db, TODAY)
    rows_before, schema_before = dump(engine), schema(engine)
    workout_columns = columns(engine, WORKOUTS)
    empty = [t for t, rows in rows_before.items() if t.startswith("fitness_") and not rows]
    assert not empty, f"seed every fitness table: {empty}"

    migrate.upgrade(engine, LOCATIONS)

    assert dump(engine, skip=NEW_TABLES, skip_columns=ADDED_COLUMNS) == rows_before
    assert schema(engine, skip=NEW_TABLES | {WORKOUTS}) == [
        r for r in schema_before if r[2] != WORKOUTS
    ]
    assert columns(engine, WORKOUTS) == [*workout_columns, "rpe"]
    with engine.connect() as conn:
        answered = text("SELECT count(*) FROM fitness_workouts WHERE rpe IS NOT NULL")
        assert conn.execute(answered).scalar() == 0  # no row was rewritten
    with make_session_factory(engine)() as db:
        rows = db.scalars(select(Member).order_by(Member.id)).all()
        assert [(m.id, m.core_user_id, m.role, m.status) for m in rows] == [
            (1, 1, "member", "active"),
            (2, 2, "member", "active"),
        ]  # the importer's NULL user_id makes no member
        assert all(m.tg_user_id is None and not any(m.settings.values()) for m in rows)
        assert members.for_core_user(db, 1, rows[0].created_at).id == 1  # found, not made
    engine.dispose()


def test_downgrade_drops_only_the_new_tables(tmp_path: Path) -> None:
    engine = make_engine(make_settings(tmp_path))
    migrate.upgrade(engine, LOCATIONS)
    _core_users(engine, "alice")
    with make_session_factory(engine)() as db:
        member = members.for_core_user(db, 1, TODAY_NOON)
        db.add(Weight(user_id=member.id, date=TODAY, kg=80))
        members.audit(db, "owner_set", TODAY_NOON, subject_id=member.id)
        db.commit()
    tables = set(inspect(engine).get_table_names())
    rows = dump(engine, skip=NEW_TABLES, skip_columns=ADDED_COLUMNS)
    kept_schema = schema(engine, skip=NEW_TABLES | {WORKOUTS})

    command.downgrade(migrate.make_config(engine, LOCATIONS), "fitness0002")

    assert set(inspect(engine).get_table_names()) == tables - NEW_TABLES
    assert dump(engine) == rows
    assert schema(engine, skip={WORKOUTS}) == kept_schema
    assert "rpe" not in columns(engine, WORKOUTS)
    migrate.upgrade(engine, LOCATIONS)  # and up again: the backfill finds the weigh-in's member
    with make_session_factory(engine)() as db:
        assert [m.id for m in db.scalars(select(Member))] == [1]
    engine.dispose()
