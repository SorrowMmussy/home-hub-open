"""Shared test setup: a fresh Hub with only this widget, on a temporary SQLite file."""

from importlib.metadata import EntryPoint
from pathlib import Path

from fastapi import FastAPI
from homehub import migrate
from homehub.app import create_app
from homehub.core.config import Settings
from homehub.core.db import make_engine
from pydantic import SecretStr

from homehub_hello import MIGRATIONS

# Stands in for the installed entry point, so tests run without installing the widget.
EP = EntryPoint("hello", "homehub_hello:register", "homehub.modules")
API = "/api/hello"


def make_settings(folder: Path, **overrides: object) -> Settings:
    values: dict[str, object] = {
        "database_url": SecretStr(f"sqlite:///{folder / 'test.db'}"),
        "cookie_secure": False,
    }
    return Settings(_env_file=None, **(values | overrides))  # type: ignore[arg-type]


def make_app(folder: Path, **overrides: object) -> FastAPI:
    """Migrate a new database (the core's tables and this widget's) and build the app on it."""
    folder.mkdir(parents=True, exist_ok=True)
    settings = make_settings(folder, **overrides)
    engine = make_engine(settings)
    migrate.upgrade(engine, {"hello": MIGRATIONS})
    engine.dispose()
    return create_app(settings, eps=[EP])
