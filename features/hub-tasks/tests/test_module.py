from datetime import datetime
from pathlib import Path

import sqlalchemy as sa
from fastapi.testclient import TestClient
from homehub import migrate
from homehub.app import create_app
from homehub.core.db import make_engine

from homehub_tasks import MIGRATIONS
from tests.conftest import EP, make_settings, seed


def test_core_boots_with_module_disabled(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, modules_disabled=["tasks"])
    seed(settings)
    app = create_app(settings, eps=[EP])
    assert app.state.modules == []
    with TestClient(app) as client:
        assert client.get("/api/health").status_code == 200
        assert client.get("/api/agent/tasks").status_code == 404
        assert client.post("/api/agent/tasks", json={"title": "x"}).status_code == 404


def test_core_boots_without_the_module_installed(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    seed(settings)
    with TestClient(create_app(settings, eps=[])) as client:
        assert client.get("/api/health").status_code == 200


def test_register_mounts_routes_and_returns_migrations(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    seed(settings)
    app = create_app(settings, eps=[EP])
    assert [(m.name, m.migrations) for m in app.state.modules] == [("tasks", MIGRATIONS)]
    paths = set(app.openapi()["paths"])
    assert {"/api/agent/tasks", "/api/agent/tasks/{task_id}"} <= paths


def test_migration_creates_table_on_branch_tasks(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    seed(settings)
    engine = make_engine(settings)
    inspector = sa.inspect(engine)
    columns = [c["name"] for c in inspector.get_columns("tasks_task")]
    assert columns == ["id", "title", "status", "source", "detail", "created_at", "updated_at"]
    with engine.connect() as conn:
        assert conn.execute(sa.text("SELECT version_num FROM alembic_version")).scalars().all()
        try:
            conn.execute(
                sa.text(
                    "INSERT INTO tasks_task(title,status,source,created_at,updated_at)"
                    " VALUES('a','todo','x','2026-01-01','2026-01-01')"
                )
            )
        except sa.exc.IntegrityError:
            pass
        else:
            raise AssertionError("status CHECK constraint missing")
    engine.dispose()


def test_migration_imports_prototype_rows_and_drops_verify(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    engine = make_engine(settings)
    with engine.begin() as conn:
        conn.execute(
            sa.text(
                "CREATE TABLE tasks(id INTEGER PRIMARY KEY, title TEXT NOT NULL,"
                " status TEXT NOT NULL, created_at TEXT NOT NULL,"
                " source TEXT NOT NULL DEFAULT 'owner', detail TEXT,"
                " updated_at TEXT NOT NULL DEFAULT '')"
            )
        )
        conn.execute(
            sa.text(
                "INSERT INTO tasks(title,status,created_at,source,detail,updated_at) VALUES"
                " ('verify','done','2026-01-01T00:00:00','agent',NULL,'2026-01-01T00:00:00'),"
                " ('keep','doing','2026-01-02T00:00:00','claude','note','2026-01-03T00:00:00'),"
                " ('legacy','todo','2026-01-04T00:00:00','owner',NULL,'')"
            )
        )
    migrate.upgrade(engine, {"tasks": MIGRATIONS})
    with engine.connect() as conn:
        rows = conn.execute(
            sa.text(
                "SELECT title,status,source,detail,created_at,updated_at"
                " FROM tasks_task ORDER BY id"
            )
        ).all()
    engine.dispose()
    assert [tuple(r[:4]) for r in rows] == [
        ("keep", "doing", "claude", "note"),
        ("legacy", "queued", "owner", None),
    ]
    assert datetime.fromisoformat(str(rows[0][5])) == datetime(2026, 1, 3)
    assert datetime.fromisoformat(str(rows[1][5])) == datetime(2026, 1, 4)  # empty -> created_at
