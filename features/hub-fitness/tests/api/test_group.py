"""``/api/fitness/group``: the owner's controls; the web side never calls Telegram."""

from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from homehub_fitness.models import Audit, BotChat, BotLinkCode, BotOutbox, Member
from homehub_fitness.services import group, members
from tests.conftest import OTHER, login

API = "/api/fitness/group"
NOW = datetime(2026, 11, 30, 7, 30)
GROUP_ID = -1001234567890


def _owner(factory: sessionmaker[Session], core_user_id: int = 1) -> int:
    with factory() as db:
        row = members.for_core_user(db, core_user_id, NOW)
        members.set_owner(db, row, NOW)
        db.add(BotChat(chat_id=GROUP_ID, title="Gym", kind="supergroup", allowed=True,
                       added_by=row.id, added_at=NOW))  # fmt: skip
        db.commit()
        return row.id


def _telegram_member(factory: sessionmaker[Session], tg: int, status: str = "pending") -> int:
    with factory() as db:
        row = members.create_telegram(
            db, tg_user_id=tg, display_name="Ann", now=NOW, status=status, consent_version="x"
        )
        db.commit()
        return row.id


def _as_bob(client: TestClient) -> TestClient:
    client.post("/api/auth/logout")
    return login(client, OTHER)


def test_owner_overview_shows_names_and_status_only(
    client: TestClient, factory: sessionmaker[Session]
) -> None:
    owner = _owner(factory)
    ann = _telegram_member(factory, 5002)
    with factory() as db:
        group.put_state(db, "me", {"id": 9, "username": "example_fit_bot"}, NOW)
        group.put_state(db, "heartbeat", {"instance": "a"}, NOW)
        db.commit()
    body = client.get(API).json()
    assert body["bot"] == {
        "configured": True, "running": True, "last_seen_at": "2026-11-30T07:30:00",
        "username": "example_fit_bot",
    }  # fmt: skip
    assert body["me"] == {"member_id": owner, "linked": False, "role": "owner"}
    assert [c["chat_id"] for c in body["chats"]] == [GROUP_ID]
    assert [(m["id"], m["status"]) for m in body["members"]] == [
        (owner, "active"),
        (ann, "pending"),
    ]
    assert set(body["members"][0]) == {
        "id", "name", "username", "status", "role", "hub", "telegram", "joined_at",
        "approved_at", "last_seen_at", "delete_after", "has_profile",
    }  # fmt: skip
    assert body["llm"] == {"mode": "off", "month_cost_eur": 0.0, "cap_eur": 0.0}


def test_bot_never_ran(client: TestClient, factory: sessionmaker[Session]) -> None:
    _owner(factory)
    bot = client.get(API).json()["bot"]
    assert bot == {"configured": False, "running": False, "last_seen_at": None, "username": None}


def test_non_owner_gets_403(client: TestClient, factory: sessionmaker[Session]) -> None:
    _owner(factory)
    ann = _telegram_member(factory, 5002)
    _as_bob(client)
    for method, path in (
        ("GET", API), ("POST", f"{API}/members/{ann}/approve"),
        ("POST", f"{API}/members/{ann}/decline"), ("POST", f"{API}/members/{ann}/remove"),
        ("PUT", f"{API}/chats/{GROUP_ID}"),
    ):  # fmt: skip
        r = client.request(method, path, json={"allowed": False})
        assert r.status_code == 403, (method, path, r.text)
        assert r.json()["detail"]["code"] == "not_owner"
    me = client.get(f"{API}/me").json()
    assert me == {"member_id": 2, "linked": False, "role": "member", "bot_username": None}
    with factory() as db:
        row = db.get(Member, ann)
        assert row is not None and row.status == "pending"


def test_approve_decline_remove(client: TestClient, factory: sessionmaker[Session]) -> None:
    owner = _owner(factory)
    a = _telegram_member(factory, 5002)
    b = _telegram_member(factory, 5003)
    r = client.post(f"{API}/members/{a}/approve")
    assert r.status_code == 200 and r.json()["status"] == "active"
    assert client.post(f"{API}/members/{a}/approve").json()["detail"]["code"] == "conflict"
    assert client.post(f"{API}/members/{a}/decline").status_code == 409
    r = client.post(f"{API}/members/{a}/remove")
    assert r.status_code == 200 and r.json()["status"] == "removed"
    assert r.json()["delete_after"] == "2026-12-30"
    assert client.post(f"{API}/members/{b}/decline").json()["status"] == "forgotten"
    assert client.post(f"{API}/members/{b}/approve").status_code == 404
    assert client.post(f"{API}/members/999999/approve").status_code == 404
    assert client.post(f"{API}/members/{owner}/remove").status_code == 409
    with factory() as db:
        notices = [(o.chat_id, o.method, o.payload) for o in db.scalars(select(BotOutbox))]
        audit = [a.action for a in db.scalars(select(Audit).order_by(Audit.id))]
    assert notices == [
        (5002, "notice", {"kind": "approved", "member_id": a}),
        (5002, "notice", {"kind": "removed", "member_id": a}),
        (5003, "notice", {"kind": "declined", "member_id": b}),
    ]
    assert audit[-3:] == ["approve", "remove", "decline"]


