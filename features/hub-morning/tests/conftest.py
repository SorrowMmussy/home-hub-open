from collections.abc import Iterator
from datetime import datetime, timedelta
from importlib.metadata import EntryPoint
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from homehub import migrate
from homehub.app import create_app
from homehub.core import spaces
from homehub.core.config import Settings
from homehub.core.db import make_engine, make_session_factory
from homehub.core.models import User
from homehub.core.scope import bind_space
from homehub.core.security import hash_password
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from homehub_morning import MIGRATIONS

USERNAME = "alice"
PASSWORD = "correct horse battery"
TOKEN = "synthetic-agent-token"
EP = EntryPoint("morning", "homehub_morning:register", "homehub.modules")
API = "/api/morning"


def make_settings(tmp_path: Path, **overrides: object) -> Settings:
    values: dict[str, object] = {
        "database_url": SecretStr(f"sqlite:///{tmp_path / 'test.db'}"),
        "cookie_secure": False,
    }
    return Settings(_env_file=None, **(values | overrides))  # type: ignore[arg-type]


def seed(settings: Settings) -> None:
    engine = make_engine(settings)
    migrate.upgrade(engine, {"morning": MIGRATIONS})
    with make_session_factory(engine)() as db:
        user = User(username=USERNAME, password_hash=hash_password(PASSWORD), role="owner")
        db.add(user)
        db.flush()
        spaces.ensure_personal_space(db, user)  # commits
    engine.dispose()


class Clock:
    """Replaces ``service.now`` (naive UTC) so timers and timestamps are predictable."""

    def __init__(self, start: datetime) -> None:
        self.current = start

    def __call__(self) -> datetime:
        return self.current

    def advance(self, **delta: float) -> None:
        self.current += timedelta(**delta)


@pytest.fixture(autouse=True)
def agent_token(monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setenv("HUB_AGENT_TOKEN", TOKEN)
    return TOKEN


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    # 2026-11-25 06:30 UTC is 08:30 in Vilnius (EET, UTC+2).
    fake = Clock(datetime(2026, 11, 25, 6, 30))
    monkeypatch.setattr("homehub_morning.service.now", fake)
    return fake


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return make_settings(tmp_path)


@pytest.fixture
def client(settings: Settings, clock: Clock) -> Iterator[TestClient]:
    seed(settings)
    with TestClient(create_app(settings, eps=[EP])) as test_client:
        yield test_client


@pytest.fixture
def logged_in(client: TestClient) -> TestClient:
    response = client.post("/api/auth/login", json={"username": USERNAME, "password": PASSWORD})
    assert response.status_code == 200
    return client


@pytest.fixture
def db(settings: Settings, client: TestClient) -> Iterator[Session]:
    """Direct database access, for arranging history the API would take weeks to build.

    Bound to the test user's (the owner's) private space, like a request of theirs.
    """
    engine = make_engine(settings)
    factory: sessionmaker[Session] = make_session_factory(engine)
    with factory() as session:
        user = session.scalars(select(User).where(User.username == USERNAME)).one()
        bind_space(session, spaces.ensure_personal_space(session, user).id, user_id=user.id)
        yield session
    engine.dispose()


def bearer(token: str = TOKEN) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}
