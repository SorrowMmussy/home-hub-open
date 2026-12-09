"""The status page is the owner's: closed to other people unless granted; the collector is not."""

from collections.abc import Iterator
from importlib.metadata import EntryPoint
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from homehub import migrate
from homehub.app import create_app
from homehub.core.config import Settings
from homehub.core.db import make_engine
from homehub.modules import GROUP
from homehub.testing import add_user, assert_gated, client_for, grant, route_census
from pydantic import SecretStr

from homehub_status import MAX_BODY_BYTES
from tests.conftest import TOKEN, bearer, report

FORBIDDEN = {"detail": "module_forbidden"}
ROUTES = {("GET", "/api/status"), ("POST", "/api/status/report")}


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[FastAPI]:
    monkeypatch.setenv("HUB_AGENT_TOKEN", TOKEN)
    settings = Settings(
        _env_file=None,
        database_url=SecretStr(f"sqlite:///{tmp_path / 'test.db'}"),
        cookie_secure=False,
    )
    engine = make_engine(settings)
    migrate.upgrade(engine)
    engine.dispose()
    built = create_app(settings, eps=[EntryPoint("status", "homehub_status:register", GROUP)])
    add_user(built, "zoe", role="owner")
    add_user(built, "ann")
    yield built


@pytest.fixture
def anon(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as c:
        yield c


def test_declared_grant_none(app: FastAPI) -> None:
    (status,) = [m for m in app.state.modules if m.name == "status"]
    assert (status.spec.access, status.spec.spaces) == ("grant", "none")


def test_census_is_exactly_the_two_routes(app: FastAPI) -> None:
    assert route_census(app, "status") == ROUTES


def test_closed_to_an_adult_without_the_tick(app: FastAPI) -> None:
    assert_gated(app, "status", outsider="ann")
    with client_for(app, "ann") as ann:
        # The cookie decides first: a valid agent token does not open it.
        r = ann.post("/api/status/report", json=report(), headers=bearer())
        assert (r.status_code, r.json()) == (403, FORBIDDEN)


def test_open_to_the_owner_and_to_a_granted_adult(app: FastAPI) -> None:
    with client_for(app, "zoe") as zoe:
        assert zoe.get("/api/status").status_code == 200
    grant(app, "ann", "status")
    with client_for(app, "ann") as ann:
        r = ann.get("/api/status")
        assert r.status_code == 200
        assert [c["id"] for c in r.json()["components"]] == ["hub"]


def test_collector_without_a_cookie_works_as_before(
    anon: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert anon.get("/api/status").status_code == 401
    assert anon.post("/api/status/report", json=report(), headers=bearer()).status_code == 204
    assert anon.post("/api/status/report", json=report(), headers=bearer("x")).status_code == 401
    big = b"x" * (MAX_BODY_BYTES + 1)
    assert anon.post("/api/status/report", content=big, headers=bearer()).status_code == 413
    monkeypatch.delenv("HUB_AGENT_TOKEN")
    assert anon.post("/api/status/report", json=report(), headers=bearer()).status_code == 503
