"""People, module access and the owner's security log."""

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from homehub.core import spaces
from homehub.core.models import User
from tests.test_family_api_support import (
    PASSWORD,
    STANDARD_EPS,
    Hub,
    detail,
)


@pytest.fixture
def hub(tmp_path: Path) -> Hub:
    return Hub(tmp_path, eps=STANDARD_EPS)


OWNER_ROUTES: list[tuple[str, str, dict[str, object] | None]] = [
    ("POST", "/api/household/invites", None),
    ("GET", "/api/household/invites", None),
    ("DELETE", "/api/household/invites/1", None),
    ("POST", "/api/household/people/{id}/reset-link", None),
    ("PATCH", "/api/household/people/{id}", {"display_name": "X"}),
    ("GET", "/api/household/modules", None),
    ("PUT", "/api/household/people/{id}/modules", {"modules": []}),
    ("GET", "/api/household/audit", None),
]


def test_every_owner_route_is_403_owner_only_for_an_adult(hub: Hub) -> None:
    ana_id = hub.add_user("ana")
    ana = hub.login("ana")
    # An open link exists, so DELETE /invites/1 would succeed for the owner.
    assert hub.login("kira").post("/api/household/invites").status_code == 201
    mark = hub.last_audit_id()
    for method, path, body in OWNER_ROUTES:
        r = ana.request(method, path.format(id=ana_id), json=body)
        assert (r.status_code, detail(r)) == (403, "owner_only"), (method, path)
    for method, path, body in OWNER_ROUTES:
        r = hub.anon().request(method, path.format(id=ana_id), json=body)
        assert r.status_code == 401, (method, path)
    assert hub.actions_since(mark) == []


def test_owner_sees_everyone_an_adult_sees_active_people_only(hub: Hub) -> None:
    hub.add_user("ana", display_name="Ana")
    hub.add_user("gone", active=False)
    everyone = hub.login("kira").get("/api/household/people").json()
    assert [(p["username"], p["display_name"], p["role"], p["is_active"]) for p in everyone] == [
        ("kira", "Kira Moon", "owner", True),
        ("ana", "Ana", "adult", True),
        ("gone", "gone", "adult", False),
    ]
    seen = hub.login("ana").get("/api/household/people").json()
    assert [p["username"] for p in seen] == ["kira", "ana"]
    assert set(seen[0]) == {"id", "username", "display_name", "role", "is_active"}


def test_deactivating_ends_sessions_and_login_fails(hub: Hub) -> None:
    ana_id = hub.add_user("ana")
    ana = hub.login("ana")
    owner = hub.login("kira")
    mark = hub.last_audit_id()
    r = owner.patch(f"/api/household/people/{ana_id}", json={"is_active": False})
    assert r.status_code == 200 and r.json()["is_active"] is False
    assert ana.get("/api/auth/me").status_code == 401
    r = hub.anon().post("/api/auth/login", json={"username": "ana", "password": PASSWORD})
    assert r.status_code == 401
    assert owner.patch(f"/api/household/people/{ana_id}", json={"is_active": True}).json()[
        "is_active"
    ]
    hub.login("ana")
    assert hub.actions_since(mark) == ["person_deactivated", "person_reactivated"]


def test_the_owner_cannot_be_deactivated(hub: Hub) -> None:
    owner = hub.login("kira")
    r = owner.patch(f"/api/household/people/{hub.owner_id}", json={"is_active": False})
    assert (r.status_code, detail(r)) == (409, "owner_stays")
    assert owner.get("/api/auth/me").status_code == 200


def test_rename_a_person_and_unknown_people(hub: Hub) -> None:
    ana_id = hub.add_user("ana")
    owner = hub.login("kira")
    mark = hub.last_audit_id()
    r = owner.patch(f"/api/household/people/{ana_id}", json={"display_name": "Ana"})
    assert r.json()["display_name"] == "Ana"
    owner.patch(f"/api/household/people/{ana_id}", json={"display_name": "Ana"})  # no change
    assert hub.actions_since(mark) == ["person_renamed"]
    r = owner.patch("/api/household/people/999", json={"display_name": "X"})
    assert (r.status_code, detail(r)) == (404, "no_such_user")


@pytest.mark.parametrize(
    "body", [{"role": "owner"}, {"id": 5}, {"username": "x"}, {"display_name": "\x00"}]
)
def test_person_patch_refuses_other_fields(hub: Hub, body: dict[str, object]) -> None:
    ana_id = hub.add_user("ana")
    r = hub.login("kira").patch(f"/api/household/people/{ana_id}", json=body)
    assert r.status_code == 422
    assert hub.user("ana").role == "adult"


# --- module access ----------------------------------------------------------------------------


def test_modules_list(hub: Hub) -> None:
    ana_id = hub.add_user("ana")
    owner = hub.login("kira")
    owner.put(f"/api/household/people/{ana_id}/modules", json={"modules": ["famgrant"]})
    listed = owner.get("/api/household/modules").json()
    assert listed == [
        {
            "name": "famgrant",
            "access": "grant",
            "spaces": "none",
            "grantable": True,
            "granted_to": [ana_id],
        },
        {
            "name": "famopen",
            "access": "all",
            "spaces": "shared",
            "grantable": True,
            "granted_to": [],
        },
        {
            "name": "famsealed",
            "access": "grant",
            "spaces": "none",
            "grantable": False,
            "granted_to": [],
        },
        {
            "name": "famsilent",
            "access": "grant",
            "spaces": "none",
            "grantable": True,
            "granted_to": [],
        },
    ]


