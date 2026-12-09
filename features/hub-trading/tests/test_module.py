"""The module against the real core: entry point, registration, migrations up/down, CLI."""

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

from homehub_trading import MIGRATIONS, register
from homehub_trading.__main__ import main
from homehub_trading.models import Base, CalendarEvent
from tests.conftest import PASSWORD, USERNAME, make_settings, prepare_database

TABLES = {
    "trading_news_items",
    "trading_calendar_events",
    "trading_fetch_runs",
    "trading_http_cache",
    "trading_crawl_events",
} | {
    "trading_contrarian_" + name
    for name in (
        "companies",
        "snapshots",
        "valuation_versions",
        "overrides",
        "manual_prices",
        "splits",
        "market_gauge",
        "runs",
        "tasks",
        "cursors",
        # trading0005
        "theses",
        "positions",
        "position_plans",
        "risk_events",
        "transactions",
        "equity_days",
        "stage_events",
        "company_news",
        "flags",
        "flag_evidence",
        "proposals",
        "alerts",
        "research_notes",
        "digests",
        "http_cache",
    )
}


def versions(engine: Engine) -> list[str]:
    with engine.connect() as conn:
        return sorted(conn.execute(text("SELECT version_num FROM alembic_version")).scalars())


def test_entry_point_is_declared_for_the_core() -> None:
    (ep,) = (e for e in entry_points(group="homehub.modules") if e.name == "trading")
    assert ep.value == "homehub_trading:register"
    assert ep.load() is register


def test_register_mounts_the_router_and_returns_the_migrations(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    app = FastAPI()
    engine = make_engine(settings)
    assert (
        register(app, ModuleContext(settings, engine, make_session_factory(engine))) == MIGRATIONS
    )
    assert (MIGRATIONS / "trading0001_tables.py").is_file()
    assert "/api/trading/news" in app.openapi()["paths"]
    assert callable(app.state.trading_runner)
    engine.dispose()


def test_core_discovers_the_installed_module(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    prepare_database(settings)
    app = create_app(settings)  # real entry point discovery
    assert ("trading", MIGRATIONS) in [(m.name, m.migrations) for m in app.state.modules]
    with TestClient(app) as client:
        assert client.get("/api/trading/news").status_code == 401
        client.post("/api/auth/login", json={"username": USERNAME, "password": PASSWORD})
        assert client.get("/api/trading/news").status_code == 200


def test_migrations_up_down_and_up_again(tmp_path: Path) -> None:
    engine = make_engine(make_settings(tmp_path))
    migrate.upgrade(engine, {"trading": MIGRATIONS})
    assert TABLES | {"core_users"} <= set(inspect(engine).get_table_names())
    assert "trading0005" in versions(engine)
    migrate.upgrade(engine, {"trading": MIGRATIONS})  # idempotent
    command.downgrade(migrate.make_config(engine, {"trading": MIGRATIONS}), "trading@base")
    tables = set(inspect(engine).get_table_names())
    assert not TABLES & tables
    assert "core_users" in tables
    assert not {"trading0003", "trading0004", "trading0005"} & set(versions(engine))
    migrate.upgrade(engine, {"trading": MIGRATIONS})
    assert set(inspect(engine).get_table_names()) >= TABLES
    engine.dispose()


def test_models_and_migrations_describe_the_same_schema(tmp_path: Path) -> None:
    engine = make_engine(make_settings(tmp_path))
    migrate.upgrade(engine, {"trading": MIGRATIONS})
    with engine.connect() as conn:
        diff = compare_metadata(
            MigrationContext.configure(
                conn,
                opts={
                    "compare_type": True,
                    "include_object": lambda obj, name, type_, reflected, compare_to: (
                        type_ != "table" or (name or "").startswith("trading_")
                    ),
                },
            ),
            Base.metadata,
        )
    assert diff == []
    engine.dispose()


def test_only_trading_prefixed_tables() -> None:
    assert set(Base.metadata.tables) == TABLES


def test_the_untrusted_data_warning_is_on_the_models() -> None:
    import homehub_trading.models as models

    assert "UNTRUSTED DATA" in (models.__doc__ or "")
    assert "LLM" in (models.__doc__ or "")


# ------------------------------------------------------------------------------- CLI


@pytest.fixture
def cli_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    db = tmp_path / "cli.db"
    monkeypatch.setenv("HUB_DATABASE_URL", f"sqlite:///{db}")
    monkeypatch.chdir(tmp_path)  # no stray .env
    return db


def test_cli_needs_migrations_first(cli_env: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["spider", "sources"]) == 2
    assert "migrate" in capsys.readouterr().out


def test_cli_migrate_sources_calendar_and_unknown_source(
    cli_env: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["migrate"]) == 0
    assert main(["spider", "sources"]) == 0
    out = capsys.readouterr().out
    assert "fomc" in out and "edgar" in out
    engine = make_engine(make_settings(cli_env.parent, database_url=f"sqlite:///{cli_env}"))
    from datetime import timedelta

    from homehub_trading.models import HIGH, utcnow

    with make_session_factory(engine)() as db:
        db.add(
            CalendarEvent(
                source="t",
                external_id="x",
                name="Synthetic CPI",
                category="inflation",
                scheduled_at=utcnow() + timedelta(days=1),
                importance=HIGH,
                url="",
            )
        )
        db.commit()
    engine.dispose()
    assert main(["spider", "calendar", "--days", "3", "--min-importance", "high"]) == 0
    assert "Synthetic CPI" in capsys.readouterr().out
    assert main(["spider", "run", "--source", "nope"]) == 2
    assert "unknown source" in capsys.readouterr().out


def test_event_sources_migration_backfills_existing_rows(tmp_path: Path) -> None:
    engine = make_engine(make_settings(tmp_path))
    migrate.upgrade(engine)  # the core first
    command.upgrade(migrate.make_config(engine, {"trading": MIGRATIONS}), "trading0001")
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO trading_calendar_events (source, external_id, name, country, "
                "category, scheduled_at, importance, url, updated_at) VALUES ('bea', 'x', "
                "'GDP', 'US', 'growth', '2026-02-26 13:30:00', 3, '', '2026-02-20 00:00:00')"
            )
        )
    migrate.upgrade(engine, {"trading": MIGRATIONS})
    with make_session_factory(engine)() as db:
        (event,) = db.query(CalendarEvent).all()
        assert event.sources == ["bea"]
    engine.dispose()
