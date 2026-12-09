"""The Telegram client: typed results, errors that never hold the token or a URL."""

import json

import httpx
import pytest

from homehub_fitness.bot.telegram import NetworkError, Telegram, TelegramError, parse_update
from tests.bot.fake import TOKEN


def _client(handler: object) -> Telegram:
    return Telegram(TOKEN, transport=httpx.MockTransport(handler))  # type: ignore[arg-type]


def test_updates_are_parsed_into_the_fields_used() -> None:
    raw = {
        "update_id": 5,
        "message": {
            "message_id": 9, "date": 1_764_480_000, "chat": {"id": -100, "type": "supergroup",
            "title": "G"}, "from": {"id": 7, "is_bot": False, "first_name": "Ann",
            "username": "ann"}, "text": "bench 100x5", "forward_origin": {"type": "user"},
            "reply_to_message": {"message_id": 3, "from": {"id": 8, "first_name": "B"},
            "chat": {"id": -100, "type": "supergroup"}, "date": 1},
            "photo": [{"file_id": "f", "file_unique_id": "u", "width": 90, "height": 90}],
            "secret_field": "dropped",
        },
    }  # fmt: skip
    u = parse_update(raw)
    assert u is not None and u.kind == "message" and u.message is not None
    m = u.message
    assert (m.chat.id, m.chat.is_group, m.from_user, m.text) == (
        -100,
        True,
        m.from_user,
        "bench 100x5",
    )
    assert m.from_user is not None and (m.from_user.id, m.from_user.username) == (7, "ann")
    assert m.forwarded and not m.via_bot and m.reply_to_user is not None
    assert m.photo[0].file_unique_id == "u"
    assert parse_update({"update_id": 6, "callback_query": {"id": "q", "from": {"id": 1},
                                                            "data": "join:ok"}})  # fmt: skip
    assert parse_update({"update_id": 7, "message": {"chat": "bad"}}) is None
    assert parse_update({"update_id": "x"}) is None


def test_errors_carry_status_not_the_url() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("getMe"):
            raise httpx.ConnectError(f"cannot reach {request.url}", request=request)
        if request.url.path.endswith("getChat"):
            return httpx.Response(502, text="bad gateway")
        body = {"ok": False, "error_code": 429, "description": "Too Many Requests",
                "parameters": {"retry_after": 3}}  # fmt: skip
        return httpx.Response(429, json=body)

    tg = _client(handler)
    with pytest.raises(NetworkError) as net:
        tg.get_me()
    assert TOKEN not in str(net.value) and "telegram.org" not in str(net.value)
    assert net.value.__cause__ is None and net.value.__suppress_context__
    with pytest.raises(NetworkError):
        tg.call("getChat", {"chat_id": 1})
    with pytest.raises(TelegramError) as err:
        tg.send_message(1, "hi")
    assert (err.value.status, err.value.retry_after, str(err.value)) == (
        429,
        3.0,
        "sendMessage: 429",
    )


def test_download_is_capped_and_documents_are_multipart() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if "/file/bot" in request.url.path:
            return httpx.Response(200, content=b"x" * 2048)
        result = {"message_id": 1, "chat": {"id": 1, "type": "private"}, "date": 1}
        return httpx.Response(200, json={"ok": True, "result": result})

    tg = _client(handler)
    assert tg.download("photos/a.jpg", max_bytes=4096) == b"x" * 2048
    with pytest.raises(TelegramError) as big:
        tg.download("photos/a.jpg", max_bytes=1024)
    assert big.value.status == 413
    sent = tg.send_document(1, "fitness-export.json", json.dumps({"a": 1}).encode(), caption="c")
    assert sent.message_id == 1
    assert b'filename="fitness-export.json"' in seen[-1].content
    tg.send_media_group(1, [b"jpg1", b"jpg2"])
    assert b"attach://p1" in seen[-1].content and b"protect_content" in seen[-1].content
    with pytest.raises(ValueError):
        tg.send_media_group(1, [])
