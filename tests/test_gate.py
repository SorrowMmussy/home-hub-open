"""The module gate: owner-only by default, grants, ``access="all"``, path tricks, failed modules."""

from collections.abc import Iterator
from importlib.metadata import EntryPoint
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from homehub import migrate
from homehub.app import create_app
from homehub.core import gate
from homehub.core.config import Settings
from homehub.core.db import make_engine, make_session_factory
from homehub.core.models import User
from homehub.core.security import hash_password
from tests.conftest import PASSWORD, make_settings

GROUP = "homehub.modules"
OWNER, ADULT = "olive", "adam"
FORBIDDEN = {"detail": "module_forbidden"}


@pytest.fixture(autouse=True, params=["api-only", "with-web"])
def web(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Every gate test runs twice: without and with the web app served. The SPA fallback must
    not hide a module route from the gate or shadow a module's ``router.frontend``."""
    if request.param == "with-web":
        dist = tmp_path / "default-dist"
        (dist / "assets").mkdir(parents=True)
        (dist / "index.html").write_text("<html>spa</html>")
        monkeypatch.setattr("homehub.web.DEFAULT_DIST", dist)


def ep(func: str) -> EntryPoint:
    return EntryPoint("fake", f"tests.fake_module:{func}", GROUP)


def seed(settings: Settings, *, grant: bool = False) -> None:
    engine = make_engine(settings)
    migrate.upgrade(engine)
    with make_session_factory(engine)() as db:
        hashed = hash_password(PASSWORD)
        db.add(User(username=OWNER, password_hash=hashed, role="owner"))
        db.add(User(username=ADULT, password_hash=hashed, role="adult"))
        db.commit()
        if grant:
            adult = db.scalar(select(User).where(User.username == ADULT))
            owner = db.scalar(select(User).where(User.username == OWNER))
            assert adult and owner
            gate.grant(db, adult.id, "fake", owner.id)
            gate.grant(db, adult.id, "fake", owner.id)  # idempotent
            db.commit()
    engine.dispose()


def make_client(tmp_path: Path, func: str, *, grant: bool = False, **kw: object) -> TestClient:
    settings = make_settings(tmp_path, **kw)
    seed(settings, grant=grant)
    return TestClient(create_app(settings, eps=[ep(func)]))


def login(client: TestClient, username: str) -> None:
    client.cookies.clear()
    r = client.post("/api/auth/login", json={"username": username, "password": PASSWORD})
    assert r.status_code == 200


@pytest.fixture
def closed(tmp_path: Path) -> Iterator[TestClient]:
    with make_client(tmp_path, "register") as client:
        yield client


def test_owner_gets_in(closed: TestClient) -> None:
    login(closed, OWNER)
    assert closed.get("/api/fake/ping").json() == {"pong": OWNER}
    assert closed.post("/api/fake/echo", json={"a": "b"}).json() == {"a": "b"}


def test_module_without_declare_is_closed_to_an_adult(closed: TestClient) -> None:
    login(closed, ADULT)
    for r in (closed.get("/api/fake/ping"), closed.post("/api/fake/echo", json={"a": "b"})):
        assert (r.status_code, r.json()) == (403, FORBIDDEN)


@pytest.mark.parametrize("func", ["register", "register_grant"])
def test_adult_with_a_grant_gets_in(tmp_path: Path, func: str) -> None:
    with make_client(tmp_path, func, grant=True) as client:
        login(client, ADULT)
        assert client.get("/api/fake/ping").json() == {"pong": ADULT}


def test_sealed_module_ignores_grants(tmp_path: Path) -> None:
    with make_client(tmp_path, "register_sealed", grant=True) as client:
        login(client, ADULT)
        r = client.get("/api/fake/ping")
        assert (r.status_code, r.json()) == (403, FORBIDDEN)
        login(client, OWNER)
        assert client.get("/api/fake/ping").status_code == 200


def test_open_module_lets_an_adult_in(tmp_path: Path) -> None:
    with make_client(tmp_path, "register_open") as client:
        login(client, ADULT)
        assert client.get("/api/fake/ping").json() == {"pong": ADULT}


def test_no_cookie_reaches_the_route(closed: TestClient) -> None:
    closed.cookies.clear()
    r = closed.get("/api/fake/ping")
    assert r.status_code == 401  # the route's own check, not the gate
    assert r.json() != FORBIDDEN


def test_unknown_cookie_reaches_the_route(closed: TestClient) -> None:
    closed.cookies.clear()
    closed.cookies.set("hh_session", "not-a-session")
    assert closed.get("/api/fake/ping").status_code == 401


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/api/fake/ping"),
        ("HEAD", "/api/fake/ping"),
        ("OPTIONS", "/api/fake/ping"),
        ("DELETE", "/api/fake/ping"),  # a wrong method on a module path
        ("GET", "/api/fake/echo"),
        ("PUT", "/api/fake/echo"),
    ],
)
def test_every_method_stays_closed(closed: TestClient, method: str, path: str) -> None:
    login(closed, ADULT)
    r = closed.request(method, path)
    assert r.status_code == 403
    if method != "HEAD":
        assert r.json() == FORBIDDEN


