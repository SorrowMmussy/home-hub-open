"""The module against the real core: entry point, registration, migrations, routes, CLI."""

from datetime import date
from importlib.metadata import entry_points
from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from fastapi import FastAPI
from fastapi.testclient import TestClient
from homehub import migrate
from homehub.app import create_app
from homehub.core.db import make_engine, make_session_factory
from homehub.modules import ModuleContext
from sqlalchemy import Engine, inspect, text
from sqlalchemy.orm import Session

from homehub_fitness import MIGRATIONS, register
from homehub_fitness.config import FitnessConfig
from homehub_fitness.models import TABLES, Base
from tests.conftest import NETWORK_CALLS, PASSWORD, USERNAME, make_settings, prepare_database

EXPECTED_TABLES = {
    "fitness_profiles",
    "fitness_targets",
    "fitness_meal_plans",
    "fitness_meal_entries",
    "fitness_meal_logs",
    "fitness_weights",
    "fitness_prices",
    "fitness_week_prefs",
    "fitness_availability",
    "fitness_shopping_states",
    "fitness_programs",
    "fitness_program_days",
    "fitness_program_slots",
    "fitness_workouts",
    "fitness_workout_exercises",
    "fitness_workout_sets",
    "fitness_exercise_prefs",
    "fitness_suggestions",
    "fitness_members",
    "fitness_audit",
    "fitness_bot_chats",
    "fitness_bot_state",
    "fitness_bot_link_codes",
    "fitness_bot_outbox",
    "fitness_bot_dialogs",
    "fitness_bot_actions",
    "fitness_journal",
    "fitness_photos",
    "fitness_member_aliases",
    "fitness_bot_posts",
    "fitness_exercise_swaps",
    "fitness_media_status",
    "fitness_bot_files",
    "fitness_notify",
    "fitness_previews",
    "fitness_emails",
    "fitness_device_activities",
    "fitness_device_days",
}

# Every route (method, path under /api/fitness).
ROUTES = {
    ("GET", "/profile"),
    ("POST", "/setup"),
    ("PUT", "/profile"),
    ("POST", "/profile/preview"),
    ("GET", "/targets"),
    ("GET", "/targets/history"),
    ("GET", "/today"),
    ("PUT", "/logs/{day}/{slot}"),
    ("DELETE", "/logs/{day}/{slot}"),
    ("POST", "/logs/{day}/extras"),
    ("DELETE", "/logs/{day}/extras/{log_id}"),
    ("GET", "/weights"),
    ("PUT", "/weights/{day}"),
    ("DELETE", "/weights/{day}"),
    ("GET", "/catalog/meta"),
    ("GET", "/catalog/ingredients"),
    ("GET", "/recipes"),
    ("GET", "/recipes/{recipe_id}"),
    ("GET", "/exercises"),
    ("GET", "/exercises/{exercise_id}"),
    ("PUT", "/exercises/{exercise_id}/prefs"),
    ("GET", "/exercises/{exercise_id}/history"),
    ("GET", "/plans/{week}"),
    ("POST", "/plans/{week}/generate"),
    ("POST", "/plans/{week}/undo"),
    ("PATCH", "/plans/{week}/entries/{day}/{slot}"),
    ("GET", "/plans/{week}/entries/{day}/{slot}/alternatives"),
    ("GET", "/shopping/{week}"),
    ("PUT", "/shopping/{week}/items/{ingredient_id}"),
    ("DELETE", "/shopping/{week}/items"),
    ("PUT", "/shopping/{week}/prefs"),
    ("GET", "/prices"),
    ("PUT", "/prices/{ingredient_id}"),
    ("DELETE", "/prices/{ingredient_id}"),
    ("GET", "/prices/{ingredient_id}/resolved"),
    ("PUT", "/availability/{ingredient_id}/{shop_id}"),
    ("DELETE", "/availability/{ingredient_id}/{shop_id}"),
    ("GET", "/program"),
    ("POST", "/program/generate"),
    ("PATCH", "/program/slots/{slot_id}"),
    ("GET", "/program/slots/{slot_id}/alternatives"),
    ("POST", "/program/slots/{slot_id}/swap"),
    ("GET", "/exercise-swaps"),
    ("DELETE", "/exercise-swaps/{exercise_id}"),
    ("GET", "/workouts/plan"),
    ("GET", "/workouts/preview"),
    ("GET", "/notify"),
    ("PUT", "/notify"),
    ("GET", "/workouts/week"),
    ("POST", "/workouts"),
    ("GET", "/workouts/{workout_id}"),
    ("PATCH", "/workouts/{workout_id}/exercises/{we_id}"),
    ("PUT", "/workouts/{workout_id}/sets/{client_id}"),
    ("DELETE", "/workouts/{workout_id}/sets/{client_id}"),
    ("POST", "/workouts/{workout_id}/exercises"),
    ("POST", "/workouts/{workout_id}/exercises/{we_id}/swap"),
    ("GET", "/workouts/{workout_id}/exercises/{we_id}/alternatives"),
    ("DELETE", "/workouts/{workout_id}/exercises/{we_id}"),
    ("POST", "/workouts/{workout_id}/finish"),
    ("GET", "/workouts"),
    ("GET", "/progress"),
    ("GET", "/suggestions"),
    ("POST", "/suggestions/{sid}/apply"),
    ("POST", "/suggestions/{sid}/dismiss"),
    ("GET", "/export"),
    ("GET", "/group"),
    ("GET", "/group/me"),
    ("POST", "/group/link-code"),
    ("POST", "/group/members/{member_id}/approve"),
    ("POST", "/group/members/{member_id}/decline"),
    ("POST", "/group/members/{member_id}/remove"),
    ("PUT", "/group/chats/{chat_id}"),
    ("GET", "/agent/bot"),
    ("GET", "/devices/watch"),
    ("PUT", "/devices/watch"),
    ("POST", "/devices/activities"),
    ("GET", "/devices/activities"),
    ("DELETE", "/devices/activities"),
    ("GET", "/devices/activities/{activity_id}"),
    ("POST", "/devices/activities/{activity_id}/match"),
    ("DELETE", "/devices/activities/{activity_id}"),
}