def test_chat_switches(client: TestClient, factory: sessionmaker[Session]) -> None:
    _owner(factory)
    r = client.put(f"{API}/chats/{GROUP_ID}", json={"announce_prs": False})
    assert r.status_code == 200
    assert (r.json()["announce_prs"], r.json()["allowed"], r.json()["weekly_summary"]) == (
        False, True, True,
    )  # fmt: skip
    r = client.put(f"{API}/chats/{GROUP_ID}", json={"allowed": False})
    assert r.json()["allowed"] is False
    assert client.put(f"{API}/chats/-5", json={"allowed": True}).status_code == 404
    assert client.put(f"{API}/chats/{GROUP_ID}", json={"title": "x"}).status_code == 422
    with factory() as db:
        details = db.scalars(select(Audit.detail).where(Audit.action == "chat_allowed")).all()
        assert details == ["off"]


def test_link_code(client: TestClient, factory: sessionmaker[Session]) -> None:
    r = client.post(f"{API}/link-code")
    assert r.status_code == 201
    body = r.json()
    assert len(body["code"].replace("-", "")) == 9 and body["code"].replace("-", "").isdigit()
    assert body["expires_at"] == "2026-11-30T07:40:00"
    again = client.post(f"{API}/link-code").json()["code"]
    with factory() as db:
        rows = db.scalars(select(BotLinkCode)).all()
        assert [r.code_hash for r in rows] == [group.hash_code(again.replace("-", ""))]
        hub = members.by_core_user(db, 1)
        assert hub is not None
        hub.tg_user_id = 5001
        db.commit()
    assert client.post(f"{API}/link-code").status_code == 409  # already linked


@pytest.mark.parametrize(
    ("header", "status"),
    [(None, 401), ("Bearer wrong", 401), ("Basic s3cret-agent", 401), ("Bearer s3cret-agent", 200)],
)
def test_agent_status_needs_the_bearer_token(
    anon: TestClient,
    factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    header: str | None,
    status: int,
) -> None:
    monkeypatch.setenv("HUB_AGENT_TOKEN", "s3cret-agent")
    _owner(factory)
    _telegram_member(factory, 5002)
    _telegram_member(factory, 5003, status="active")
    headers = {"Authorization": header} if header else {}
    r = anon.get("/api/fitness/agent/bot", headers=headers)
    assert r.status_code == status
    if status == 200:
        assert r.json() == {
            "running": False, "last_seen_at": None, "members_active": 2, "pending": 1,
            "outbox_waiting": 0, "chats_allowed": 1,
        }  # fmt: skip


def test_agent_status_is_closed_without_a_configured_token(
    anon: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("HUB_AGENT_TOKEN", raising=False)
    assert (
        anon.get("/api/fitness/agent/bot", headers={"Authorization": "Bearer "}).status_code == 401
    )


def test_declining_in_the_hub_deletes_only_the_waiting_member(
    client: TestClient, factory: sessionmaker[Session]
) -> None:
    """The Hub's Decline wiped the rows of the request's member, the owner,
    instead of the waiting member's. Now only the declined row goes; the owner's data stays."""
    from homehub_fitness.services import account
    from tests.conftest import TODAY
    from tests.members_data import fill_member

    owner = _owner(factory)
    ann = _telegram_member(factory, 5002)
    with factory() as db:
        fill_member(db, owner, TODAY)
        db.commit()

    def counts(member_id: int) -> dict[str, int]:
        from sqlalchemy import func

        with factory() as db:
            return {
                name: int(db.scalar(select(func.count()).where(s.where(member_id))) or 0)
                for name, s in account.scopes().items()
            }

    before = counts(owner)
    assert all(before.values())
    assert client.post(f"{API}/members/{ann}/decline").json()["status"] == "forgotten"
    assert counts(owner) == before
    with factory() as db:
        row = db.get(Member, ann)
        assert row is not None and row.status == "forgotten"
