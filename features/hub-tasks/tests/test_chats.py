"""Open chats and their media (``/api/tasks/chats``), and visuals on decisions."""

from datetime import timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from homehub.core.security import utcnow
from sqlalchemy.orm import Session

from homehub_tasks.chats import Chat
from homehub_tasks.media import MAX_MEDIA_BYTES, Media
from tests.conftest import bearer
from tests.roadmap_samples import BASE, PNG, put, sample

CHATS = "/api/tasks/chats"
URL = "https://claude.ai/code/session_abc"
MP4 = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64
WEBM = b"\x1a\x45\xdf\xa3\x9f\x42\x86\x81\x01\x42\x82\x84webm" + b"\x00" * 32
GIF = b"GIF89a" + b"\x00" * 32


def chat(**changes: Any) -> dict[str, Any]:
    return {
        "title": "Budget import",
        "waiting_on": "Pick a bank",
        "next": "Import",
        "chat_url": URL,
    } | changes


def upsert(client: TestClient, chat_id: str = "chat_1", **changes: Any) -> Any:
    return client.put(f"{CHATS}/{chat_id}", json=chat(**changes), headers=bearer())


# --------------------------------------------------------------------------- auth


def test_agent_writes_owner_reads_anon_nothing(logged_in: TestClient) -> None:
    logged_in.cookies.clear()
    assert upsert(logged_in).status_code == 201
    assert upsert(logged_in, title="Renamed").status_code == 200
    # The token cannot read; nobody without a login can.
    assert logged_in.get(CHATS, headers=bearer()).status_code == 401
    assert logged_in.get(CHATS).status_code == 401
    assert logged_in.put(f"{CHATS}/chat_1", json=chat()).status_code == 403
    assert upsert(logged_in, "chat_2").status_code == 201
    assert logged_in.put(f"{CHATS}/chat_1", json=chat(), headers=bearer("wrong")).status_code == 403
    assert logged_in.delete(f"{CHATS}/chat_1").status_code == 403


def test_owner_session_cannot_write(logged_in: TestClient) -> None:
    assert logged_in.put(f"{CHATS}/chat_1", json=chat()).status_code == 403
    assert logged_in.put(f"{CHATS}/chat_1/media", content=PNG).status_code == 403


def test_list_waiting_first_newest_first(logged_in: TestClient, db: Session) -> None:
    upsert(logged_in, "chat_old", waiting_on="Old question")
    upsert(logged_in, "chat_run", waiting_on=None, title="Running")
    upsert(logged_in, "chat_new", waiting_on="New question")
    now = utcnow()
    for chat_id, age in (("chat_old", 3), ("chat_run", 0), ("chat_new", 1)):
        row = db.get(Chat, chat_id)
        assert row is not None
        row.updated_at = now - timedelta(hours=age)
    db.commit()
    rows = logged_in.get(CHATS).json()
    assert [r["id"] for r in rows] == ["chat_new", "chat_old", "chat_run"]
    assert rows[2]["waiting_on"] is None and rows[2]["media"] is None
    assert rows[0]["chat_url"] == URL


def test_empty_waiting_on_means_not_waiting(logged_in: TestClient) -> None:
    assert upsert(logged_in, waiting_on="  ").json()["waiting_on"] is None


@pytest.mark.parametrize(
    "changes",
    [
        {"chat_url": "https://evil.example/claude.ai/"},
        {"chat_url": "javascript:alert(1)"},
        {"title": "x" * 121},
        {"title": ""},
        {"surprise": 1},
    ],
)
def test_bad_bodies_are_refused(logged_in: TestClient, changes: dict[str, Any]) -> None:
    assert upsert(logged_in, **changes).status_code == 422


def test_bad_chat_id_is_refused(logged_in: TestClient) -> None:
    assert upsert(logged_in, "a.b").status_code == 422


def test_idle_chats_drop_out_after_seven_days(logged_in: TestClient, db: Session) -> None:
    upsert(logged_in, "chat_idle", waiting_on=None)
    upsert(logged_in, "chat_ask", waiting_on="Still waiting")
    upsert(logged_in, "chat_recent", waiting_on=None)
    old = utcnow() - timedelta(days=7, minutes=1)
    for chat_id in ("chat_idle", "chat_ask"):
        row = db.get(Chat, chat_id)
        assert row is not None
        row.updated_at = old
    db.commit()
    assert [r["id"] for r in logged_in.get(CHATS).json()] == ["chat_ask", "chat_recent"]


def test_future_updated_at_is_clamped(logged_in: TestClient) -> None:
    later = (utcnow() + timedelta(days=30)).isoformat() + "Z"
    row = upsert(logged_in, updated_at=later).json()
    assert row["updated_at"] < later


def test_delete_forgets_chat_and_media(logged_in: TestClient, db: Session) -> None:
    upsert(logged_in)
    logged_in.put(f"{CHATS}/chat_1/media", content=PNG, headers=bearer())
    assert logged_in.delete(f"{CHATS}/chat_1", headers=bearer()).status_code == 204
    assert logged_in.delete(f"{CHATS}/chat_1", headers=bearer()).status_code == 204
    assert logged_in.get(CHATS).json() == []
    assert db.query(Media).count() == 0
    assert logged_in.get(f"{CHATS}/chat_1/media").status_code == 404