def versions(engine: Engine) -> list[str]:
    with engine.connect() as conn:
        return sorted(conn.execute(text("SELECT version_num FROM alembic_version")).scalars())


def test_entry_point_is_declared_for_the_core() -> None:
    (ep,) = (e for e in entry_points(group="homehub.modules") if e.name == "fitness")
    assert ep.value == "homehub_fitness:register"
    assert ep.load() is register


def test_register_mounts_every_route_and_returns_the_migrations(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    app = FastAPI()
    engine = make_engine(settings)
    ctx = ModuleContext(settings, engine, make_session_factory(engine))
    assert register(app, ctx) == MIGRATIONS
    assert (MIGRATIONS / "fitness0001_tables.py").is_file()
    paths = app.openapi()["paths"]
    have = {
        (method.upper(), path.removeprefix("/api/fitness"))
        for path, ops in paths.items()
        for method in ops
    }
    assert have >= ROUTES, sorted(ROUTES - have)
    assert all(p.startswith("/api/fitness/") for p in paths)
    assert app.state.fitness_catalog.meta.catalog_version
    assert callable(app.state.fitness_clock)
    engine.dispose()


def test_a_broken_catalog_makes_the_core_skip_the_module(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "empty").mkdir()
    monkeypatch.setenv("HUB_FITNESS_CATALOG_DIR", str(tmp_path / "empty"))
    settings = make_settings(tmp_path)
    prepare_database(settings)
    app = create_app(settings)
    assert "fitness" not in [m.name for m in app.state.modules]
    with TestClient(app) as client:
        assert client.get("/api/health").status_code == 200


def test_core_discovers_the_installed_module(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    prepare_database(settings)
    app = create_app(settings)  # real entry point discovery
    assert ("fitness", MIGRATIONS) in [(m.name, m.migrations) for m in app.state.modules]
    with TestClient(app) as client:
        assert client.get("/api/fitness/today").status_code == 401
        client.post("/api/auth/login", json={"username": USERNAME, "password": PASSWORD})
        assert client.get("/api/fitness/today").status_code == 200
        docs = app.openapi()["paths"]
        assert "/api/fitness/plans/{week}/generate" in docs


def test_modules_disabled_removes_the_api(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, modules_disabled=["fitness"])
    prepare_database(settings)
    app = create_app(settings)
    with TestClient(app) as client:
        client.post("/api/auth/login", json={"username": USERNAME, "password": PASSWORD})
        assert client.get("/api/fitness/today").status_code == 404


def test_migrations_up_down_and_up_again(tmp_path: Path) -> None:
    engine = make_engine(make_settings(tmp_path))
    migrate.upgrade(engine, {"fitness": MIGRATIONS})
    assert EXPECTED_TABLES | {"core_users"} <= set(inspect(engine).get_table_names())
    assert set(TABLES) == EXPECTED_TABLES
    assert "fitness0012" in versions(engine)
    migrate.upgrade(engine, {"fitness": MIGRATIONS})  # idempotent
    command.downgrade(migrate.make_config(engine, {"fitness": MIGRATIONS}), "fitness@base")
    tables = set(inspect(engine).get_table_names())
    assert not EXPECTED_TABLES & tables
    assert "core_users" in tables
    migrate.upgrade(engine, {"fitness": MIGRATIONS})
    assert set(inspect(engine).get_table_names()) >= EXPECTED_TABLES
    engine.dispose()


def test_models_and_migrations_describe_the_same_schema(tmp_path: Path) -> None:
    engine = make_engine(make_settings(tmp_path))
    migrate.upgrade(engine, {"fitness": MIGRATIONS})
    with engine.connect() as conn:
        diff = compare_metadata(
            MigrationContext.configure(
                conn,
                opts={
                    "include_name": lambda name, type_, _p: (
                        type_ != "table" or (name or "").startswith("fitness_")
                    )
                },
            ),
            Base.metadata,
        )
    assert diff == []
    engine.dispose()


def test_fitness0012_adds_only_the_effort_column_keeping_every_row(tmp_path: Path) -> None:
    """``fitness_workouts.rpe``, null-able; no row is rewritten, no other table moves."""
    from tests.members_data import ADDED_COLUMNS, columns, dump, fill_member, schema

    engine = make_engine(make_settings(tmp_path))
    migrate.upgrade(engine, {"fitness": MIGRATIONS})
    cfg = migrate.make_config(engine, {"fitness": MIGRATIONS})
    command.downgrade(cfg, "fitness0011")
    assert "rpe" not in columns(engine, "fitness_workouts")
    with Session(engine) as db:
        fill_member(db, 1, date(2026, 11, 30), audit=False)  # sessions among the rows
    before, shape = dump(engine), schema(engine)
    kept = columns(engine, "fitness_workouts")
    assert before["fitness_workouts"]
    command.upgrade(cfg, "fitness0012")
    assert columns(engine, "fitness_workouts") == [*kept, "rpe"]
    assert dump(engine, skip_columns=ADDED_COLUMNS) == before
    assert {row[-1] for row in dump(engine)["fitness_workouts"]} == {None}
    assert schema(engine, skip={"fitness_workouts"}) == [
        r for r in shape if r[2] != "fitness_workouts"
    ]
    indexes = {i["name"] for i in inspect(engine).get_indexes("fitness_workouts")}
    assert "ix_fitness_workouts_user_date" in indexes
    names = {u["name"] for u in inspect(engine).get_unique_constraints("fitness_workouts")}
    assert "uq_fitness_workouts_client" in names
    command.downgrade(cfg, "fitness0011")  # and down again: the column goes, the rows stay
    assert dump(engine) == before
    engine.dispose()


def test_config_from_env() -> None:
    cfg = FitnessConfig.from_env({"HUB_FITNESS_PLAN_ITERATIONS": "100", "HUB_FITNESS_TZ": "UTC"})
    assert (cfg.plan_iterations, cfg.tz, cfg.plan_versions_kept) == (100, "UTC", 5)
    with pytest.raises(ValueError):
        FitnessConfig.from_env({"HUB_FITNESS_PLAN_VERSIONS_KEPT": "0"})


def test_no_network_guard_is_active() -> None:
    import socket

    s = socket.socket()
    try:
        with pytest.raises(RuntimeError, match="network access"):
            s.connect(("192.0.2.1", 80))
    finally:
        s.close()
    NETWORK_CALLS.clear()


def test_fitness0002_keeps_rows_and_scopes_client_ids(tmp_path: Path) -> None:
    """A client id is unique per user (logs, workouts) and per exercise (sets), not globally."""
    engine = make_engine(make_settings(tmp_path))
    migrate.upgrade(engine, {"fitness": MIGRATIONS})
    cfg = migrate.make_config(engine, {"fitness": MIGRATIONS})
    command.downgrade(cfg, "fitness0001")
    row = (
        "INSERT INTO fitness_workouts (user_id, date, kind, name, status, is_deload, started_at,"
        " notes, client_id) VALUES ({u}, '2026-11-23', 'strength', 'Upper A', 'finished', 0,"
        " '2026-11-23 08:00:00', '', 'w1')"
    )
    with engine.begin() as conn:
        conn.execute(text(row.format(u=1)))
    migrate.upgrade(engine, {"fitness": MIGRATIONS})
    with engine.begin() as conn:
        conn.execute(text(row.format(u=2)))  # another user, same client id: allowed now
        assert conn.execute(text("SELECT count(*) FROM fitness_workouts")).scalar() == 2
    with pytest.raises(Exception, match="UNIQUE"), engine.begin() as conn:
        conn.execute(text(row.format(u=2)))
    names = {u["name"] for u in inspect(engine).get_unique_constraints("fitness_workout_sets")}
    assert "uq_fitness_workout_sets_client" in names
    engine.dispose()


def test_fitness0004_adds_only_the_bot_tables(tmp_path: Path) -> None:
    from tests.members_data import BOT_TABLES, dump, schema

    engine = make_engine(make_settings(tmp_path))
    migrate.upgrade(engine, {"fitness": MIGRATIONS})
    cfg = migrate.make_config(engine, {"fitness": MIGRATIONS})
    command.downgrade(cfg, "fitness0003")
    before, shape = dump(engine), schema(engine)
    assert not BOT_TABLES & set(inspect(engine).get_table_names())
    command.upgrade(cfg, "fitness0004")
    assert set(inspect(engine).get_table_names()) >= BOT_TABLES
    assert dump(engine, skip=BOT_TABLES) == before
    assert schema(engine, skip=BOT_TABLES) == shape
    engine.dispose()


def test_fitness0005_adds_only_the_logging_tables(tmp_path: Path) -> None:
    from tests.members_data import LOG_TABLES, dump, schema

    engine = make_engine(make_settings(tmp_path))
    migrate.upgrade(engine, {"fitness": MIGRATIONS})
    cfg = migrate.make_config(engine, {"fitness": MIGRATIONS})
    command.downgrade(cfg, "fitness0004")
    assert not LOG_TABLES & set(inspect(engine).get_table_names())
    before, shape = dump(engine), schema(engine)
    command.upgrade(cfg, "fitness0005")
    assert set(inspect(engine).get_table_names()) >= LOG_TABLES
    assert dump(engine, skip=LOG_TABLES) == before
    assert schema(engine, skip=LOG_TABLES) == shape
    command.downgrade(cfg, "fitness0004")  # and down again: only these four go
    assert dump(engine) == before and schema(engine) == shape
    engine.dispose()


def test_fitness0006_adds_only_the_swap_table(tmp_path: Path) -> None:
    from tests.members_data import SWAP_TABLES, dump, schema

    engine = make_engine(make_settings(tmp_path))
    migrate.upgrade(engine, {"fitness": MIGRATIONS})
    cfg = migrate.make_config(engine, {"fitness": MIGRATIONS})
    command.downgrade(cfg, "fitness0005")
    assert not SWAP_TABLES & set(inspect(engine).get_table_names())
    before, shape = dump(engine), schema(engine)
    command.upgrade(cfg, "fitness0006")
    assert set(inspect(engine).get_table_names()) >= SWAP_TABLES
    assert dump(engine, skip=SWAP_TABLES) == before
    assert schema(engine, skip=SWAP_TABLES) == shape
    command.downgrade(cfg, "fitness0005")  # and down again: only this one goes
    assert dump(engine) == before and schema(engine) == shape
    engine.dispose()


def test_fitness0007_adds_only_the_media_tables(tmp_path: Path) -> None:
    from tests.members_data import MEDIA_TABLES, dump, schema

    engine = make_engine(make_settings(tmp_path))
    migrate.upgrade(engine, {"fitness": MIGRATIONS})
    cfg = migrate.make_config(engine, {"fitness": MIGRATIONS})
    command.downgrade(cfg, "fitness0006")
    assert not MEDIA_TABLES & set(inspect(engine).get_table_names())
    before, shape = dump(engine), schema(engine)
    command.upgrade(cfg, "fitness0007")
    assert set(inspect(engine).get_table_names()) >= MEDIA_TABLES
    assert dump(engine, skip=MEDIA_TABLES) == before
    assert schema(engine, skip=MEDIA_TABLES) == shape
    command.downgrade(cfg, "fitness0006")  # and down again: only these two go
    assert dump(engine) == before and schema(engine) == shape
    engine.dispose()


def test_fitness0008_adds_only_the_notify_tables(tmp_path: Path) -> None:
    from tests.members_data import NOTIFY_TABLES, dump, schema

    engine = make_engine(make_settings(tmp_path))
    migrate.upgrade(engine, {"fitness": MIGRATIONS})
    cfg = migrate.make_config(engine, {"fitness": MIGRATIONS})
    command.downgrade(cfg, "fitness0007")
    assert not NOTIFY_TABLES & set(inspect(engine).get_table_names())
    before, shape = dump(engine), schema(engine)
    command.upgrade(cfg, "fitness0008")
    assert set(inspect(engine).get_table_names()) >= NOTIFY_TABLES
    assert dump(engine, skip=NOTIFY_TABLES) == before
    assert schema(engine, skip=NOTIFY_TABLES) == shape
    command.downgrade(cfg, "fitness0007")  # and down again: only these two go
    assert dump(engine) == before and schema(engine) == shape
    engine.dispose()


def test_fitness0009_adds_only_the_email_table(tmp_path: Path) -> None:
    from tests.members_data import EMAIL_TABLES, dump, schema

    engine = make_engine(make_settings(tmp_path))
    migrate.upgrade(engine, {"fitness": MIGRATIONS})
    cfg = migrate.make_config(engine, {"fitness": MIGRATIONS})
    command.downgrade(cfg, "fitness0008")
    assert not EMAIL_TABLES & set(inspect(engine).get_table_names())
    before, shape = dump(engine), schema(engine)
    command.upgrade(cfg, "fitness0009")
    assert set(inspect(engine).get_table_names()) >= EMAIL_TABLES
    assert dump(engine, skip=EMAIL_TABLES) == before
    assert schema(engine, skip=EMAIL_TABLES) == shape
    command.downgrade(cfg, "fitness0008")  # and down again: only this one goes
    assert dump(engine) == before and schema(engine) == shape
    engine.dispose()


def test_fitness0010_adds_only_the_watch_table(tmp_path: Path) -> None:
    from tests.members_data import DEVICE_TABLES, dump, schema

    engine = make_engine(make_settings(tmp_path))
    migrate.upgrade(engine, {"fitness": MIGRATIONS})
    cfg = migrate.make_config(engine, {"fitness": MIGRATIONS})
    command.downgrade(cfg, "fitness0009")
    assert not DEVICE_TABLES & set(inspect(engine).get_table_names())
    before, shape = dump(engine), schema(engine)
    command.upgrade(cfg, "fitness0010")
    assert set(inspect(engine).get_table_names()) >= DEVICE_TABLES
    assert dump(engine, skip=DEVICE_TABLES) == before
    assert schema(engine, skip=DEVICE_TABLES) == shape
    command.downgrade(cfg, "fitness0009")  # and down again: only this one goes
    assert dump(engine) == before and schema(engine) == shape
    engine.dispose()


def test_fitness0011_adds_the_days_and_widens_the_source_keeping_every_row(
    tmp_path: Path,
) -> None:
    from tests.members_data import DAY_TABLES, DEVICE_TABLES, dump, fill_member, schema

    engine = make_engine(make_settings(tmp_path))
    migrate.upgrade(engine, {"fitness": MIGRATIONS})
    cfg = migrate.make_config(engine, {"fitness": MIGRATIONS})
    command.downgrade(cfg, "fitness0010")
    assert not DAY_TABLES & set(inspect(engine).get_table_names())
    with Session(engine) as db:
        fill_member(db, 1, date(2026, 11, 30), audit=False)  # a watch activity among the rows
    before, shape = dump(engine), schema(engine)
    assert before["fitness_device_activities"]
    command.upgrade(cfg, "fitness0011")
    assert set(inspect(engine).get_table_names()) >= DAY_TABLES
    assert dump(engine, skip=DAY_TABLES) == before  # no row of any other table changed
    assert schema(engine, skip=DAY_TABLES | DEVICE_TABLES) == [
        r for r in shape if r[2] not in DEVICE_TABLES
    ]  # only the watch table's own definition changed
    source = next(
        c for c in inspect(engine).get_columns("fitness_device_activities") if c["name"] == "source"
    )
    assert getattr(source["type"], "length", None) == 16
    names = {u["name"] for u in inspect(engine).get_unique_constraints("fitness_device_activities")}
    assert "uq_fitness_device_activities_once" in names
    indexes = {i["name"] for i in inspect(engine).get_indexes("fitness_device_activities")}
    assert "ix_fitness_device_activities_user_start" in indexes
    command.downgrade(cfg, "fitness0010")  # and down again: the days go, the rows stay
    assert dump(engine) == before
    engine.dispose()
