from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from homehub import migrate
from homehub.app import create_app
from homehub.core.config import Settings
from homehub.core.db import make_engine, make_session_factory
from homehub.core.models import User
from homehub.core.security import hash_password
from homehub.modules import ModuleContext
from pydantic import SecretStr

from homehub_status import register
from homehub_status.service import StatusService

USERNAME = "alice"
PASSWORD = "correct horse battery"
TOKEN = "test-agent-token-0123456789"
NOW = datetime(2026, 11, 24, 23, 20, tzinfo=UTC)


def bearer(token: str = TOKEN) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def iso(dt: datetime) -> str:
    return dt.isoformat().replace("+00:00", "Z")


def component(id: str = "nas", **over: Any) -> dict[str, Any]:
    c: dict[str, Any] = {
        "id": id,
        "group": "Infrastructure",
        "name": id.upper(),
        "state": "operational",
        "summary": "Up 2 days · load 0.5",
        "metrics": [{"label": "RAM", "value": "2.5 / 8 GB"}],
        "checked_at": iso(NOW - timedelta(seconds=2)),
    }
    c.update(over)
    return c


def report(*components: dict[str, Any], **over: Any) -> dict[str, Any]:
    r: dict[str, Any] = {
        "source": "collector",
        "generated_at": iso(NOW),
        "components": list(components) or [component()],
    }
    r.update(over)
    return r


class Clock:
    """Wall clock for staleness (``now``) and uptime (``time``); tests move both."""

    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now

    def time(self) -> float:
        return self.now.timestamp()


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def service(clock: Clock) -> StatusService:
    return StatusService(
        started=(NOW - timedelta(days=1, hours=2, minutes=3)).timestamp(),
        now=clock,
        uptime_clock=clock.time,
        get_version=lambda: "1.2.3",
    )


@pytest.fixture
def client(
    tmp_path: Path, service: StatusService, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    monkeypatch.setenv("HUB_AGENT_TOKEN", TOKEN)
    settings = Settings(
        _env_file=None,
        database_url=SecretStr(f"sqlite:///{tmp_path / 'test.db'}"),
        cookie_secure=False,
    )
    engine = make_engine(settings)
    migrate.upgrade(engine)
    with make_session_factory(engine)() as db:
        db.add(User(username=USERNAME, password_hash=hash_password(PASSWORD)))
        db.commit()
    engine.dispose()
    app = create_app(settings, eps=[])
    ctx = ModuleContext(settings, make_engine(settings), app.state.session_factory)
    register(app, ctx, service=service)
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def logged_in(client: TestClient) -> TestClient:
    r = client.post("/api/auth/login", json={"username": USERNAME, "password": PASSWORD})
    assert r.status_code == 200
    return client
