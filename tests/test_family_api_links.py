"""Join and reset links: once only, expiry, revoking, races, rate limits, never stored in plain."""

import logging
import threading
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from homehub.app import RedactLinkTokens
from homehub.core import invites, spaces
from homehub.core.models import AuditEvent, Invite, User
from homehub.core.security import utcnow
from tests.test_family_api_support import NEW_PASSWORD, PASSWORD, Hub, detail


@pytest.fixture
def hub(tmp_path: Path) -> Hub:
    return Hub(tmp_path)


def make_join(hub: Hub) -> tuple[int, str]:
    r = hub.login("kira").post("/api/household/invites")
    assert r.status_code == 201
    body = r.json()
    assert body["path"] == f"/join/{body['token']}"
    return body["id"], body["token"]


def make_reset(hub: Hub, username: str) -> str:
    uid = hub.user(username).id
    r = hub.login("kira").post(f"/api/household/people/{uid}/reset-link")
    assert r.status_code == 201
    token: str = r.json()["token"]
    return token


def join(client: TestClient, token: str, username: str = "ana", **extra: str) -> Any:
    body = {"username": username, "password": PASSWORD, **extra}
    return client.post(f"/api/auth/invites/{token}/accept", json=body)


def users(hub: Hub) -> list[str]:
    with hub.factory() as db:
        return list(db.scalars(select(User.username).order_by(User.id)))


def test_happy_join(hub: Hub) -> None:
    _, token = make_join(hub)
    client = hub.anon()
    assert client.get(f"/api/auth/invites/{token}").json() == {"kind": "join", "username": None}
    mark = hub.last_audit_id()
    r = client.post(
        f"/api/auth/invites/{token}/accept",
        json={"username": "ana", "password": PASSWORD, "display_name": "Ana"},
    )
    assert r.status_code == 201
    me = r.json()
    assert (me["username"], me["display_name"], me["role"]) == ("ana", "Ana", "adult")
    assert [s["kind"] for s in me["spaces"]] == ["personal"]
    # Logged in: the cookie works.
    assert client.get("/api/auth/me").json()["username"] == "ana"
    assert hub.actions_since(mark) == ["person_joined"]
    with hub.factory() as db:
        ana = db.scalar(select(User).where(User.username == "ana"))
        assert ana is not None
        assert spaces.personal_space_id(db, ana.id) is not None
    # The owner's list shows who used it.
    listed = hub.login("kira").get("/api/household/invites").json()
    assert listed[0]["username"] == "ana" and listed[0]["used_at"] is not None


def test_second_use_is_404(hub: Hub) -> None:
    _, token = make_join(hub)
    assert join(hub.anon(), token).status_code == 201
    r = join(hub.anon(), token, username="bo")
    assert (r.status_code, detail(r)) == (404, "invite_not_found")
    assert hub.anon().get(f"/api/auth/invites/{token}").status_code == 404
    assert users(hub) == ["kira", "ana"]


def test_expired_link_is_404(hub: Hub) -> None:
    invite_id, token = make_join(hub)
    with hub.factory() as db:
        db.execute(
            update(Invite)
            .where(Invite.id == invite_id)
            .values(expires_at=utcnow() - timedelta(seconds=1))
        )
        db.commit()
    assert hub.anon().get(f"/api/auth/invites/{token}").status_code == 404
    assert join(hub.anon(), token).status_code == 404


def test_revoked_link_is_404(hub: Hub) -> None:
    invite_id, token = make_join(hub)
    owner = hub.login("kira")
    mark = hub.last_audit_id()
    assert owner.delete(f"/api/household/invites/{invite_id}").status_code == 204
    assert owner.delete(f"/api/household/invites/{invite_id}").status_code == 204  # no-op
    assert hub.actions_since(mark) == ["invite_revoked"]
    assert hub.anon().get(f"/api/auth/invites/{token}").status_code == 404
    assert join(hub.anon(), token).status_code == 404


def test_revoke_answers(hub: Hub) -> None:
    owner = hub.login("kira")
    r = owner.delete("/api/household/invites/999")
    assert (r.status_code, detail(r)) == (404, "invite_not_found")
    invite_id, token = make_join(hub)
    join(hub.anon(), token)
    r = owner.delete(f"/api/household/invites/{invite_id}")
    assert (r.status_code, detail(r)) == (409, "invite_used")


def test_taken_username_is_409_and_the_link_still_works(hub: Hub) -> None:
    hub.add_user("ana")
    _, token = make_join(hub)
    r = join(hub.anon(), token, username="ana")
    assert (r.status_code, detail(r)) == (409, "username_taken")
    assert join(hub.anon(), token, username="bo").status_code == 201


