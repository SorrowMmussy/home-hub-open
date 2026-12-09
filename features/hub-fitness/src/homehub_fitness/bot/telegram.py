"""The Telegram Bot API client. The only file that imports ``httpx``.

Every request URL holds the token (``/bot<token>/<method>``, file downloads too), so no URL is
ever logged or put into an exception: errors carry the method, the HTTP status and Telegram's
error code, nothing else. The httpx loggers are quietened for the same reason. Results are small
frozen dataclasses with only the fields the bot uses; anything else in an update is dropped.
Tests pass an ``httpx.MockTransport`` and never reach Telegram.
"""

import json
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import httpx

API = "https://api.telegram.org"
POLL_TIMEOUT = 20
ALLOWED_UPDATES = ("message", "edited_message", "callback_query", "my_chat_member", "chat_member")
MAX_DOWNLOAD = 20 * 1024 * 1024  # the Bot API's own limit for getFile
IN_CHAT = frozenset({"creator", "administrator", "member"})

for _name in ("httpx", "httpcore"):  # their INFO lines print request URLs, which hold the token
    logging.getLogger(_name).setLevel(logging.WARNING)


class TelegramError(Exception):
    """Telegram answered ``ok: false``. ``str()`` is the method and status only."""

    def __init__(
        self,
        method: str,
        status: int,
        description: str = "",
        retry_after: float | None = None,
        migrate_to: int | None = None,
    ) -> None:
        super().__init__(f"{method}: {status}")
        self.method = method
        self.status = status
        self.description = description
        self.retry_after = retry_after
        self.migrate_to = migrate_to


class NetworkError(Exception):
    """No usable answer: a connection error, a timeout, a 5xx or a body that is not JSON."""

    def __init__(self, method: str, reason: str) -> None:
        super().__init__(f"{method}: {reason}")
        self.method = method
        self.reason = reason


@dataclass(frozen=True)
class User:
    id: int
    is_bot: bool = False
    first_name: str = ""
    username: str | None = None


@dataclass(frozen=True)
class Chat:
    id: int
    type: str  # private, group, supergroup, channel
    title: str | None = None

    @property
    def private(self) -> bool:
        return self.type == "private"

    @property
    def is_group(self) -> bool:
        return self.type in ("group", "supergroup")


@dataclass(frozen=True)
class PhotoSize:
    file_id: str
    file_unique_id: str
    width: int
    height: int
    file_size: int | None = None


@dataclass(frozen=True)
class Document:
    """A file sent as a file. ``file_name`` is the sender's own text: read for its ending
    only, never stored or logged."""

    file_id: str
    file_name: str | None = None
    file_size: int | None = None
    mime_type: str | None = None


@dataclass(frozen=True)
class Message:
    message_id: int
    chat: Chat
    date: int
    from_user: User | None = None
    sender_chat_id: int | None = None
    text: str | None = None
    caption: str | None = None
    edit_date: int | None = None
    forwarded: bool = False
    via_bot: bool = False
    new_members: tuple[User, ...] = ()
    left_member: User | None = None
    migrate_to_chat_id: int | None = None
    migrate_from_chat_id: int | None = None
    reply_to_user: User | None = None
    photo: tuple[PhotoSize, ...] = ()
    has_document: bool = False
    document: Document | None = None  # None too when the document's fields make no sense


@dataclass(frozen=True)
class CallbackQuery:
    id: str
    from_user: User
    data: str | None = None
    message: Message | None = None  # None (or date 0) when Telegram no longer shows it


@dataclass(frozen=True)
class MemberUpdate:
    """``my_chat_member`` (the bot itself) or ``chat_member`` (someone else, admins only)."""

    chat: Chat
    from_user: User
    date: int
    user: User
    old_status: str
    new_status: str


@dataclass(frozen=True)
class Update:
    update_id: int
    kind: str  # one of ALLOWED_UPDATES
    message: Message | None = None
    callback: CallbackQuery | None = None
    member_update: MemberUpdate | None = None


@dataclass(frozen=True)
class Me:
    id: int
    username: str
    first_name: str = ""
    can_join_groups: bool = False
    can_read_all_group_messages: bool = False


@dataclass(frozen=True)
class ChatMember:
    user_id: int
    status: str
    is_member: bool

    @property
    def in_chat(self) -> bool:
        return self.status in IN_CHAT or (self.status == "restricted" and self.is_member)