@pytest.mark.parametrize(
    "path",
    [
        "//api/fake/ping",
        "/api/fake/ping/",
        "/API/FAKE/PING",
        "/api/Fake/ping",
        "/api/fake/%2e%2e/fake/ping",
        "/api/fake/./ping",
        "/api/fake%2fping",
        "/api/fake/ping%20",
    ],
)
def test_path_tricks_never_reach_the_module(closed: TestClient, path: str) -> None:
    login(closed, ADULT)
    r = closed.get(path, follow_redirects=True)
    if r.status_code == 200:
        assert "pong" not in r.text
    else:
        assert r.status_code in (403, 404, 405)


def test_path_tricks_with_the_web_app_mounted(tmp_path: Path) -> None:
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<html>spa</html>")
    with make_client(tmp_path, "register", web_dist=dist) as client:
        login(client, ADULT)
        for path in ("//api/fake/ping", "/api/fake/ping/", "/API/FAKE/PING", "/api/fake/x"):
            r = client.get(path, follow_redirects=True)
            assert "pong" not in r.text, path
            assert r.status_code in (200, 403, 404, 405), path
        assert client.get("/").text == "<html>spa</html>"
        assert client.get("/budget").status_code == 200
        assert client.get("/api/health").json()["status"] == "ok"


def test_core_routes_are_untouched(closed: TestClient) -> None:
    login(closed, ADULT)
    assert closed.get("/api/health").status_code == 200
    assert closed.get("/api/auth/me").json()["username"] == ADULT
    assert closed.get("/api/home/layout").status_code == 200


def test_a_module_that_fails_in_register_leaves_no_route(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    seed(settings)
    app = create_app(settings, eps=[ep("half_register"), ep("register_open")])
    leak = {"type": "http", "path": "/api/half/leak", "method": "GET", "root_path": ""}
    assert all(r.matches(leak)[0].name == "NONE" for r in app.router.routes)
    assert [m.name for m in app.state.modules] == ["fake"]
    with TestClient(app) as client:
        assert client.get("/api/half/leak").status_code == 404


def test_loaded_module_records_spec_and_routes(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    seed(settings)
    app = create_app(settings, eps=[ep("register_sealed")])
    (module,) = app.state.modules
    assert (module.spec.access, module.spec.spaces, module.spec.grantable) == (
        "grant",
        "none",
        False,
    )
    assert module.routes
    for path in ("/api/fake/ping", "/api/fake/echo"):
        found = gate.module_of(app, {"type": "http", "path": path, "method": "GET"})
        assert found is module


def test_module_of_and_allowed_modules(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    seed(settings, grant=True)
    app: FastAPI = create_app(settings, eps=[ep("register_sealed")])
    scope = {"type": "http", "path": "/api/fake/ping", "method": "GET", "root_path": ""}
    module = gate.module_of(app, scope)
    assert module is not None and module.name == "fake"
    assert gate.module_of(app, scope | {"path": "/api/health"}) is None
    with app.state.session_factory() as db:
        adult = db.scalar(select(User).where(User.username == ADULT))
        owner = db.scalar(select(User).where(User.username == OWNER))
        assert gate.allowed_modules(db, adult, app.state.modules) == []
        assert gate.allowed_modules(db, owner, app.state.modules) == app.state.modules
        assert gate.granted(db, adult.id) == ["fake"]


def test_low_priority_module_routes_are_owner_only(tmp_path: Path) -> None:
    """``router.frontend`` routes are matched after every other route; still gated."""
    with make_client(tmp_path, "register_frontend") as client:
        login(client, OWNER)
        assert "fake front" in client.get("/fakefront/").text
        login(client, ADULT)
        r = client.get("/fakefront/")
        assert (r.status_code, r.json()) == (403, FORBIDDEN)
        assert client.get("/api/health").status_code == 200


def test_gate_answers_are_cached_and_leave_the_scope_alone(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    seed(settings)
    app: FastAPI = create_app(settings, eps=[ep("register")])
    scope = {"type": "http", "path": "/api/fake/ping", "method": "GET", "root_path": ""}
    first = gate.module_of(app, scope)
    assert scope == {"type": "http", "path": "/api/fake/ping", "method": "GET", "root_path": ""}
    assert gate.module_of(app, scope) is first
    assert len(app.state._gate_cache) == 1