@pytest.mark.parametrize(
    "body",
    [
        {"username": "A", "password": PASSWORD},
        {"username": "Ana", "password": PASSWORD},
        {"username": "-ana", "password": PASSWORD},
        {"username": "a" * 33, "password": PASSWORD},
        {"username": "an a", "password": PASSWORD},
        {"username": "ana", "password": "short"},
        {"username": "ana", "password": "x" * 1025},
        {"username": "ana", "password": PASSWORD, "role": "owner"},
        {"username": "ana", "password": PASSWORD, "display_name": ""},
        {"password": PASSWORD},  # a reset body on a join link
        {},
    ],
)
def test_bad_join_bodies_are_422(hub: Hub, body: dict[str, str]) -> None:
    _, token = make_join(hub)
    r = hub.anon().post(f"/api/auth/invites/{token}/accept", json=body)
    assert r.status_code == 422
    assert users(hub) == ["kira"]
    assert join(hub.anon(), token).status_code == 201


def test_two_accepts_racing_make_one_user(hub: Hub) -> None:
    _, token = make_join(hub)
    barrier = threading.Barrier(4)
    codes: list[int] = []

    def racer(name: str) -> None:
        client = hub.anon()
        barrier.wait()
        codes.append(join(client, token, username=name).status_code)

    threads = [threading.Thread(target=racer, args=(f"racer{i}",)) for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(codes) == [201, 404, 404, 404]
    assert len(users(hub)) == 2


def test_consume_has_one_winner_across_sessions(hub: Hub) -> None:
    _, token = make_join(hub)
    with hub.factory() as first, hub.factory() as second:
        a, b = invites.find_open(first, token), invites.find_open(second, token)
        assert a is not None and b is not None
        assert invites.consume(first, a) is True
        first.commit()
        assert invites.consume(second, b) is False
        second.rollback()


def test_reset_ends_all_sessions_and_logs_the_person_in(hub: Hub) -> None:
    hub.add_user("ana")
    phone, laptop = hub.login("ana"), hub.login("ana")
    token = make_reset(hub, "ana")
    client = hub.anon()
    assert client.get(f"/api/auth/invites/{token}").json() == {"kind": "reset", "username": "ana"}
    mark = hub.last_audit_id()
    r = client.post(f"/api/auth/invites/{token}/accept", json={"password": NEW_PASSWORD})
    assert r.status_code == 200
    assert r.json()["username"] == "ana"
    assert client.get("/api/auth/me").json()["username"] == "ana"
    assert phone.get("/api/auth/me").status_code == 401
    assert laptop.get("/api/auth/me").status_code == 401
    lines = [a for a in hub.audit() if a.id > mark]
    assert [(a.action, a.actor_user_id, a.subject_user_id) for a in lines] == [
        ("password_reset_used", None, hub.user("ana").id)
    ]
    hub.login("ana", NEW_PASSWORD)
    # Ana reads it in her own log.
    log = client.get("/api/auth/security-log").json()
    assert [x["action"] for x in log][:2] == ["password_reset_used", "reset_link_made"]
    assert log[0]["actor"] == "system"


def test_a_new_reset_link_revokes_the_older_one(hub: Hub) -> None:
    hub.add_user("ana")
    old = make_reset(hub, "ana")
    new = make_reset(hub, "ana")
    assert hub.anon().get(f"/api/auth/invites/{old}").status_code == 404
    assert hub.anon().get(f"/api/auth/invites/{new}").status_code == 200


def test_reset_with_a_join_body_is_422(hub: Hub) -> None:
    hub.add_user("ana")
    token = make_reset(hub, "ana")
    assert join(hub.anon(), token, username="bo").status_code == 422
    assert users(hub) == ["kira", "ana"]


def test_reset_for_an_inactive_person_is_404(hub: Hub) -> None:
    hub.add_user("ana")
    token = make_reset(hub, "ana")
    owner = hub.login("kira")
    owner.patch(f"/api/household/people/{hub.user('ana').id}", json={"is_active": False})
    r = hub.anon().get(f"/api/auth/invites/{token}")
    assert (r.status_code, detail(r)) == (404, "invite_not_found")
    r = hub.anon().post(f"/api/auth/invites/{token}/accept", json={"password": NEW_PASSWORD})
    assert r.status_code == 404


def test_reset_link_for_nobody_is_404(hub: Hub) -> None:
    r = hub.login("kira").post("/api/household/people/999/reset-link")
    assert (r.status_code, detail(r)) == (404, "no_such_user")


@pytest.mark.parametrize("token", ["nope", "x" * 43, "x" * 500])
def test_unknown_tokens_are_404(hub: Hub, token: str) -> None:
    r = hub.anon().get(f"/api/auth/invites/{token}")
    assert (r.status_code, detail(r)) == (404, "invite_not_found")
    r = hub.anon().post(f"/api/auth/invites/{token}/accept", json={"password": NEW_PASSWORD})
    assert (r.status_code, detail(r)) == (404, "invite_not_found")


def test_list_puts_open_links_first_and_never_shows_a_token(hub: Hub) -> None:
    hub.add_user("ana")
    first_id, first = make_join(hub)
    join(hub.anon(), first, username="bo")
    second_id, second = make_join(hub)
    reset = make_reset(hub, "ana")
    r = hub.login("kira").get("/api/household/invites")
    listed = r.json()
    assert [(x["kind"], x["username"]) for x in listed] == [
        ("reset", "ana"),
        ("join", None),
        ("join", "bo"),
    ]
    assert listed[1]["id"] == second_id and listed[2]["id"] == first_id
    assert set(listed[0]) == {
        "id",
        "kind",
        "username",
        "created_at",
        "expires_at",
        "used_at",
        "revoked_at",
    }
    for token in (first, second, reset):
        assert token not in r.text


def test_tokens_are_only_stored_hashed_and_never_logged_or_audited(
    hub: Hub, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    hub.add_user("ana")
    _, join_token = make_join(hub)
    reset_token = make_reset(hub, "ana")
    client = hub.anon()
    client.get(f"/api/auth/invites/{join_token}")
    join(client, join_token, username="bo")
    client.post(f"/api/auth/invites/{reset_token}/accept", json={"password": NEW_PASSWORD})
    tokens = (join_token, reset_token)
    # httpx is the test's own client (the browser in real life); it logs the URL it asked for.
    server = [r for r in caplog.records if not r.name.startswith(("httpx", "httpcore"))]
    assert server  # the Hub did log something
    for record in server:
        for token in tokens:
            assert token not in record.getMessage()
    with hub.factory() as db:
        for row in db.scalars(select(AuditEvent)):
            for token in tokens:
                assert token not in f"{row.action} {row.detail}"
        hashes = set(db.scalars(select(Invite.token_hash)))
        assert hashes == {invites.digest(t) for t in tokens}
        assert not hashes & set(tokens)


def test_the_access_log_filter_hides_link_tokens() -> None:
    record = logging.LogRecord(
        "uvicorn.access",
        logging.INFO,
        __file__,
        1,
        '%s - "%s %s HTTP/%s" %d',
        ("1.2.3.4:5", "GET", "/join/SECRET-token_x?a=1", "1.1", 200),
        None,
    )
    RedactLinkTokens().filter(record)
    assert "SECRET" not in record.getMessage()
    assert "/join/***?a=1" in record.getMessage()
    record.args = ("1.2.3.4:5", "POST", "/api/auth/invites/SECRET/accept", "1.1", 201)
    RedactLinkTokens().filter(record)
    assert record.getMessage().endswith('"POST /api/auth/invites/***/accept HTTP/1.1" 201')


@pytest.mark.parametrize("route", ["read", "accept"])
def test_public_link_routes_are_rate_limited(tmp_path: Path, route: str) -> None:
    hub = Hub(tmp_path, login_rate_limit=3)
    client = hub.anon()

    def call() -> Any:
        if route == "read":
            return client.get("/api/auth/invites/unknown")
        return client.post("/api/auth/invites/unknown/accept", json={"password": NEW_PASSWORD})

    for _ in range(3):
        assert call().status_code == 404
    r = call()
    assert r.status_code == 429
    assert int(r.headers["retry-after"]) >= 1


def test_accept_is_rate_limited_before_the_body_is_read(tmp_path: Path) -> None:
    hub = Hub(tmp_path, login_rate_limit=2)
    client = hub.anon()
    for _ in range(2):
        assert client.post("/api/auth/invites/x/accept", json={}).status_code == 422
    assert client.post("/api/auth/invites/x/accept", json={}).status_code == 429


def test_invite_ttl_follows_the_setting(tmp_path: Path) -> None:
    hub = Hub(tmp_path, invite_ttl_hours=2, reset_ttl_hours=1)
    hub.add_user("ana")
    owner = hub.login("kira")
    before = utcnow()
    made = owner.post("/api/household/invites").json()
    reset = owner.post(f"/api/household/people/{hub.user('ana').id}/reset-link").json()
    with hub.factory() as db:
        join_row = db.get_one(Invite, made["id"])
        reset_row = db.get_one(Invite, reset["id"])
        assert timedelta(hours=2) - (join_row.expires_at - before) < timedelta(minutes=1)
        assert timedelta(hours=1) - (reset_row.expires_at - before) < timedelta(minutes=1)
