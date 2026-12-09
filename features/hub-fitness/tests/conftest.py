"""Fixtures: the real core app factory on a temporary SQLite file, with the fitness module.

Synthetic data only. The clock is fixed (``TODAY``, a Monday) through ``app.state.fitness_clock``
and ``app.state.fitness_now``. A session-wide guard makes any socket connection fail, so the
suite proves the package never touches the network.
"""

import shutil
import socket
from collections.abc import Callable, Iterator
from datetime import date, datetime
from importlib.metadata import EntryPoint
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from homehub import migrate
from homehub.app import create_app
from homehub.core.config import Settings
from homehub.core.db import make_engine, make_session_factory
from homehub.core.models import User
from homehub.core.security import hash_password
from pydantic import SecretStr
from sqlalchemy.orm import Session, sessionmaker

from homehub_fitness import MIGRATIONS
from homehub_fitness.crypto import new_key_text

USERNAME = "alice"
PASSWORD = "correct horse battery"
OTHER = "bob"
FITNESS = EntryPoint("fitness", "homehub_fitness:register", "homehub.modules")
TODAY = date(2026, 11, 30)  # Monday of 2026-W49
WEEK = "2026-W49"
NETWORK_CALLS: list[object] = []

# The example user (synthetic): male, born 1990, 182 cm, 86 kg.
EXAMPLE: dict[str, Any] = {
    "sex": "m",
    "birth_year": 1990,
    "height_cm": 182,
    "weight_kg": 86,
    "activity": "moderate",
    "goal": "lose",
    "pace": "steady",
    "training_days": 4,
    "training_weekdays": [1, 3, 5, 6],
    "session_min": 60,
    "experience": "some",
    "equipment": ["gym"],
    "diet": "omnivore",
    "exclude_groups": [],
    "exclude_ingredients": [],
    "max_cook_min": 30,
    "meals_per_day": 4,
    "weekly_budget_eur": 55,
    "shops": ["lidl", "maxima", "rimi"],
}


@pytest.fixture(scope="session", autouse=True)
def no_network() -> Iterator[None]:
    """Fail loudly on any outgoing connection."""
    real_connect = socket.socket.connect
    real_connect_ex = socket.socket.connect_ex

    def guard(self: socket.socket, address: object) -> None:
        NETWORK_CALLS.append(address)
        raise RuntimeError(f"network access attempted: {address!r}")

    def guard_ex(self: socket.socket, address: object) -> int:
        guard(self, address)
        return 1  # pragma: no cover

    socket.socket.connect = guard  # type: ignore[method-assign,assignment]
    socket.socket.connect_ex = guard_ex  # type: ignore[method-assign,assignment]
    yield
    socket.socket.connect = real_connect  # type: ignore[method-assign]
    socket.socket.connect_ex = real_connect_ex  # type: ignore[method-assign]
    assert not NETWORK_CALLS, f"the suite tried to reach the network: {NETWORK_CALLS}"


def data_key(folder: Path) -> Path:
    """A fresh data key next to the test database (each test its own; never a real one)."""
    path = folder / "fitness-data.key"
    if not path.exists():
        path.write_text(new_key_text())
    return path


def make_settings(tmp_path: Path, **overrides: object) -> Settings:
    values: dict[str, object] = {
        "database_url": SecretStr(f"sqlite:///{tmp_path / 'test.db'}"),
        "cookie_secure": False,
    }
    return Settings(_env_file=None, **(values | overrides))  # type: ignore[arg-type]


def prepare_database(settings: Settings) -> None:
    engine = make_engine(settings)
    migrate.upgrade(engine, {"fitness": MIGRATIONS})
    with make_session_factory(engine)() as db:
        db.add(User(username=USERNAME, password_hash=hash_password(PASSWORD)))
        db.add(User(username=OTHER, password_hash=hash_password(PASSWORD)))
        db.commit()
    engine.dispose()


class Clock:
    """A settable clock for "today" (Vilnius date) and "now" (naive UTC)."""

    def __init__(self, today: date = TODAY) -> None:
        self.today = today
        self.now = datetime(today.year, today.month, today.day, 7, 30)

    def set(self, day: date, hour: int = 7, minute: int = 30) -> None:
        self.today = day
        self.now = datetime(day.year, day.month, day.day, hour, minute)


@pytest.fixture(scope="session")
def template_db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("template")
    prepare_database(make_settings(folder))
    return folder / "test.db"


@pytest.fixture
def settings(tmp_path: Path, template_db: Path) -> Settings:
    shutil.copyfile(template_db, tmp_path / "test.db")
    return make_settings(tmp_path)


@pytest.fixture
def factory(settings: Settings) -> Iterator[sessionmaker[Session]]:
    engine = make_engine(settings)
    yield make_session_factory(engine)
    engine.dispose()


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def app(
    settings: Settings, clock: Clock, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> FastAPI:
    monkeypatch.setenv("HUB_FITNESS_PLAN_ITERATIONS", "200")
    monkeypatch.setenv("HUB_FITNESS_DATA_KEY_FILE", str(data_key(tmp_path)))
    monkeypatch.setenv("HUB_FITNESS_DATA_DIR", str(tmp_path / "fitness-data"))
    application = create_app(settings, eps=[FITNESS])
    application.state.fitness_clock = lambda: clock.today
    application.state.fitness_now = lambda: clock.now
    return application


@pytest.fixture
def anon(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


def login(client: TestClient, username: str = USERNAME) -> TestClient:
    response = client.post("/api/auth/login", json={"username": username, "password": PASSWORD})
    assert response.status_code == 200, response.text
    return client


@pytest.fixture
def client(anon: TestClient) -> TestClient:
    return login(anon)


@pytest.fixture
def setup_user(client: TestClient) -> Callable[..., dict[str, Any]]:
    def run(**overrides: Any) -> dict[str, Any]:
        response = client.post("/api/fitness/setup", json=EXAMPLE | overrides)
        assert response.status_code == 201, response.text
        body: dict[str, Any] = response.json()
        return body

    return run


@pytest.fixture
def ready(client: TestClient, setup_user: Callable[..., dict[str, Any]]) -> TestClient:
    """Logged in, set up with the example profile, this week's plan made."""
    setup_user()
    return client
