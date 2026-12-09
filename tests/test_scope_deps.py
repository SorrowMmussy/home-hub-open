"""``PersonalScope`` and ``SpaceScope``: which space a request gets, and who may write there."""

import logging
from collections.abc import Iterator
from importlib.metadata import EntryPoint
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from homehub import migrate
from homehub.app import create_app
from homehub.core import spaces
from homehub.core.db import make_engine, make_session_factory
from homehub.core.models import Space, SpaceMember, User
from homehub.core.security import hash_password
from tests.conftest import PASSWORD, make_settings

SPACEY = EntryPoint("spacey", "tests.fake_module:register_spaces", "homehub.modules")


class World:
    def __init__(self, client: TestClient, ids: dict[str, int]) -> None:
        self.client = client
        self.ids = ids

    def login(self, username: str) -> None:
        self.client.cookies.clear()
        r = self.client.post("/api/auth/login", json={"username": username, "password": PASSWORD})
        assert r.status_code == 200

    def get(self, space: str | None, path: str = "/api/spacey/where") -> tuple[int, object]:
        headers = {} if space is None else {"X-Hub-Space": space}
        r = self.client.get(path, headers=headers)
        return r.status_code, r.json()

    def post(self, space: str | None) -> tuple[int, object]:
        headers = {} if space is None else {"X-Hub-Space": space}
        r = self.client.post("/api/spacey/where", headers=headers)
        return r.status_code, r.json()


@pytest.fixture
def world(tmp_path: Path) -> Iterator[World]:
    settings = make_settings(tmp_path)
    engine = make_engine(settings)
    migrate.upgrade(engine)
    ids: dict[str, int] = {}
    with make_session_factory(engine)() as db:
        hashed = hash_password(PASSWORD)
        for name in ("alice", "bob", "carol"):
            db.add(User(username=name, password_hash=hashed))
        db.commit()
        alice, bob, carol = (
            db.scalar(select(User).where(User.username == n)) for n in ("alice", "bob", "carol")
        )
        assert alice and bob and carol
        for user in (alice, bob, carol):
            ids[f"{user.username}-personal"] = spaces.ensure_personal_space(db, user).id
        home = spaces.create_shared(db, alice, "Home", [bob.id])
        spaces.accept(db, home.id, bob)
        ids["home"] = home.id
        viewing = spaces.create_shared(db, alice, "Look only", [])
        spaces.add_member(db, viewing, alice, bob.id, role="viewer")
        spaces.accept(db, viewing.id, bob)
        ids["viewer"] = viewing.id
        ids["invited"] = spaces.create_shared(db, alice, "Pending", [bob.id]).id
        ids["foreign"] = spaces.create_shared(db, carol, "Carol's", []).id
        old = spaces.create_shared(db, alice, "Old", [bob.id])
        spaces.accept(db, old.id, bob)
        spaces.archive(db, old, alice)
        ids["archived"] = old.id
    engine.dispose()
    with TestClient(create_app(settings, eps=[SPACEY])) as client:
        yield World(client, ids)


def test_no_header_is_the_private_space(world: World) -> None:
    world.login("bob")
    status, body = world.get(None)
    assert status == 200
    assert body == {
        "space_id": world.ids["bob-personal"],
        "kind": "personal",
        "role": "manager",
        "can_write": True,
        "bound": world.ids["bob-personal"],
    }
    assert world.post(None)[0] == 200


def test_own_shared_space(world: World) -> None:
    world.login("bob")
    status, body = world.get(str(world.ids["home"]))
    assert status == 200
    assert body == {
        "space_id": world.ids["home"],
        "kind": "shared",
        "role": "editor",
        "can_write": True,
        "bound": world.ids["home"],
    }
    assert world.post(str(world.ids["home"]))[0] == 200


def test_own_personal_space_by_header(world: World) -> None:
    world.login("bob")
    assert world.get(str(world.ids["bob-personal"]))[0] == 200


@pytest.mark.parametrize(
    "space", ["foreign", "archived", "invited", "alice-personal", "carol-personal"]
)
def test_spaces_that_are_not_yours_are_404(world: World, space: str) -> None:
    world.login("bob")
    for answer in (world.get(str(world.ids[space])), world.post(str(world.ids[space]))):
        assert answer == (404, {"detail": "space_not_found"})


@pytest.mark.parametrize("junk", ["", "abc", "1.0", "-1", "0x1", "1 2", "9" * 40, "0", "99999"])
def test_junk_header_is_404(world: World, junk: str) -> None:
    world.login("bob")
    assert world.get(junk) == (404, {"detail": "space_not_found"})


def test_viewer_reads_but_cannot_write(world: World) -> None:
    world.login("bob")
    status, body = world.get(str(world.ids["viewer"]))
    assert status == 200
    assert isinstance(body, dict)
    assert body["role"] == "viewer"
    assert body["can_write"] is False
    assert world.post(str(world.ids["viewer"])) == (403, {"detail": "read_only"})


def test_personal_scope_ignores_the_header(world: World) -> None:
    world.login("bob")
    status, body = world.get(str(world.ids["home"]), "/api/spacey/personal")
    assert status == 200
    assert isinstance(body, dict)
    assert body["space_id"] == world.ids["bob-personal"]


def test_no_login_is_401(world: World) -> None:
    world.client.cookies.clear()
    assert world.get(None)[0] == 401


def test_personal_scope_makes_a_missing_private_space(world: World, tmp_path: Path) -> None:
    factory = world.client.app.state.session_factory  # type: ignore[attr-defined]
    with factory() as db:
        assert isinstance(db, Session)
        dave = User(username="dave", password_hash=hash_password(PASSWORD))
        db.add(dave)
        db.commit()
        dave_id = dave.id
    world.login("dave")
    status, body = world.get(None, "/api/spacey/personal")
    assert status == 200
    with factory() as db:
        space = db.scalar(select(Space).where(Space.owner_user_id == dave_id))
        assert space is not None
        assert isinstance(body, dict)
        assert body["space_id"] == space.id
        member = db.get(SpaceMember, (space.id, dave_id))
        assert member is not None
        assert (member.role, member.status) == ("manager", "active")


def test_scope_error_is_a_bare_500(world: World, caplog: pytest.LogCaptureFixture) -> None:
    world.login("bob")
    with caplog.at_level(logging.ERROR):
        r = world.client.get("/api/spacey/broken")
    assert (r.status_code, r.json()) == (500, {"detail": "internal"})
    assert "ScopeError" in caplog.text
    assert "/api/spacey/broken" in caplog.text
    assert "secret-row-content" not in caplog.text
