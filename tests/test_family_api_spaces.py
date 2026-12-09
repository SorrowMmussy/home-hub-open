"""Spaces over HTTP: every route for a manager, editor, viewer, invited person and stranger."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from homehub.core import spaces
from homehub.core.models import Space, User
from tests.test_family_api_support import Hub, detail


@dataclass
class Home:
    hub: Hub
    space_id: int
    ids: dict[str, int]

    def client(self, who: str) -> TestClient:
        return self.hub.login(who)


def make_home(tmp_path: Path) -> Home:
    """``Home`` managed by ana: ed (editor), vi (viewer), inv (invited), zed (stranger), new."""
    hub = Hub(tmp_path)
    ids = {name: hub.add_user(name) for name in ("ana", "ed", "vi", "inv", "zed", "new")}
    with hub.factory() as db:
        ana = db.get_one(User, ids["ana"])
        space = spaces.create_shared(db, ana, "Home", [ids["ed"], ids["inv"]])
        spaces.add_member(db, space, ana, ids["vi"], "viewer")
        spaces.accept(db, space.id, db.get_one(User, ids["ed"]))
        spaces.accept(db, space.id, db.get_one(User, ids["vi"]))
    return Home(hub, space.id, ids)


@pytest.fixture
def home(tmp_path: Path) -> Home:
    return make_home(tmp_path)


CALLERS = ("ana", "ed", "vi", "inv", "zed")


def run(home: Home, who: str, route: str) -> Any:
    c, sid, ids = home.client(who), home.space_id, home.ids
    if route == "rename":
        return c.patch(f"/api/spaces/{sid}", json={"name": "Casa"})
    if route == "archive":
        return c.delete(f"/api/spaces/{sid}")
    if route == "add":
        return c.post(f"/api/spaces/{sid}/members", json={"user_id": ids["new"]})
    if route == "role":
        return c.patch(f"/api/spaces/{sid}/members/{ids['ed']}", json={"role": "viewer"})
    if route == "remove_other":
        target = "vi" if who != "vi" else "ed"
        return c.delete(f"/api/spaces/{sid}/members/{ids[target]}")
    if route == "leave":
        return c.delete(f"/api/spaces/{sid}/members/{ids[who]}")
    if route == "accept":
        return c.post(f"/api/spaces/{sid}/accept")
    if route == "decline":
        return c.post(f"/api/spaces/{sid}/decline")
    raise AssertionError(route)


EXPECTED: dict[str, dict[str, tuple[int, str | None]]] = {
    "rename": {
        "ana": (200, None),
        "ed": (403, "not_manager"),
        "vi": (403, "not_manager"),
        "inv": (404, "space_not_found"),
    },
    "archive": {
        "ana": (204, None),
        "ed": (403, "not_manager"),
        "vi": (403, "not_manager"),
        "inv": (404, "space_not_found"),
    },
    "add": {
        "ana": (201, None),
        "ed": (403, "not_manager"),
        "vi": (403, "not_manager"),
        "inv": (404, "space_not_found"),
    },
    "role": {
        "ana": (200, None),
        "ed": (403, "not_manager"),
        "vi": (403, "not_manager"),
        "inv": (404, "space_not_found"),
    },
    "remove_other": {
        "ana": (204, None),
        "ed": (403, "not_manager"),
        "vi": (403, "not_manager"),
        "inv": (404, "space_not_found"),
    },
    "leave": {"ana": (204, None), "ed": (204, None), "vi": (204, None), "inv": (204, None)},
    "accept": {
        "ana": (409, "not_invited"),
        "ed": (409, "not_invited"),
        "vi": (409, "not_invited"),
        "inv": (200, None),
    },
    "decline": {
        "ana": (409, "not_invited"),
        "ed": (409, "not_invited"),
        "vi": (409, "not_invited"),
        "inv": (204, None),
    },
}
for _answers in EXPECTED.values():
    _answers["zed"] = (404, "space_not_found")

CASES = [(route, who) for route in EXPECTED for who in CALLERS]


@pytest.mark.parametrize(("route", "who"), CASES)
def test_route_by_caller(tmp_path: Path, route: str, who: str) -> None:
    home = make_home(tmp_path)
    mark = home.hub.last_audit_id()
    r = run(home, who, route)
    want_status, want_detail = EXPECTED[route][who]
    assert r.status_code == want_status, r.text
    if want_detail is not None:
        assert detail(r) == want_detail
    changed = home.hub.actions_since(mark)
    if want_status >= 400:
        assert changed == []
    else:
        assert changed  # every change is audited


def test_list_by_caller(home: Home) -> None:
    for who in ("ana", "ed", "vi"):
        body = home.client(who).get("/api/spaces").json()
        assert [s["kind"] for s in body["spaces"]] == ["personal", "shared"]
        assert body["invites"] == []
        shared = body["spaces"][1]
        assert shared["id"] == home.space_id
        assert shared["can_write"] is (who != "vi")
        assert {m["user_id"] for m in shared["members"]} == {
            home.ids[n] for n in ("ana", "ed", "vi", "inv")
        }
    invited = home.client("inv").get("/api/spaces").json()
    assert [s["kind"] for s in invited["spaces"]] == ["personal"]
    assert invited["invites"] == [{"space_id": home.space_id, "name": "Home", "invited_by": "ana"}]
    stranger = home.client("zed").get("/api/spaces").json()
    assert [s["kind"] for s in stranger["spaces"]] == ["personal"]
    assert stranger["invites"] == []
    assert home.hub.anon().get("/api/spaces").status_code == 401


def test_answers_carry_the_space(home: Home) -> None:
    ana = home.client("ana")
    r = ana.patch(f"/api/spaces/{home.space_id}", json={"name": "  Casa "})
    assert (r.json()["name"], r.json()["role"]) == ("Casa", "manager")
    r = ana.post(
        f"/api/spaces/{home.space_id}/members", json={"user_id": home.ids["new"], "role": "viewer"}
    )
    assert r.status_code == 201
    added = [m for m in r.json()["members"] if m["user_id"] == home.ids["new"]]
    assert added == [
        {"user_id": home.ids["new"], "display_name": "new", "role": "viewer", "status": "invited"}
    ]
    r = home.client("inv").post(f"/api/spaces/{home.space_id}/accept")
    assert (r.json()["role"], r.json()["can_write"]) == ("editor", True)


def test_create_a_shared_space(home: Home) -> None:
    zed = home.client("zed")
    r = zed.post("/api/spaces", json={"name": "Trip", "member_ids": [home.ids["ana"]]})
    assert r.status_code == 201
    body = r.json()
    assert (body["kind"], body["name"], body["role"], body["can_write"]) == (
        "shared",
        "Trip",
        "manager",
        True,
    )
    assert sorted((m["user_id"], m["status"]) for m in body["members"]) == sorted(
        [(home.ids["zed"], "active"), (home.ids["ana"], "invited")]
    )
    assert zed.post("/api/spaces", json={"name": "Solo"}).status_code == 201


@pytest.mark.parametrize(
    ("body", "code"),
    [
        ({"name": "  "}, "bad_name"),
        ({"name": "x" * 65}, "bad_name"),
        ({"name": "Trip", "member_ids": [999]}, "bad_member"),
    ],
)
def test_create_refusals(home: Home, body: dict[str, object], code: str) -> None:
    r = home.client("zed").post("/api/spaces", json=body)
    assert (r.status_code, detail(r)) == (422, code)


@pytest.mark.parametrize(
    "body",
    [
        {"name": "Trip", "space_id": 1},
        {"name": "Trip", "id": 1},
        {"name": "Trip", "kind": "personal"},
        {"name": "Trip", "member_ids": [2**63]},
        {},
    ],
)
def test_create_refuses_extra_fields(home: Home, body: dict[str, object]) -> None:
    assert home.client("zed").post("/api/spaces", json=body).status_code == 422


def test_create_with_self_or_inactive_member(home: Home) -> None:
    gone = home.hub.add_user("gone", active=False)
    zed = home.client("zed")
    for member in (home.ids["zed"], gone):
        r = zed.post("/api/spaces", json={"name": "Trip", "member_ids": [member]})
        assert (r.status_code, detail(r)) == (422, "bad_member")


def test_member_bodies_refuse_extra_fields_and_bad_roles(home: Home) -> None:
    ana, sid = home.client("ana"), home.space_id
    for body in (
        {"user_id": home.ids["new"], "role": "manager"},
        {"user_id": home.ids["new"], "status": "active"},
        {"user_id": home.ids["new"], "space_id": 9},
    ):
        assert ana.post(f"/api/spaces/{sid}/members", json=body).status_code == 422
    for role_body in ({"role": "owner"}, {"role": "editor", "status": "active"}):
        url = f"/api/spaces/{sid}/members/{home.ids['ed']}"
        assert ana.patch(url, json=role_body).status_code == 422


def test_someone_elses_private_space_is_404_on_every_route(home: Home) -> None:
    with home.hub.factory() as db:
        private = spaces.personal_space_id(db, home.ids["ana"])
    assert private is not None
    zed = home.client("zed")
    for r in (
        zed.patch(f"/api/spaces/{private}", json={"name": "Mine"}),
        zed.delete(f"/api/spaces/{private}"),
        zed.post(f"/api/spaces/{private}/members", json={"user_id": home.ids["zed"]}),
        zed.patch(f"/api/spaces/{private}/members/{home.ids['ana']}", json={"role": "viewer"}),
        zed.delete(f"/api/spaces/{private}/members/{home.ids['ana']}"),
        zed.post(f"/api/spaces/{private}/accept"),
        zed.post(f"/api/spaces/{private}/decline"),
    ):
        assert (r.status_code, detail(r)) == (404, "space_not_found")


def test_own_private_space_cannot_be_shared_or_renamed(home: Home) -> None:
    with home.hub.factory() as db:
        private = spaces.personal_space_id(db, home.ids["ana"])
    ana = home.client("ana")
    r = ana.patch(f"/api/spaces/{private}", json={"name": "Mine"})
    assert (r.status_code, detail(r)) == (409, "personal_space")
    r = ana.post(f"/api/spaces/{private}/members", json={"user_id": home.ids["zed"]})
    assert (r.status_code, detail(r)) == (409, "personal_space")


def test_unknown_archived_and_huge_ids(home: Home) -> None:
    ana = home.client("ana")
    r = ana.patch("/api/spaces/9999", json={"name": "X"})
    assert (r.status_code, detail(r)) == (404, "space_not_found")
    assert ana.patch(f"/api/spaces/{2**63}", json={"name": "X"}).status_code == 422
    assert ana.delete(f"/api/spaces/{home.space_id}").status_code == 204
    for r in (
        ana.patch(f"/api/spaces/{home.space_id}", json={"name": "X"}),
        ana.delete(f"/api/spaces/{home.space_id}"),
        home.client("inv").post(f"/api/spaces/{home.space_id}/accept"),
    ):
        assert (r.status_code, detail(r)) == (404, "space_not_found")
    with home.hub.factory() as db:
        assert db.get_one(Space, home.space_id).archived_at is not None
    assert home.client("ed").get("/api/spaces").json()["spaces"][1:] == []


def test_manager_leaving_hands_over(home: Home) -> None:
    ana = home.client("ana")
    assert ana.delete(f"/api/spaces/{home.space_id}/members/{home.ids['ana']}").status_code == 204
    shared = home.client("ed").get("/api/spaces").json()["spaces"][1]
    assert shared["role"] == "manager"
    assert ana.get("/api/spaces").json()["spaces"][1:] == []
