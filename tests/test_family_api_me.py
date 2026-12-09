"""``me``, login, profile, password change and the personal security log."""

from pathlib import Path

import pytest
from sqlalchemy import func, select

from homehub.core import gate, spaces
from homehub.core.models import User, UserSession
from tests.test_family_api_support import (
    NEW_PASSWORD,
    PASSWORD,
    STANDARD_EPS,
    Hub,
    detail,
)


@pytest.fixture
def hub(tmp_path: Path) -> Hub:
    return Hub(tmp_path, eps=STANDARD_EPS)


def test_owner_me_has_every_module_and_a_private_space(hub: Hub) -> None:
    owner = hub.login("kira")
    me = owner.get("/api/auth/me").json()
    assert me["id"] == hub.owner_id
    assert (me["username"], me["display_name"], me["role"]) == ("kira", "Kira Moon", "owner")
    assert me["modules"] == [
        {"name": "famgrant", "spaces": "none"},
        {"name": "famopen", "spaces": "shared"},
        {"name": "famsealed", "spaces": "none"},
        {"name": "famsilent", "spaces": "none"},
    ]
    assert me["spaces"] == [
        {
            "id": me["spaces"][0]["id"],
            "kind": "personal",
            "name": "",
            "role": "manager",
            "can_write": True,
            "members": [],
        }
    ]
    assert me["space_invites"] == []


def test_adult_me_falls_back_to_username_and_follows_grants(hub: Hub) -> None:
    uid = hub.add_user("ana")
    ana = hub.login("ana")
    me = ana.get("/api/auth/me").json()
    assert (me["display_name"], me["role"]) == ("ana", "adult")
    assert [m["name"] for m in me["modules"]] == ["famopen"]
    with hub.factory() as db:
        gate.grant(db, uid, "famgrant", hub.owner_id)
        gate.grant(db, uid, "famsealed", hub.owner_id)  # not grantable: changes nothing
        db.commit()
    assert [m["name"] for m in ana.get("/api/auth/me").json()["modules"]] == [
        "famgrant",
        "famopen",
    ]


def test_login_returns_the_same_shape_as_me(hub: Hub) -> None:
    client = hub.anon()
    r = client.post("/api/auth/login", json={"username": "kira", "password": PASSWORD})
    assert r.status_code == 200
    assert r.json() == client.get("/api/auth/me").json()
    assert {"id", "username"} <= r.json().keys()


def test_me_shows_shared_spaces_with_members_and_invitations(hub: Hub) -> None:
    ana_id = hub.add_user("ana", display_name="Ana")
    bo_id = hub.add_user("bo")
    with hub.factory() as db:
        ana = db.get_one(User, ana_id)
        home = spaces.create_shared(db, ana, "Home", [hub.owner_id])
        trip = spaces.create_shared(db, ana, "Trip", [bo_id])
    owner = hub.login("kira")
    me = owner.get("/api/auth/me").json()
    assert [s["kind"] for s in me["spaces"]] == ["personal"]
    assert me["space_invites"] == [{"space_id": home.id, "name": "Home", "invited_by": "Ana"}]
    assert owner.post(f"/api/spaces/{home.id}/accept").status_code == 200
    me = owner.get("/api/auth/me").json()
    shared = me["spaces"][1]
    assert (shared["id"], shared["name"], shared["role"], shared["can_write"]) == (
        home.id,
        "Home",
        "editor",
        True,
    )
    assert sorted(shared["members"], key=lambda m: m["user_id"] != ana_id) == [
        {"user_id": ana_id, "display_name": "Ana", "role": "manager", "status": "active"},
        {
            "user_id": hub.owner_id,
            "display_name": "Kira Moon",
            "role": "editor",
            "status": "active",
        },
    ]
    # Trip is someone else's business: not listed in any form.
    assert trip.id not in [s["id"] for s in me["spaces"]]
    assert me["space_invites"] == []


def test_me_without_a_session_is_401(hub: Hub) -> None:
    assert hub.anon().get("/api/auth/me").status_code == 401


# --- profile ----------------------------------------------------------------------------------


def test_profile_changes_the_display_name(hub: Hub) -> None:
    hub.add_user("ana")
    ana = hub.login("ana")
    mark = hub.last_audit_id()
    r = ana.patch("/api/auth/profile", json={"display_name": "  Ana Lopez  "})
    assert r.status_code == 200
    assert r.json()["display_name"] == "Ana Lopez"
    assert hub.actions_since(mark) == ["person_renamed"]


@pytest.mark.parametrize(
    "body",
    [
        {"display_name": ""},
        {"display_name": "   "},
        {"display_name": "x" * 65},
        {"display_name": "bad\nname"},
        {"display_name": "tab\there"},
        {"display_name": "Ana", "role": "owner"},
        {"display_name": "Ana", "is_active": False},
        {},
    ],
)
def test_profile_refuses_bad_bodies(hub: Hub, body: dict[str, object]) -> None:
    hub.add_user("ana")
    ana = hub.login("ana")
    assert ana.patch("/api/auth/profile", json=body).status_code == 422
    assert hub.user("ana").role == "adult"