# --------------------------------------------------------------------------- media


@pytest.mark.parametrize(
    ("data", "content_type", "kind"),
    [
        (PNG, "image/png", "image"),
        (GIF, "image/gif", "image"),
        (MP4, "video/mp4", "video"),
        (WEBM, "video/webm", "video"),
    ],
)
def test_media_is_stored_and_served_safely(
    logged_in: TestClient, data: bytes, content_type: str, kind: str
) -> None:
    upsert(logged_in)
    put_media = logged_in.put(
        f"{CHATS}/chat_1/media", content=data, headers=bearer() | {"Content-Type": "text/html"}
    )
    assert put_media.status_code == 200, put_media.text
    out = put_media.json()
    assert out["kind"] == kind and out["content_type"] == content_type
    listed = logged_in.get(CHATS).json()[0]["media"]
    assert listed["url"] == out["url"]
    served = logged_in.get(out["url"])
    assert served.status_code == 200 and served.content == data
    assert served.headers["content-type"] == content_type
    assert served.headers["x-content-type-options"] == "nosniff"
    assert served.headers["content-security-policy"] == "default-src 'none'"
    assert "private" in served.headers["cache-control"]


def test_media_needs_login_to_read(logged_in: TestClient) -> None:
    upsert(logged_in)
    url = logged_in.put(f"{CHATS}/chat_1/media", content=PNG, headers=bearer()).json()["url"]
    logged_in.cookies.clear()
    assert logged_in.get(url).status_code == 401
    assert logged_in.get(url, headers=bearer()).status_code == 401


def test_media_replaces_the_previous_one(logged_in: TestClient, db: Session) -> None:
    upsert(logged_in)
    first = logged_in.put(f"{CHATS}/chat_1/media", content=PNG, headers=bearer()).json()
    second = logged_in.put(f"{CHATS}/chat_1/media", content=MP4, headers=bearer()).json()
    assert first["url"] != second["url"] and second["kind"] == "video"
    assert db.query(Media).count() == 1


def test_media_type_and_size_limits(logged_in: TestClient) -> None:
    upsert(logged_in)
    path = f"{CHATS}/chat_1/media"
    assert logged_in.put(path, content=b"<svg/>", headers=bearer()).status_code == 415
    assert logged_in.put(path, content=b"", headers=bearer()).status_code == 415
    big = PNG + b"\x00" * MAX_MEDIA_BYTES
    assert logged_in.put(path, content=big, headers=bearer()).status_code == 413
    exact = PNG + b"\x00" * (MAX_MEDIA_BYTES - len(PNG))
    assert logged_in.put(path, content=exact, headers=bearer()).status_code == 200


def test_media_for_unknown_chat_is_404(logged_in: TestClient) -> None:
    assert logged_in.put(f"{CHATS}/chat_x/media", content=PNG, headers=bearer()).status_code == 404


def test_expired_media_is_gone(logged_in: TestClient, db: Session) -> None:
    upsert(logged_in)
    url = logged_in.put(f"{CHATS}/chat_1/media", content=PNG, headers=bearer()).json()["url"]
    row = db.query(Media).one()
    row.expires_at = utcnow() - timedelta(seconds=1)
    db.commit()
    assert logged_in.get(url).status_code == 410
    assert logged_in.get(CHATS).json()[0]["media"] is None


# --------------------------------------------------------------------------- decisions


QUESTION = {"question": "Which bank?", "options": ["A", "B"], "chat_url": URL}


def test_decision_gets_chat_link_and_media(logged_in: TestClient) -> None:
    put(logged_in, sample())
    path = f"{BASE}/demo/decisions/bank"
    asked = logged_in.put(path, json=QUESTION, headers=bearer())
    assert asked.status_code == 201 and asked.json()["chat_url"] == URL
    assert asked.json()["media"] is None
    media = logged_in.put(f"{path}/media", content=MP4, headers=bearer())
    assert media.status_code == 200 and media.json()["kind"] == "video"
    listed = logged_in.get(f"{BASE}/decisions", params={"answered": "no"}).json()
    assert listed[0]["media"]["url"] == media.json()["url"]
    assert logged_in.get(media.json()["url"]).content == MP4
    detail = logged_in.get(f"{BASE}/demo").json()
    assert detail["decisions"]["open"][0]["media"]["kind"] == "video"


def test_decision_media_checks(logged_in: TestClient) -> None:
    put(logged_in, sample())
    path = f"{BASE}/demo/decisions/bank"
    assert logged_in.put(f"{path}/media", content=PNG, headers=bearer()).status_code == 404
    bad = QUESTION | {"chat_url": "http://claude.ai/x"}
    assert logged_in.put(path, json=bad, headers=bearer()).status_code == 422
    logged_in.put(path, json=QUESTION, headers=bearer())
    assert logged_in.put(f"{path}/media", content=b"nope", headers=bearer()).status_code == 415
