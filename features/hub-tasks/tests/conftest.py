from collections.abc import Iterator
from importlib.metadata import EntryPoint
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from homehub import migrate
from homehub.app import create_app
from homehub.core.config import Settings
from homehub.core.db import make_engine, make_session_factory
from homehub.core.models import User
from homehub.core.security import hash_password
from pydantic import SecretStr
from sqlalchemy.orm import Session, sessionmaker

from homehub_tasks import MIGRATIONS

USERNAME = "alice"
PASSWORD = "correct horse battery"
TOKEN = "synthetic-agent-token"
EP = EntryPoint("tasks", "homehub_tasks:register", "homehub.modules")


def make_settings(tmp_path: Path, **overrides: object) -> Settings:
    values: dict[str, object] = {
        "database_url": SecretStr(f"sqlite:///{tmp_path / 'test.db'}"),
        "cookie_secure": False,
    }
    return Settings(_env_file=None, **(values | overrides))  # type: ignore[arg-type]


def seed(settings: Settings) -> None:
    engine = make_engine(settings)
    migrate.upgrade(engine, {"tasks": MIGRATIONS})
    with make_session_factory(engine)() as db:
        db.add(User(username=USERNAME, password_hash=hash_password(PASSWORD)))
        db.commit()
    engine.dispose()


@pytest.fixture(autouse=True)
def agent_token(monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setenv("HUB_AGENT_TOKEN", TOKEN)
    return TOKEN


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return make_settings(tmp_path)


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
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
    """Direct database access, for arranging timestamps the API would not let us set."""
    engine = make_engine(settings)
    factory: sessionmaker[Session] = make_session_factory(engine)
    with factory() as session:
        yield session
    engine.dispose()


def bearer(token: str = TOKEN) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}