def test_profile_accepts_64_characters_and_emoji(hub: Hub) -> None:
    owner = hub.login("kira")
    name = "K" * 63 + "\N{PARTY POPPER}"
    assert owner.patch("/api/auth/profile", json={"display_name": name}).json()["display_name"] == (
        name
    )


# --- password ---------------------------------------------------------------------------------


def _sessions(hub: Hub, user_id: int) -> int:
    with hub.factory() as db:
        return (
            db.scalar(
                select(func.count()).select_from(UserSession).where(UserSession.user_id == user_id)
            )
            or 0
        )


def test_password_change_ends_the_other_sessions_only(hub: Hub) -> None:
    uid = hub.add_user("ana")
    phone, laptop = hub.login("ana"), hub.login("ana")
    mark = hub.last_audit_id()
    r = laptop.post(
        "/api/auth/password",
        json={"current_password": PASSWORD, "new_password": NEW_PASSWORD},
    )
    assert r.status_code == 204
    assert laptop.get("/api/auth/me").status_code == 200
    assert phone.get("/api/auth/me").status_code == 401
    assert _sessions(hub, uid) == 1
    assert hub.actions_since(mark) == ["password_changed"]
    assert (
        hub.anon()
        .post("/api/auth/login", json={"username": "ana", "password": PASSWORD})
        .status_code
        == 401
    )
    hub.login("ana", NEW_PASSWORD)


def test_wrong_current_password_is_403_not_401(hub: Hub) -> None:
    hub.add_user("ana")
    ana = hub.login("ana")
    r = ana.post(
        "/api/auth/password",
        json={"current_password": "not my password", "new_password": NEW_PASSWORD},
    )
    assert (r.status_code, detail(r)) == (403, "bad_password")
    assert ana.get("/api/auth/me").status_code == 200
    hub.login("ana")  # unchanged


@pytest.mark.parametrize("new", ["short", "x" * 11, "x" * 1025])
def test_new_password_length_is_checked(hub: Hub, new: str) -> None:
    hub.add_user("ana")
    ana = hub.login("ana")
    r = ana.post("/api/auth/password", json={"current_password": PASSWORD, "new_password": new})
    assert r.status_code == 422
    hub.login("ana")


def test_password_change_without_a_session_is_401(hub: Hub) -> None:
    r = hub.anon().post(
        "/api/auth/password", json={"current_password": PASSWORD, "new_password": NEW_PASSWORD}
    )
    assert r.status_code == 401


def test_password_change_is_rate_limited(tmp_path: Path) -> None:
    hub = Hub(tmp_path, login_rate_limit=3)
    owner = hub.login("kira")  # 1
    body = {"current_password": "wrong password", "new_password": NEW_PASSWORD}
    assert owner.post("/api/auth/password", json=body).status_code == 403  # 2
    assert owner.post("/api/auth/password", json=body).status_code == 403  # 3
    r = owner.post("/api/auth/password", json=body)
    assert r.status_code == 429
    assert int(r.headers["retry-after"]) >= 1


# --- security log -----------------------------------------------------------------------------


def test_security_log_shows_my_lines_only(hub: Hub) -> None:
    hub.add_user("ana")
    hub.add_user("bo")
    ana, bo = hub.login("ana"), hub.login("bo")
    ana.patch("/api/auth/profile", json={"display_name": "Ana"})
    bo.patch("/api/auth/profile", json={"display_name": "Bo"})
    ana.post(
        "/api/auth/password", json={"current_password": PASSWORD, "new_password": NEW_PASSWORD}
    )
    owner = hub.login("kira")
    bo_id = hub.user("bo").id
    assert owner.post(f"/api/household/people/{bo_id}/reset-link").status_code == 201

    lines = ana.get("/api/auth/security-log").json()
    assert [(x["action"], x["actor"], x["detail"]) for x in lines] == [
        ("password_changed", "Ana", None),
        ("person_renamed", "Ana", "Ana"),
    ]
    bo_lines = bo.get("/api/auth/security-log").json()
    assert [(x["action"], x["actor"]) for x in bo_lines] == [
        ("reset_link_made", "Kira Moon"),
        ("person_renamed", "Bo"),
    ]
    assert hub.anon().get("/api/auth/security-log").status_code == 401


def test_security_log_is_the_50_newest(hub: Hub) -> None:
    owner = hub.login("kira")
    for i in range(55):
        owner.patch("/api/auth/profile", json={"display_name": f"Kira {i}"})
    lines = owner.get("/api/auth/security-log").json()
    assert len(lines) == 50
    assert lines[0]["detail"] == "Kira 54"
