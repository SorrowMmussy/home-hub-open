"""The agent helper (``homehub.core.agent``): one token check for agent routes."""

from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path
from typing import Annotated

import pytest
from fastapi import Depends, FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import select

from homehub import migrate
from homehub.core import agent
from homehub.core.config import Settings
from homehub.core.db import make_engine, make_session_factory
from homehub.core.deps import DbSession
from homehub.core.models import User
from homehub.core.security import hash_password
from homehub.core.sessions import create_session
from tests.conftest import PASSWORD, make_settings

TOKEN = "synthetic-agent-token-0123456789"


@pytest.fixture
def app(tmp_path: Path) -> Iterator[FastAPI]:
    settings: Settings = make_settings(tmp_path)
    engine = make_engine(settings)
    migrate.upgrade(engine)
    factory = make_session_factory(engine)
    with factory() as db:
        db.add(User(username="olive", password_hash=hash_password(PASSWORD), role="owner"))
        db.add(User(username="adam", password_hash="x", role="adult"))
        db.add(User(username="gone", password_hash="x", role="adult", is_active=False))
        db.commit()

    app = FastAPI()
    app.state.settings = settings
    app.state.session_factory = factory

    @app.get("/agent", dependencies=[Depends(agent.require_agent)])
    def agent_only() -> dict[str, bool]:
        return {"ok": True}

    @app.get("/either")
    def either(who: Annotated[User | None, Depends(agent.user_or_agent)]) -> dict[str, str]:
        return {"who": who.username if who else "agent"}

    @app.get("/subject")
    def subject(db: DbSession, user: str | None = None) -> dict[str, str]:
        return {"subject": agent.agent_subject(db, user).username}

    yield app
    engine.dispose()


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_token_check(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(agent.ENV_VAR, raising=False)
    assert not agent.agent_token_ok("Bearer ")
    assert not agent.agent_token_ok("")
    monkeypatch.setenv(agent.ENV_VAR, TOKEN)
    assert agent.agent_token_ok(f"Bearer {TOKEN}")
    assert agent.agent_token_ok(f"bearer {TOKEN}")
    assert not agent.agent_token_ok(TOKEN)
    assert not agent.agent_token_ok(f"Basic {TOKEN}")
    assert not agent.agent_token_ok(f"Bearer {TOKEN}x")
    assert not agent.agent_token_ok("Bearer ")
    monkeypatch.setenv(agent.ENV_VAR, "  ")
    assert not agent.agent_token_ok("Bearer   ")


def test_require_agent_not_configured(app: FastAPI, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(agent.ENV_VAR, raising=False)
    r = TestClient(app).get("/agent", headers=bearer(""))
    assert (r.status_code, r.json()) == (503, {"detail": "agent_not_configured"})


def test_require_agent(app: FastAPI, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(agent.ENV_VAR, TOKEN)
    client = TestClient(app)
    assert client.get("/agent", headers=bearer(TOKEN)).json() == {"ok": True}
    for headers in ({}, bearer("wrong"), {"Authorization": TOKEN}):
        r = client.get("/agent", headers=headers)
        assert r.status_code == 401
        assert r.headers["www-authenticate"] == "Bearer"
        assert TOKEN not in r.text


def test_token_is_read_on_every_request(app: FastAPI, monkeypatch: pytest.MonkeyPatch) -> None:
    client = TestClient(app)
    monkeypatch.setenv(agent.ENV_VAR, TOKEN)
    assert client.get("/agent", headers=bearer(TOKEN)).status_code == 200
    monkeypatch.setenv(agent.ENV_VAR, "rotated-token-abcdefghijklmnop")
    assert client.get("/agent", headers=bearer(TOKEN)).status_code == 401


def test_user_or_agent(app: FastAPI, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(agent.ENV_VAR, TOKEN)
    client = TestClient(app)
    assert client.get("/either", headers=bearer(TOKEN)).json() == {"who": "agent"}
    r = client.get("/either")
    assert (r.status_code, r.headers["www-authenticate"]) == (401, "Bearer")
    assert client.get("/either", headers=bearer("nope")).status_code == 401
    with app.state.session_factory() as db:
        olive = db.scalar(select(User).where(User.username == "olive"))
        assert olive is not None
        token = create_session(db, olive.id, timedelta(hours=1))
    client.cookies.set("hh_session", token)
    assert client.get("/either").json() == {"who": "olive"}


def test_user_or_agent_without_configured_token(
    app: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(agent.ENV_VAR, raising=False)
    assert TestClient(app).get("/either", headers=bearer("")).status_code == 401


def test_agent_subject(app: FastAPI) -> None:
    client = TestClient(app)
    assert client.get("/subject").json() == {"subject": "olive"}
    assert client.get("/subject", params={"user": "adam"}).json() == {"subject": "adam"}
    for name in ("gone", "nobody"):
        r = client.get("/subject", params={"user": name})
        assert (r.status_code, r.json()) == (404, {"detail": "no_such_user"})


def test_agent_subject_without_owner(app: FastAPI) -> None:
    with app.state.session_factory() as db:
        olive = db.scalar(select(User).where(User.username == "olive"))
        assert olive is not None
        olive.role = "adult"
        db.commit()
        with pytest.raises(HTTPException) as exc:
            agent.agent_subject(db, None)
    assert exc.value.status_code == 404
