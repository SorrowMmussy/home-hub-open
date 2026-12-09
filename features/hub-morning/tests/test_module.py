from pathlib import Path

import sqlalchemy as sa
from alembic import command
from fastapi.testclient import TestClient
from homehub import migrate
from homehub.app import create_app
from homehub.core.db import make_engine

from homehub_morning import MIGRATIONS, purge_space
from tests.conftest import API, EP, make_settings, seed


def test_core_boots_with_module_disabled(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, modules_disabled=["morning"])
    seed(settings)
    app = create_app(settings, eps=[EP])
    assert app.state.modules == []
    with TestClient(app) as client:
        assert client.get("/api/health").status_code == 200
        assert client.get(f"{API}/today").status_code == 404
        assert client.get(f"{API}/agent/status").status_code == 404


def test_core_boots_without_the_module_installed(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    seed(settings)
    with TestClient(create_app(settings, eps=[])) as client:
        assert client.get("/api/health").status_code == 200


def test_register_mounts_routes_and_returns_migrations(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    seed(settings)
    app = create_app(settings, eps=[EP])
    assert [(m.name, m.migrations) for m in app.state.modules] == [("morning", MIGRATIONS)]
    spec = app.state.modules[0].spec
    assert (spec.access, spec.spaces, spec.purge_space) == ("all", "personal", purge_space)
    paths = set(app.openapi()["paths"])
    assert {
        f"{API}/today",
        f"{API}/settings",
        f"{API}/days/{{day}}/plan",
        f"{API}/days/{{day}}/evening",
        f"{API}/days/{{day}}/mits",
        f"{API}/mits/{{mit_id}}",
        f"{API}/items",
        f"{API}/items/{{item_id}}",
        f"{API}/history",
        f"{API}/agent/status",
    } == {p for p in paths if p.startswith(API)}
    assert all(p.startswith(API) for p in paths if "morning" in p)


def test_migration_creates_prefixed_tables_with_checks(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    seed(settings)
    engine = make_engine(settings)
    tables = set(sa.inspect(engine).get_table_names())
    assert {"morning_settings", "morning_day", "morning_item", "morning_mit"} <= tables
    space = 1  # the test user's private space
    with engine.begin() as conn:
        conn.execute(
            sa.text(
                "INSERT INTO morning_item(space_id,title,state,source,created_at,updated_at)"
                " VALUES(:s,'ok','inbox','x','2026-01-01','2026-01-01')"
            ),
            {"s": space},
        )
    bad = [
        "INSERT INTO morning_item(space_id,title,state,source,created_at,updated_at)"
        f" VALUES({space},'a','someday','x','2026-01-01','2026-01-01')",
        f"INSERT INTO morning_day(space_id,date,mode,energy) VALUES({space},'2026-01-01','full',6)",
        f"INSERT INTO morning_mit(space_id,date,item_id,rank,created_at)"
        f" VALUES({space},'2026-01-01',1,4,'2026-01-01')",
        # Settings are keyed by the space, and the space must exist.
        "INSERT INTO morning_settings(space_id,timezone,wake_time,work_start,work_end,peak,"
        "peak_start,peak_end,focus_hours,buffer_min,tags,show_win,show_brain_dump,show_if_then,"
        "show_timebox,show_intention) VALUES(999,'UTC','07:00','09:00','17:00','morning','09:00',"
        "'11:00',4,10,'',1,1,1,1,1)",
    ]
    for statement in bad:
        with engine.connect() as conn:
            try:
                conn.execute(sa.text(statement))
            except sa.exc.IntegrityError:
                continue
            raise AssertionError(f"CHECK constraint missing: {statement}")
    engine.dispose()


def test_downgrade_removes_the_tables(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    engine = make_engine(settings)
    migrate.upgrade(engine, {"morning": MIGRATIONS})
    command.downgrade(migrate.make_config(engine, {"morning": MIGRATIONS}), "morning@base")
    assert "morning_item" not in sa.inspect(engine).get_table_names()
    engine.dispose()