@dataclass(frozen=True)
class File:
    file_id: str
    file_unique_id: str
    file_path: str | None = None
    file_size: int | None = None


@dataclass(frozen=True)
class Sent:
    message_id: int
    chat_id: int


# --- parsing (defensive: a field of the wrong type is treated as missing) --------------------


def _int(v: Any) -> int | None:
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def _str(v: Any) -> str | None:
    return v if isinstance(v, str) else None


def _list(v: Any) -> list[Any]:
    return v if isinstance(v, list) else []


def _dict(v: Any) -> dict[str, Any]:
    return v if isinstance(v, dict) else {}


def _user(v: Any) -> User | None:
    if not isinstance(v, dict) or _int(v.get("id")) is None:
        return None
    return User(
        id=int(v["id"]),
        is_bot=v.get("is_bot") is True,
        first_name=_str(v.get("first_name")) or "",
        username=_str(v.get("username")),
    )


def _chat(v: Any) -> Chat | None:
    if not isinstance(v, dict) or _int(v.get("id")) is None:
        return None
    return Chat(id=int(v["id"]), type=_str(v.get("type")) or "", title=_str(v.get("title")))


def _photo(v: Any) -> PhotoSize | None:
    if not isinstance(v, dict) or not _str(v.get("file_id")):
        return None
    return PhotoSize(
        file_id=str(v["file_id"]),
        file_unique_id=_str(v.get("file_unique_id")) or "",
        width=_int(v.get("width")) or 0,
        height=_int(v.get("height")) or 0,
        file_size=_int(v.get("file_size")),
    )


def _document(v: Any) -> Document | None:
    if not isinstance(v, dict) or not _str(v.get("file_id")):
        return None
    return Document(
        file_id=str(v["file_id"]),
        file_name=_str(v.get("file_name")),
        file_size=_int(v.get("file_size")),
        mime_type=_str(v.get("mime_type")),
    )


def parse_message(v: Any) -> Message | None:
    if not isinstance(v, dict):
        return None
    chat = _chat(v.get("chat"))
    message_id = _int(v.get("message_id"))
    if chat is None or message_id is None:
        return None
    sender = v.get("sender_chat")
    reply = v.get("reply_to_message")
    photos = _list(v.get("photo"))
    members = _list(v.get("new_chat_members"))
    return Message(
        message_id=message_id,
        chat=chat,
        date=_int(v.get("date")) or 0,
        from_user=_user(v.get("from")),
        sender_chat_id=_int(sender.get("id")) if isinstance(sender, dict) else None,
        text=_str(v.get("text")),
        caption=_str(v.get("caption")),
        edit_date=_int(v.get("edit_date")),
        forwarded=any(k in v for k in ("forward_origin", "forward_from", "forward_date")),
        via_bot="via_bot" in v,
        new_members=tuple(u for u in map(_user, members) if u is not None),
        left_member=_user(v.get("left_chat_member")),
        migrate_to_chat_id=_int(v.get("migrate_to_chat_id")),
        migrate_from_chat_id=_int(v.get("migrate_from_chat_id")),
        reply_to_user=_user(reply.get("from")) if isinstance(reply, dict) else None,
        photo=tuple(p for p in map(_photo, photos) if p is not None),
        has_document="document" in v,
        document=_document(v.get("document")),
    )


def parse_update(v: Any) -> Update | None:
    """An update of one of the five kinds the bot asks for (3.3 step 1), else None."""
    if not isinstance(v, dict) or _int(v.get("update_id")) is None:
        return None
    uid = int(v["update_id"])
    for kind in ("message", "edited_message"):
        if kind in v:
            msg = parse_message(v[kind])
            return Update(uid, kind, message=msg) if msg is not None else None
    if "callback_query" in v:
        q = v["callback_query"]
        user = _user(q.get("from")) if isinstance(q, dict) else None
        if user is None or not _str(q.get("id")):
            return None
        cq = CallbackQuery(str(q["id"]), user, _str(q.get("data")), parse_message(q.get("message")))
        return Update(uid, "callback_query", callback=cq)
    for kind in ("my_chat_member", "chat_member"):
        if kind in v:
            m = v[kind]
            if not isinstance(m, dict):
                return None
            chat, by = _chat(m.get("chat")), _user(m.get("from"))
            old, new = m.get("old_chat_member"), m.get("new_chat_member")
            if chat is None or by is None or not isinstance(old, dict) or not isinstance(new, dict):
                return None
            who = _user(new.get("user"))
            if who is None:
                return None
            mu = MemberUpdate(
                chat=chat,
                from_user=by,
                date=_int(m.get("date")) or 0,
                user=who,
                old_status=_str(old.get("status")) or "",
                new_status=_str(new.get("status")) or "",
            )
            return Update(uid, kind, member_update=mu)
    return None