def test_a_grant_opens_the_module_and_taking_it_closes_it(hub: Hub) -> None:
    ana_id = hub.add_user("ana")
    ana = hub.login("ana")
    owner = hub.login("kira")
    assert ana.get("/api/famgrant/ping").status_code == 403
    mark = hub.last_audit_id()
    r = owner.put(f"/api/household/people/{ana_id}/modules", json={"modules": ["famgrant"]})
    assert r.status_code == 200 and r.json() == ["famgrant"]
    assert ana.get("/api/famgrant/ping").status_code == 200
    assert [m["name"] for m in ana.get("/api/auth/me").json()["modules"]] == [
        "famgrant",
        "famopen",
    ]
    owner.put(f"/api/household/people/{ana_id}/modules", json={"modules": ["famgrant"]})  # same
    assert owner.put(f"/api/household/people/{ana_id}/modules", json={"modules": []}).json() == []
    assert ana.get("/api/famgrant/ping").status_code == 403
    assert [m["name"] for m in ana.get("/api/auth/me").json()["modules"]] == ["famopen"]
    lines = [a for a in hub.audit() if a.id > mark]
    assert [(a.action, a.subject_user_id, a.detail) for a in lines] == [
        ("modules_changed", ana_id, "famgrant"),
        ("modules_changed", ana_id, None),
    ]


@pytest.mark.parametrize("names", [["famsealed"], ["famopen"], ["nope"], ["famgrant", "nope"]])
def test_only_grantable_loaded_modules_can_be_granted(hub: Hub, names: list[str]) -> None:
    ana_id = hub.add_user("ana")
    r = hub.login("kira").put(f"/api/household/people/{ana_id}/modules", json={"modules": names})
    assert (r.status_code, detail(r)) == (422, "bad_module")
    assert hub.login("ana").get("/api/famsealed/ping").status_code == 403


def test_the_owner_needs_no_grants(hub: Hub) -> None:
    owner = hub.login("kira")
    r = owner.put(f"/api/household/people/{hub.owner_id}/modules", json={"modules": []})
    assert (r.status_code, detail(r)) == (409, "owner_has_all")
    r = owner.put("/api/household/people/999/modules", json={"modules": []})
    assert (r.status_code, detail(r)) == (404, "no_such_user")


# --- audit ------------------------------------------------------------------------------------


def test_owner_reads_the_whole_log_newest_first_with_names(hub: Hub) -> None:
    ana_id = hub.add_user("ana", display_name="Ana")
    owner = hub.login("kira")
    with hub.factory() as db:
        ana = db.get_one(User, ana_id)
        home = spaces.create_shared(db, ana, "Home", [hub.owner_id])
    owner.patch(f"/api/household/people/{ana_id}", json={"display_name": "Ana L"})
    lines = owner.get("/api/household/audit").json()
    assert [(x["action"], x["actor"], x["subject"], x["space"]) for x in lines] == [
        ("person_renamed", "Kira Moon", "Ana L", None),
        ("member_invited", "Ana L", "Kira Moon", "Home"),
        ("space_created", "Ana L", None, "Home"),
    ]
    assert lines[0]["detail"] == "Ana L"
    assert home.id
    older = owner.get(f"/api/household/audit?before_id={lines[0]['id']}&limit=1").json()
    assert [x["action"] for x in older] == ["member_invited"]


@pytest.mark.parametrize("query", ["limit=0", "limit=201", "before_id=x", "limit=abc"])
def test_audit_query_limits(hub: Hub, query: str) -> None:
    assert hub.login("kira").get(f"/api/household/audit?{query}").status_code == 422


def test_audit_limit_caps_the_answer(hub: Hub) -> None:
    owner = hub.login("kira")
    for i in range(5):
        owner.patch("/api/auth/profile", json={"display_name": f"K{i}"})
    assert len(owner.get("/api/household/audit?limit=3").json()) == 3
    assert len(owner.get("/api/household/audit").json()) == 5


def test_each_household_action_leaves_one_line(hub: Hub) -> None:
    ana_id = hub.add_user("ana")
    owner = hub.login("kira")
    steps: list[tuple[Callable[[], Any], str]] = [
        (lambda: owner.post("/api/household/invites"), "invite_made"),
        (lambda: owner.delete("/api/household/invites/1"), "invite_revoked"),
        (lambda: owner.post(f"/api/household/people/{ana_id}/reset-link"), "reset_link_made"),
        (
            lambda: owner.patch(f"/api/household/people/{ana_id}", json={"display_name": "A"}),
            "person_renamed",
        ),
        (
            lambda: owner.patch(f"/api/household/people/{ana_id}", json={"is_active": False}),
            "person_deactivated",
        ),
        (
            lambda: owner.patch(f"/api/household/people/{ana_id}", json={"is_active": True}),
            "person_reactivated",
        ),
        (
            lambda: owner.put(
                f"/api/household/people/{ana_id}/modules", json={"modules": ["famgrant"]}
            ),
            "modules_changed",
        ),
    ]
    for step, action in steps:
        mark = hub.last_audit_id()
        assert step().status_code < 300, action
        assert hub.actions_since(mark) == [action]
