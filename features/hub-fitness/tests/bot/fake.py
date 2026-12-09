"""A fake Telegram on ``httpx.MockTransport``, a fake clock, and a bot harness.

The fake keeps scripted updates until an ``offset`` confirms them (as Telegram does), records
every call with its body, answers ``getChatMember`` from a table, and fails a method on demand.
Nothing reaches the network: the session socket guard stays on. Names, ids and texts are made up.
"""

import json
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from homehub_fitness.bot.runner import Runner
from homehub_fitness.bot.telegram import Telegram
from homehub_fitness.catalog.loader import default_catalog
from homehub_fitness.config import FitnessConfig
from homehub_fitness.models import Member
from homehub_fitness.runtime import Runtime
from homehub_fitness.services import group, members
from tests.conftest import data_key

TOKEN = "123456789:AAFakeTokenForTestsOnly_abcdefghijklmno"
BOT_ID = 900_000_001
BOT_NAME = "example_fit_bot"
GROUP_ID = -1001234567890
START = datetime(2026, 11, 30, 7, 30)  # naive UTC, a Monday (tests/conftest.py: TODAY)

OWNER_TG, ANN_TG, BEN_TG, EVE_TG = 5001, 5002, 5003, 5666


def user(uid: int, first: str = "Ann", username: str | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {"id": uid, "is_bot": False, "first_name": first}
    if username:
        out["username"] = username
    return out


def private(uid: int) -> dict[str, Any]:
    return {"id": uid, "type": "private", "first_name": "x"}


GROUP = {"id": GROUP_ID, "type": "supergroup", "title": "Gym friends"}


class FakeClock:
    def __init__(self, now: datetime = START) -> None:
        self._now = now
        self.mono = 10_000.0
        self.slept: list[float] = []

    def now(self) -> datetime:
        return self._now

    def monotonic(self) -> float:
        return self.mono

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.advance(seconds)

    def advance(self, seconds: float) -> None:
        self.mono += seconds
        self._now += timedelta(seconds=seconds)

    def ts(self, ago: float = 0) -> int:
        return int((self._now - timedelta(seconds=ago)).replace(tzinfo=UTC).timestamp())


@dataclass
class Call:
    method: str
    body: dict[str, Any]
    files: dict[str, bytes] = field(default_factory=dict)
    filenames: dict[str, str] = field(default_factory=dict)


def _multipart(
    request: httpx.Request,
) -> tuple[dict[str, Any], dict[str, bytes], dict[str, str]]:
    boundary = request.headers["content-type"].split("boundary=")[1].encode()
    fields: dict[str, Any] = {}
    files: dict[str, bytes] = {}
    filenames: dict[str, str] = {}
    for part in request.content.split(b"--" + boundary):
        head, sep, data = part.partition(b"\r\n\r\n")
        if not sep:
            continue
        data = data.removesuffix(b"\r\n")
        name = head.split(b'name="')[1].split(b'"')[0].decode()
        if b"filename=" in head:
            files[name] = data
            filenames[name] = head.split(b'filename="')[1].split(b'"')[0].decode()
        else:
            fields[name] = data.decode()
    return fields, files, filenames


class FakeTelegram:
    def __init__(self, clock: FakeClock) -> None:
        self.clock = clock
        self.queue: list[dict[str, Any]] = []
        self.calls: list[Call] = []
        self.errors: dict[str, list[tuple[int, dict[str, Any]]]] = {}
        self.in_chat: dict[tuple[int, int], str] = {}
        self.next_update = 1
        self.next_message = 1000
        self.can_read_all = True
        self.redeliver: list[dict[str, Any]] = []  # sent again whatever the offset says
        self.files: dict[str, bytes] = {}  # file_path -> bytes (getFile and the download)
        self.file_paths: dict[str, str] = {}  # file_id -> file_path
        self.probe: Callable[[str], None] | None = None  # runs as each call reaches "Telegram"
        self.uploads = 0  # photos uploaded as files (each gets a new file id)
        self.client = Telegram(TOKEN, transport=httpx.MockTransport(self._handle))

    # --- the server side ----------------------------------------------------------------------

    def _handle(self, request: httpx.Request) -> httpx.Response:
        is_file = request.url.path.startswith(f"/file/bot{TOKEN}/")
        if self.probe is not None:
            self.probe("download" if is_file else request.url.path.rsplit("/", 1)[-1])
        if is_file:  # a file download
            path = request.url.path.removeprefix(f"/file/bot{TOKEN}/")
            self.calls.append(Call("download", {"file_path": path}))
            if self.errors.get("download"):
                status, _ = self.errors["download"].pop(0)
                return httpx.Response(status)
            if path not in self.files:
                return httpx.Response(404)
            return httpx.Response(200, content=self.files[path])
        method = request.url.path.rsplit("/", 1)[-1]
        files: dict[str, bytes] = {}
        names: dict[str, str] = {}
        if request.headers.get("content-type", "").startswith("multipart/form-data"):
            body, files, names = _multipart(request)
        else:
            body = json.loads(request.content) if request.content else {}
        self.calls.append(Call(method, body, files, names))
        if self.errors.get(method):
            status, payload = self.errors[method].pop(0)
            if status == 0:
                raise httpx.ConnectError("down", request=request)
            return httpx.Response(status, json={"ok": False, "error_code": status, **payload})
        result = getattr(self, f"_{method}")(body)
        return httpx.Response(200, json={"ok": True, "result": result})

    def _getUpdates(self, body: dict[str, Any]) -> list[dict[str, Any]]:
        offset = int(body.get("offset", 0))
        if offset:
            self.queue = [u for u in self.queue if u["update_id"] >= offset]
        again, self.redeliver = self.redeliver, []
        return again + list(self.queue)

    def _getMe(self, body: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": BOT_ID, "is_bot": True, "first_name": "Fit", "username": BOT_NAME,
            "can_join_groups": True, "can_read_all_group_messages": self.can_read_all,
        }  # fmt: skip

    def _message(self, chat_id: Any) -> dict[str, Any]:
        self.next_message += 1
        chat = {"id": int(chat_id), "type": "private" if int(chat_id) > 0 else "supergroup"}
        return {"message_id": self.next_message, "chat": chat, "date": self.clock.ts()}

    def _sendMessage(self, body: dict[str, Any]) -> dict[str, Any]:
        return self._message(body["chat_id"])

    def _sendDocument(self, body: dict[str, Any]) -> dict[str, Any]:
        return self._message(body["chat_id"])

    def _editMessageText(self, body: dict[str, Any]) -> bool:
        return True

    def _editMessageReplyMarkup(self, body: dict[str, Any]) -> bool:
        return True

    def _sendPhoto(self, body: dict[str, Any]) -> dict[str, Any]:
        """A sent photo comes back with its sizes; sent by file id, it keeps that id."""
        msg = self._message(body["chat_id"])
        given = body.get("photo")
        if isinstance(given, str):
            fid = given
        else:
            self.uploads += 1
            fid = f"pic-{self.uploads}"
        msg["photo"] = [
            {"file_id": f"{fid}-small", "file_unique_id": f"u-{fid}-s", "width": 320,
             "height": 160},
            {"file_id": fid, "file_unique_id": f"u-{fid}", "width": 1024, "height": 512},
        ]  # fmt: skip
        return msg

    def _editMessageMedia(self, body: dict[str, Any]) -> dict[str, Any]:
        """A photo message of ours with another picture: uploaded (``attach://``) it gets a
        new file id, by file id it keeps that one. The edited message comes back."""
        media = body["media"]
        media = json.loads(media) if isinstance(media, str) else media
        given = str(media["media"])
        if given.startswith("attach://"):
            self.uploads += 1
            fid = f"pic-{self.uploads}"
        else:
            fid = given
        chat = {"id": int(body["chat_id"]), "type": "private"}
        return {
            "message_id": int(body["message_id"]), "chat": chat, "date": self.clock.ts(),
            "photo": [{"file_id": fid, "file_unique_id": f"u-{fid}", "width": 1024,
                       "height": 512}],
        }  # fmt: skip

    def _deleteMessage(self, body: dict[str, Any]) -> bool:
        return True

    def _sendMediaGroup(self, body: dict[str, Any]) -> list[dict[str, Any]]:
        return [self._message(body["chat_id"]) for _ in json.loads(body["media"])]

    def _getFile(self, body: dict[str, Any]) -> dict[str, Any]:
        path = self.file_paths[body["file_id"]]
        return {"file_id": body["file_id"], "file_unique_id": "x", "file_path": path,
                "file_size": len(self.files[path])}  # fmt: skip

    def _answerCallbackQuery(self, body: dict[str, Any]) -> bool:
        return True

    def _setMessageReaction(self, body: dict[str, Any]) -> bool:
        return True

    def _leaveChat(self, body: dict[str, Any]) -> bool:
        return True

    def _setMyCommands(self, body: dict[str, Any]) -> bool:
        return True

    def _getChatMember(self, body: dict[str, Any]) -> dict[str, Any]:
        key = (int(body["chat_id"]), int(body["user_id"]))
        status = self.in_chat.get(key, "left")
        return {"status": status, "user": user(int(body["user_id"]))}

    # --- scripting updates --------------------------------------------------------------------

    def push(self, kind: str, obj: dict[str, Any]) -> dict[str, Any]:
        update = {"update_id": self.next_update, kind: obj}
        self.next_update += 1
        self.queue.append(update)
        return update

    def text(
        self,
        who: dict[str, Any],
        text: str,
        chat: dict[str, Any] | None = None,
        *,
        ago: float = 0,
        **extra: Any,
    ) -> dict[str, Any]:
        self.next_message += 1
        msg = {
            "message_id": self.next_message,
            "from": who,
            "chat": chat if chat is not None else private(who["id"]),
            "date": self.clock.ts(ago),
            "text": text,
        } | extra
        return self.push("message", msg)

    def photo(
        self,
        who: dict[str, Any],
        data: bytes,
        chat: dict[str, Any] | None = None,
        *,
        caption: str | None = None,
        unique: str = "uniq-1",
        ago: float = 0,
    ) -> dict[str, Any]:
        """A photo message: three sizes as Telegram sends them; the 1280 px one holds ``data``."""
        n = len(self.file_paths)
        sizes = []
        for side in (90, 800, 1280, 2560):
            fid = f"f{n}-{side}"
            path = f"photos/file_{n}_{side}.jpg"
            self.file_paths[fid] = path
            self.files[path] = data if side == 1280 else b"x" * side
            sizes.append({"file_id": fid, "file_unique_id": f"{unique}-{side}", "width": side,
                          "height": side * 3 // 4, "file_size": len(self.files[path])})  # fmt: skip
        extra: dict[str, Any] = {"photo": sizes}
        if caption is not None:
            extra["caption"] = caption
        self.next_message += 1
        msg = {
            "message_id": self.next_message,
            "from": who,
            "chat": chat if chat is not None else private(who["id"]),
            "date": self.clock.ts(ago),
        } | extra
        return self.push("message", msg)

    def document(
        self,
        who: dict[str, Any],
        data: bytes,
        name: str | None = "1234_ACTIVITY.fit",
        chat: dict[str, Any] | None = None,
        *,
        caption: str | None = None,
        size: int | None = None,
        mime: str = "application/octet-stream",
        ago: float = 0,
        **extra: Any,
    ) -> dict[str, Any]:
        """A file sent as a file (a watch's ``.fit``, a zip, anything). ``size``: what Telegram
        says the size is (default: the real one)."""
        n = len(self.file_paths)
        fid, path = f"doc{n}", f"documents/file_{n}"
        self.file_paths[fid] = path
        self.files[path] = data
        doc: dict[str, Any] = {
            "file_id": fid, "file_unique_id": f"du{n}", "mime_type": mime,
            "file_size": len(data) if size is None else size,
        }  # fmt: skip
        if name is not None:
            doc["file_name"] = name
        self.next_message += 1
        msg: dict[str, Any] = {
            "message_id": self.next_message,
            "from": who,
            "chat": chat if chat is not None else private(who["id"]),
            "date": self.clock.ts(ago),
            "document": doc,
        } | extra
        if caption is not None:
            msg["caption"] = caption
        return self.push("message", msg)

    def edit(self, update: dict[str, Any], text: str, *, later: float = 60) -> dict[str, Any]:
        """The member edits the message of ``update`` (an ``edited_message``)."""
        msg = dict(update["message"])
        key = "caption" if "photo" in msg else "text"
        msg[key] = text
        msg["edit_date"] = self.clock.ts() + int(later)
        return self.push("edited_message", msg)

    def service(self, who: dict[str, Any], chat: dict[str, Any], **extra: Any) -> dict[str, Any]:
        self.next_message += 1
        msg = {"message_id": self.next_message, "from": who, "chat": chat, "date": self.clock.ts()}
        return self.push("message", msg | extra)

    def press(
        self,
        who: dict[str, Any],
        data: str,
        chat: dict[str, Any] | None = None,
        *,
        message_id: int = 1,
        ago: float = 0,
        photo: bool = False,
    ) -> dict[str, Any]:
        """A press of a button under one of the bot's messages; ``photo``: under a picture
        card (the message has a photo and a caption, no text)."""
        self.next_update += 0
        message: dict[str, Any] = {
            "message_id": message_id,
            "chat": chat if chat is not None else private(who["id"]),
            "date": self.clock.ts(ago),
            "from": {"id": BOT_ID, "is_bot": True, "first_name": "Fit"},
        }
        if photo:
            size = {"file_id": "shown", "file_unique_id": "u-shown", "width": 1024, "height": 512}
            message |= {"photo": [size], "caption": "…"}
        else:
            message["text"] = "…"
        cq = {"id": f"cq{self.next_update}", "from": who, "data": data, "message": message}
        return self.push("callback_query", cq)

    def bot_added(
        self, by: dict[str, Any], chat: dict[str, Any] = GROUP, status: str = "member"
    ) -> dict[str, Any]:
        bot = {"id": BOT_ID, "is_bot": True, "first_name": "Fit", "username": BOT_NAME}
        old = "left" if status in ("member", "administrator") else "member"
        return self.push(
            "my_chat_member",
            {
                "chat": chat,
                "from": by,
                "date": self.clock.ts(),
                "old_chat_member": {"status": old, "user": bot},
                "new_chat_member": {"status": status, "user": bot},
            },
        )

    def fail(self, method: str, status: int, **payload: Any) -> None:
        """The next call of ``method`` fails (status 0: the connection drops)."""
        self.errors.setdefault(method, []).append((status, payload))

    # --- reading what the bot did -------------------------------------------------------------

    def sent(self, method: str | None = None, chat_id: int | None = None) -> list[dict[str, Any]]:
        return [
            c.body
            for c in self.calls
            if (method is None or c.method == method)
            and (chat_id is None or int(c.body.get("chat_id", 0) or 0) == chat_id)
        ]

    def texts(self, chat_id: int | None = None) -> list[str]:
        """Every text the bot sent or edited to, in order."""
        return [
            str(c.body.get("text", ""))
            for c in self.calls
            if c.method in ("sendMessage", "editMessageText")
            and (chat_id is None or int(c.body.get("chat_id", 0) or 0) == chat_id)
        ]

    def buttons(self, chat_id: int) -> list[str]:
        """The callback data of the last message with buttons in that chat."""
        for c in reversed(self.calls):
            if (
                c.method in ("sendMessage", "editMessageText")
                and int(c.body.get("chat_id", 0) or 0) == chat_id
            ):
                markup = c.body.get("reply_markup")
                if markup:
                    if isinstance(markup, str):
                        markup = json.loads(markup)
                    return [
                        b.get("callback_data") or b.get("url")
                        for row in markup["inline_keyboard"]
                        for b in row
                    ]
        return []

    def answers(self) -> list[str | None]:
        return [c.body.get("text") for c in self.calls if c.method == "answerCallbackQuery"]

    def clear(self) -> None:
        self.calls.clear()


@dataclass
class Harness:
    runner: Runner
    tg: FakeTelegram
    clock: FakeClock
    factory: sessionmaker[Session]

    def step(self, n: int = 1) -> None:
        for _ in range(n):
            assert self.runner.cycle()

    def session(self) -> Session:
        return self.factory()

    def member(self, tg_id: int) -> Member | None:
        with self.factory() as db:
            return members.by_telegram(db, tg_id)

    def count(self, model: Any) -> int:
        with self.factory() as db:
            return int(db.scalar(select(func.count()).select_from(model)) or 0)

    def refresh(self) -> None:
        self.runner.bot.directory.stale = True


def make_runtime(factory: sessionmaker[Session]) -> Runtime:
    """The test database's folder holds a fresh data key and the photo folder."""
    from pathlib import Path

    folder = Path(str(factory.kw["bind"].url.database)).parent
    config = FitnessConfig(
        plan_iterations=30, data_key_file=data_key(folder), data_dir=folder / "fitness-data"
    )
    return Runtime(config, default_catalog(), factory)


def make_harness(factory: sessionmaker[Session], clock: FakeClock | None = None) -> Harness:
    clock = clock or FakeClock()
    tg = FakeTelegram(clock)
    runner = Runner(make_runtime(factory), tg.client, clock, poll_timeout=0)
    assert runner.start(tries=1)
    tg.clear()
    return Harness(runner, tg, clock, factory)


def setup_owner(h: Harness, core_user_id: int = 1, tg_id: int = OWNER_TG, link: bool = True) -> int:
    """Alice (Hub user 1) is the owner, linked to ``tg_id`` unless ``link`` is False; the test
    group is allowed."""
    now = h.clock.now()
    with h.factory() as db:
        row = members.for_core_user(db, core_user_id, now)
        members.set_owner(db, row, now)
        if link:
            row = members.link(
                db, core_user_id=core_user_id, tg_user_id=tg_id, now=now, display_name="Alice"
            )
            row.can_dm = True
            row.settings = dict(row.settings) | {"keys": "on"}  # offered already (add_member)
        group.allow_chat(db, GROUP_ID, title="Gym friends", kind="supergroup", actor=row, now=now)
        db.commit()
        member_id = row.id
    h.tg.in_chat[(GROUP_ID, tg_id)] = "creator"
    h.refresh()
    return member_id


def add_member(
    h: Harness, tg_id: int, name: str = "Ann", status: str = "active", **settings: bool
) -> int:
    """A member as the tests need one: the four keys at the bottom were offered already
    (``settings["keys"]``), so the one-time message that brings them does not ride on every
    test's first answer (``tests/bot/test_howto_keys.py`` takes the mark away to test it)."""
    now = h.clock.now()
    with h.factory() as db:
        row = members.create_telegram(
            db, tg_user_id=tg_id, display_name=name, now=now, status=status,
            consent_version="2026-12", settings=settings,
        )  # fmt: skip
        row.settings = dict(row.settings) | {"keys": "on"}
        row.can_dm = True
        db.commit()
        member_id = row.id
    h.tg.in_chat[(GROUP_ID, tg_id)] = "member"
    h.refresh()
    return member_id


def statements(factory: sessionmaker[Session]) -> Iterator[list[str]]:
    """Collect every SQL statement the engine runs (a context-manager generator)."""
    from sqlalchemy import event

    engine = factory.kw["bind"]
    seen: list[str] = []

    def record(conn: Any, cursor: Any, statement: str, *args: Any) -> None:
        seen.append(statement)

    event.listen(engine, "before_cursor_execute", record)
    try:
        yield seen
    finally:
        event.remove(engine, "before_cursor_execute", record)