def _sent(v: Any) -> Sent:
    msg = parse_message(v)
    return Sent(msg.message_id, msg.chat.id) if msg is not None else Sent(0, 0)


# --- the client -------------------------------------------------------------------------------


class Telegram:
    """A synchronous Bot API client over one ``httpx.Client``."""

    def __init__(
        self, token: str, transport: httpx.BaseTransport | None = None, base_url: str = API
    ) -> None:
        timeout = httpx.Timeout(10.0, read=POLL_TIMEOUT + 15.0)
        self._client = httpx.Client(
            base_url=f"{base_url}/bot{token}/", transport=transport, timeout=timeout
        )
        self._files = f"{base_url}/file/bot{token}/"

    def close(self) -> None:
        self._client.close()

    def _call(
        self,
        method: str,
        payload: Mapping[str, Any] | None = None,
        files: Mapping[str, tuple[str, bytes, str]] | None = None,
    ) -> Any:
        try:
            if files:
                data = {
                    k: v if isinstance(v, str) else json.dumps(v)
                    for k, v in (payload or {}).items()
                }
                response = self._client.post(method, data=data, files=files)
            else:
                response = self._client.post(method, json=dict(payload or {}))
        except httpx.TimeoutException:
            raise NetworkError(method, "timeout") from None
        except httpx.HTTPError as exc:
            raise NetworkError(method, type(exc).__name__) from None
        if response.status_code >= 500:
            raise NetworkError(method, f"http {response.status_code}")
        try:
            body = response.json()
        except ValueError:
            raise NetworkError(method, "not json") from None
        if not isinstance(body, dict):
            raise NetworkError(method, "not an object")
        if body.get("ok") is True:
            return body.get("result")
        params = _dict(body.get("parameters"))
        retry = params.get("retry_after")
        raise TelegramError(
            method,
            _int(body.get("error_code")) or response.status_code,
            (_str(body.get("description")) or "")[:200],
            float(retry) if isinstance(retry, int | float) else None,
            _int(params.get("migrate_to_chat_id")),
        )

    def call(self, method: str, payload: Mapping[str, Any]) -> Any:
        """Any JSON method (the outbox rows use it)."""
        return self._call(method, payload)

    def get_updates(self, offset: int, timeout: int = POLL_TIMEOUT) -> list[Update]:
        payload = {"offset": offset, "timeout": timeout, "allowed_updates": list(ALLOWED_UPDATES)}
        raw = self._call("getUpdates", payload)
        if not isinstance(raw, list):
            return []
        out: list[Update] = []
        for item in raw:
            update = parse_update(item)
            if update is not None:
                out.append(update)
            elif isinstance(item, dict) and _int(item.get("update_id")) is not None:
                out.append(Update(int(item["update_id"]), "other"))  # moves the offset on
        return out

    def get_me(self) -> Me:
        raw = self._call("getMe")
        if not isinstance(raw, dict) or _int(raw.get("id")) is None:
            raise NetworkError("getMe", "bad result")
        return Me(
            id=int(raw["id"]),
            username=_str(raw.get("username")) or "",
            first_name=_str(raw.get("first_name")) or "",
            can_join_groups=raw.get("can_join_groups") is True,
            can_read_all_group_messages=raw.get("can_read_all_group_messages") is True,
        )

    def send_message(
        self,
        chat_id: int,
        text: str,
        *,
        reply_markup: Mapping[str, Any] | None = None,
        reply_to: int | None = None,
        disable_notification: bool = False,
        protect_content: bool = False,
    ) -> Sent:
        payload = message_payload(
            chat_id, text, reply_markup, reply_to, disable_notification, protect_content
        )
        return _sent(self._call("sendMessage", payload))

    def edit_message_text(
        self,
        chat_id: int,
        message_id: int,
        text: str,
        reply_markup: Mapping[str, Any] | None = None,
    ) -> None:
        payload: dict[str, Any] = {
            "chat_id": chat_id,
            "message_id": message_id,
            "text": text,
            "parse_mode": "HTML",
            "link_preview_options": {"is_disabled": True},
        }
        if reply_markup is not None:
            payload["reply_markup"] = dict(reply_markup)
        self._call("editMessageText", payload)

    def answer_callback_query(self, callback_id: str, text: str | None = None) -> None:
        payload: dict[str, Any] = {"callback_query_id": callback_id}
        if text:
            payload["text"] = text
        self._call("answerCallbackQuery", payload)

    def set_message_reaction(self, chat_id: int, message_id: int, emoji: str = "👍") -> None:
        reaction = [{"type": "emoji", "emoji": emoji}]
        self._call(
            "setMessageReaction",
            {"chat_id": chat_id, "message_id": message_id, "reaction": reaction},
        )

    def get_chat_member(self, chat_id: int, user_id: int) -> ChatMember:
        raw = self._call("getChatMember", {"chat_id": chat_id, "user_id": user_id})
        if not isinstance(raw, dict):
            raise NetworkError("getChatMember", "bad result")
        return ChatMember(user_id, _str(raw.get("status")) or "", raw.get("is_member") is True)

    def leave_chat(self, chat_id: int) -> None:
        self._call("leaveChat", {"chat_id": chat_id})

    def set_my_commands(
        self, commands: Sequence[tuple[str, str]], scope: Mapping[str, Any] | None = None
    ) -> None:
        payload: dict[str, Any] = {
            "commands": [{"command": c, "description": d} for c, d in commands]
        }
        if scope is not None:
            payload["scope"] = dict(scope)
        self._call("setMyCommands", payload)

    def get_file(self, file_id: str) -> File:
        raw = self._call("getFile", {"file_id": file_id})
        if not isinstance(raw, dict) or not _str(raw.get("file_id")):
            raise NetworkError("getFile", "bad result")
        return File(
            str(raw["file_id"]),
            _str(raw.get("file_unique_id")) or "",
            _str(raw.get("file_path")),
            _int(raw.get("file_size")),
        )

    def download(self, file_path: str, max_bytes: int = MAX_DOWNLOAD) -> bytes:
        """A file's bytes. The URL holds the token: it never leaves this function."""
        try:
            with self._client.stream("GET", self._files + file_path) as response:
                if response.status_code != 200:
                    raise TelegramError("download", response.status_code)
                chunks: list[bytes] = []
                size = 0
                for chunk in response.iter_bytes():
                    size += len(chunk)
                    if size > max_bytes:
                        raise TelegramError("download", 413)
                    chunks.append(chunk)
        except httpx.TimeoutException:
            raise NetworkError("download", "timeout") from None
        except httpx.HTTPError as exc:
            raise NetworkError("download", type(exc).__name__) from None
        return b"".join(chunks)

    def send_document(
        self,
        chat_id: int,
        filename: str,
        content: bytes,
        *,
        caption: str | None = None,
        protect_content: bool = False,
        mime: str = "application/json",
    ) -> Sent:
        payload: dict[str, Any] = {"chat_id": str(chat_id)}
        if caption:
            payload |= {"caption": caption, "parse_mode": "HTML"}
        if protect_content:
            payload["protect_content"] = "true"
        raw = self._call("sendDocument", payload, files={"document": (filename, content, mime)})
        return _sent(raw)

    def send_photo(
        self,
        chat_id: int,
        photo: bytes,
        *,
        caption: str | None = None,
        protect_content: bool = True,
    ) -> Sent:
        """One photo from bytes (a progress photo goes back to its owner protected)."""
        payload: dict[str, Any] = {"chat_id": str(chat_id)}
        if caption:
            payload["caption"] = caption
        if protect_content:
            payload["protect_content"] = "true"
        raw = self._call("sendPhoto", payload, files={"photo": ("p.jpg", photo, "image/jpeg")})
        return _sent(raw)

    def send_picture(
        self,
        chat_id: int,
        *,
        png: bytes | None = None,
        file_id: str | None = None,
        caption: str | None = None,
        reply_markup: Mapping[str, Any] | None = None,
        disable_notification: bool = False,
    ) -> tuple[Sent, str | None]:
        """A catalog picture (an exercise card): by Telegram's ``file_id`` when it has one, else
        uploaded as PNG. HTML caption, not protected (a line drawing, nobody's data). Returns
        the sent message and the ``file_id`` of the largest size Telegram made, to reuse."""
        if (png is None) == (file_id is None):
            raise ValueError("a picture is sent from bytes or from a file id")
        payload: dict[str, Any] = {"chat_id": chat_id}
        if caption:
            payload["caption"] = caption
            payload["parse_mode"] = "HTML"
        if reply_markup is not None:
            payload["reply_markup"] = dict(reply_markup)
        if disable_notification:
            payload["disable_notification"] = True
        if file_id is not None:
            raw = self._call("sendPhoto", payload | {"photo": file_id})
        else:
            files = {"photo": ("card.png", png or b"", "image/png")}
            raw = self._call("sendPhoto", payload, files=files)
        msg = parse_message(raw)
        sizes = msg.photo if msg is not None else ()
        biggest = max(sizes, key=lambda p: (p.width * p.height, p.file_size or 0), default=None)
        return _sent(raw), biggest.file_id if biggest is not None else None

    def edit_picture(
        self,
        chat_id: int,
        message_id: int,
        *,
        png: bytes | None = None,
        file_id: str | None = None,
        caption: str | None = None,
        reply_markup: Mapping[str, Any] | None = None,
    ) -> str | None:
        """Change the picture, caption and buttons of a photo message of ours in place
        (``editMessageMedia``): an exercise card becomes the next one. By ``file_id`` or
        uploaded, as :meth:`send_picture`. Returns the ``file_id`` Telegram made, to reuse."""
        if (png is None) == (file_id is None):
            raise ValueError("a picture is sent from bytes or from a file id")
        media: dict[str, Any] = {"type": "photo", "media": file_id or "attach://card"}
        if caption:
            media |= {"caption": caption, "parse_mode": "HTML"}
        payload: dict[str, Any] = {"chat_id": chat_id, "message_id": message_id, "media": media}
        if reply_markup is not None:
            payload["reply_markup"] = dict(reply_markup)
        if file_id is not None:
            raw = self._call("editMessageMedia", payload)
        else:
            files = {"card": ("card.png", png or b"", "image/png")}
            raw = self._call("editMessageMedia", payload, files=files)
        msg = parse_message(raw)
        sizes = msg.photo if msg is not None else ()
        biggest = max(sizes, key=lambda p: (p.width * p.height, p.file_size or 0), default=None)
        return biggest.file_id if biggest is not None else None

    def send_media_group(
        self,
        chat_id: int,
        photos: Sequence[bytes],
        *,
        captions: Sequence[str] = (),
        protect_content: bool = True,
    ) -> list[Sent]:
        """2 to 10 photos as one album (Telegram's bounds; one photo: :meth:`send_photo`)."""
        if not 2 <= len(photos) <= 10:
            raise ValueError("an album holds 2 to 10 photos")
        media: list[dict[str, Any]] = []
        for i in range(len(photos)):
            item: dict[str, Any] = {"type": "photo", "media": f"attach://p{i}"}
            if i < len(captions) and captions[i]:
                item["caption"] = captions[i]
            media.append(item)
        payload: dict[str, Any] = {"chat_id": str(chat_id), "media": media}
        if protect_content:
            payload["protect_content"] = "true"
        files = {f"p{i}": (f"p{i}.jpg", data, "image/jpeg") for i, data in enumerate(photos)}
        raw = self._call("sendMediaGroup", payload, files=files)
        return [_sent(m) for m in raw] if isinstance(raw, list) else []


def message_payload(
    chat_id: int,
    text: str,
    reply_markup: Mapping[str, Any] | None = None,
    reply_to: int | None = None,
    disable_notification: bool = False,
    protect_content: bool = False,
) -> dict[str, Any]:
    """The ``sendMessage`` body: HTML (callers escape every dynamic piece), no link previews."""
    payload: dict[str, Any] = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "link_preview_options": {"is_disabled": True},
    }
    if reply_markup is not None:
        payload["reply_markup"] = dict(reply_markup)
    if reply_to is not None:
        payload["reply_parameters"] = {"message_id": reply_to, "allow_sending_without_reply": True}
    if disable_notification:
        payload["disable_notification"] = True
    if protect_content:
        payload["protect_content"] = True
    return payload
