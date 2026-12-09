"""One update being handled, and what the bot process keeps in memory.

A :class:`Turn` opens its database session only when a handler asks for it, so an update that
the gate drops costs no query. Replies are collected as :class:`Out` calls and sent after the
commit: a handler never holds a write open across a network call. A handler that must ask
Telegram something (``getChatMember``) asks before its first write; one that must download a
file first commits what the turn wrote so far (:meth:`Turn.checkpoint`).

The turn's session is a :class:`TurnSession`: the services commit as they do for the Hub, and
here a commit only flushes, so every write of one update and the new offset still land in one
transaction (the runner calls :meth:`TurnSession.commit_turn`). A failed turn rolls all of it
back and runs the turn's undo steps for files (:meth:`Turn.on_rollback`).
"""

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any, Protocol
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from homehub_fitness import crypto
from homehub_fitness.bot import texts
from homehub_fitness.bot.limits import Limits
from homehub_fitness.bot.telegram import (
    CallbackQuery,
    Me,
    Message,
    NetworkError,
    Telegram,
    TelegramError,
    Update,
    User,
    message_payload,
)
from homehub_fitness.models import BotChat, BotDialog, Member
from homehub_fitness.runtime import Runtime
from homehub_fitness.services import members
from homehub_fitness.services.common import Ctx

DIRECTORY_EVERY = 30.0  # seconds between reloads of the allowlist and the member ids
QUIET_AFTER = timedelta(minutes=10)  # replies to older updates are sent without a sound
TOO_OLD = timedelta(hours=24)  # older messages are never a log or a command; older buttons expire
DIALOG_TTL = timedelta(hours=24)
SEEN_EVERY = timedelta(hours=1)  # last_seen_at is written at most this often
log = logging.getLogger("homehub_fitness.bot")


class Clock(Protocol):
    def now(self) -> datetime:
        """Naive UTC."""

    def monotonic(self) -> float: ...

    def sleep(self, seconds: float) -> None: ...


class SystemClock:
    def now(self) -> datetime:
        return datetime.now(UTC).replace(tzinfo=None)

    def monotonic(self) -> float:
        return time.monotonic()

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)


def parse_id(text: str) -> int | None:
    """An id from button data or a command: ASCII digits, at most 18 (SQLite's integer is 64
    bits). Anything else is None, so crafted button data reads as an old button, never as a
    failed update."""
    if not text or len(text) > 18 or not text.isascii() or not text.isdigit():
        return None
    return int(text)


def utc_of(ts: int) -> datetime:
    return datetime.fromtimestamp(ts, UTC).replace(tzinfo=None)


class TurnSession(Session):
    """A session whose ``commit`` flushes: one update is one transaction (see above)."""

    def commit(self) -> None:
        self.flush()

    def commit_turn(self) -> None:
        super().commit()


@dataclass
class Out:
    """One Telegram call to make after the commit."""

    method: str
    payload: dict[str, Any]
    document: tuple[str, bytes] | None = None  # sendDocument: (file name, bytes)
    fallback_chat: int | None = None  # a private message that bounces: the start button here
    photos: tuple[bytes, ...] = ()  # sendPhoto (one) or sendMediaGroup (2 to 10), protected
    # sendPicture: a catalog picture by its file name (never bytes): the sender sends Telegram's
    # file id for it, or uploads the catalog's file once and keeps the id (fitness_bot_files).
    picture: str | None = None
    action_id: int | None = None  # keep the sent message's id as this action's reply
    # A message lost to the network waits in the outbox, a plain database table. Sealed words
    # (journal notes, sent protected) never go there: they are lost instead.
    keep: bool = True
    # Calls made only after this one went through: the message a new one takes the place of is
    # deleted only once the new one is there.
    then: tuple["Out", ...] = ()
    # Calls made instead when Telegram refuses this one (a 400 other than "not modified"): a
    # change in place that cannot be made becomes a new message.
    otherwise: tuple["Out", ...] = ()


@dataclass
class Directory:
    """The allowed groups, the Telegram ids of members and the owner's id, kept in memory so a
    stranger or a foreign chat is dropped without a query. The database stays the truth:
    a handler loads the member row and checks it again."""

    groups: set[int] = field(default_factory=set)
    members: dict[int, int] = field(default_factory=dict)  # tg id -> member id
    owner_tg: int | None = None
    loaded_at: float = float("-inf")
    stale: bool = True

    def due(self, mono: float) -> bool:
        return self.stale or mono - self.loaded_at >= DIRECTORY_EVERY

    def load(self, db: Session, mono: float) -> None:
        self.groups = set(db.scalars(select(BotChat.chat_id).where(BotChat.allowed)))
        rows = db.execute(
            select(Member.tg_user_id, Member.id, Member.role).where(Member.tg_user_id.is_not(None))
        )
        self.members, self.owner_tg = {}, None
        for tg, member_id, role in rows:
            if tg is None:  # pragma: no cover - filtered above
                continue
            self.members[tg] = member_id
            if role == "owner":
                self.owner_tg = tg
        self.loaded_at, self.stale = mono, False

    def allows(self, chat_id: int) -> bool:
        return chat_id in self.groups

    def member_id(self, tg_id: int) -> int | None:
        return self.members.get(tg_id)

    def add(self, tg_id: int, member: Member) -> None:
        self.members = {k: v for k, v in self.members.items() if v != member.id}
        self.members[tg_id] = member.id
        if member.role == "owner":
            self.owner_tg = tg_id

    def drop(self, tg_id: int) -> None:
        self.members.pop(tg_id, None)
        if self.owner_tg == tg_id:
            self.owner_tg = None


@dataclass
class Bot:
    """What lives as long as the process: settings, the client, the clock and the memories."""

    runtime: Runtime
    telegram: Telegram
    clock: Clock
    limits: Limits
    directory: Directory
    me: Me | None = None
    _turn_sessions: sessionmaker[TurnSession] | None = None
    sender: Callable[[Out], Any] | None = None  # the runner's rate-limited sender (send_now)

    @property
    def turn_sessions(self) -> sessionmaker[TurnSession]:
        if self._turn_sessions is None:
            kw = dict(self.runtime.session_factory.kw)
            self._turn_sessions = sessionmaker(class_=TurnSession, **kw)
        return self._turn_sessions

    def keys(self) -> crypto.Keyring:
        """The data key (the bot does not start without it)."""
        return crypto.keyring_for(self.runtime.config)

    @property
    def username(self) -> str | None:
        return self.me.username if self.me is not None else None

    def today(self, now: datetime | None = None) -> date:
        at = (now or self.clock.now()).replace(tzinfo=UTC)
        return at.astimezone(ZoneInfo(self.runtime.config.tz)).date()


class Turn:
    """Everything about handling one update."""

    def __init__(self, bot: Bot, update: Update) -> None:
        self.bot = bot
        self.update = update
        self.now = bot.clock.now()
        self.today = bot.today(self.now)
        self.outs: list[Out] = []
        self._db: TurnSession | None = None
        self._undo: list[Callable[[], None]] = []
        self.answered = False
        msg = update.message  # a button press is answered now: never quiet
        self.quiet = msg is not None and msg.date > 0 and self.now - utc_of(msg.date) > QUIET_AFTER

    # --- the database ------------------------------------------------------------------------

    @property
    def used_db(self) -> bool:
        return self._db is not None

    @property
    def db(self) -> TurnSession:
        if self._db is None:
            self._db = self.bot.turn_sessions()
        return self._db

    def commit(self) -> None:
        if self._db is not None:
            self._db.commit_turn()
            self._undo.clear()

    def checkpoint(self) -> None:
        """Commit what this turn wrote so far (bookkeeping only), before a slow network call,
        so no write is held open while Telegram answers."""
        self.commit()

    def send_now(self, out: Out) -> int | None:
        """Send one call before the turn ends ("Working on it…" before a slow generation):
        what the turn wrote so far is committed first, so no write is open while Telegram
        answers. A failure is logged (the method and the error type only), the turn goes on. Returns
        the sent message's id, if Telegram gave one."""
        self.checkpoint()
        if self.bot.sender is None:
            return None
        try:
            sent = self.bot.sender(out)
        except (NetworkError, TelegramError) as exc:
            log.info("telegram %s before the work: %s", out.method, type(exc).__name__)
            return None
        message_id = sent.get("message_id") if isinstance(sent, dict) else None
        return message_id if isinstance(message_id, int) else None

    def on_rollback(self, step: Callable[[], None]) -> None:
        """Something outside the database to undo if this turn fails (a file written)."""
        self._undo.append(step)

    def ctx(self, member: Member) -> Ctx:
        return self.bot.runtime.ctx_for(self.db, member.id, today=self.today, now=self._now)

    def _now(self) -> datetime:
        return self.now

    def close(self) -> None:
        if self._db is not None:
            self._db.close()
            self._db = None

    def rollback(self) -> None:
        if self._db is not None:
            self._db.rollback()
        for step in reversed(self._undo):
            step()
        self._undo.clear()

    def member_for(self, user: User, private: bool) -> Member | None:
        """The member row of this Telegram id (the truth behind the directory), kept current:
        display name and @name as Telegram shows them, ``can_dm`` once they write in private,
        ``last_seen_at`` at most hourly."""
        row = members.by_telegram(self.db, user.id)
        if row is None or row.status == "forgotten":
            return None
        name = members.clean_name(user.first_name)
        handle = members.clean_name(user.username)
        changed = False
        if name and name != row.display_name:
            row.display_name, changed = name, True
        if handle != row.tg_username and (handle or row.tg_username):
            row.tg_username, changed = handle, True
        if private and not row.can_dm:
            row.can_dm, changed = True, True
        if row.last_seen_at is None or self.now - row.last_seen_at >= SEEN_EVERY:
            row.last_seen_at, changed = self.now, True
        if changed:
            row.updated_at = self.now
            self.db.flush()
        return row

    # --- dialogs (one open per member, 24 h) -------------------------------------------------

    def dialog(self, member: Member, kind: str | None = None) -> BotDialog | None:
        row = self.db.get(BotDialog, member.id)
        if row is None:
            return None
        if self.now - row.updated_at >= DIALOG_TTL:
            self.db.delete(row)
            self.db.flush()
            return None
        return row if kind is None or row.kind == kind else None

    def open_dialog(
        self, member: Member, kind: str, step: str, data: dict[str, Any] | None = None
    ) -> BotDialog:
        row = self.db.get(BotDialog, member.id)
        if row is None:
            row = BotDialog(user_id=member.id, kind=kind, step=step, data={}, updated_at=self.now)
            self.db.add(row)
        row.kind, row.step, row.data, row.updated_at = kind, step, dict(data or {}), self.now
        self.db.flush()
        return row

    def close_dialog(self, member: Member) -> None:
        row = self.db.get(BotDialog, member.id)
        if row is not None:
            self.db.delete(row)
            self.db.flush()

    # --- replies ------------------------------------------------------------------------------

    def say(
        self,
        chat_id: int,
        text: str,
        buttons: dict[str, Any] | None = None,
        *,
        reply_to: int | None = None,
        fallback_chat: int | None = None,
        protect: bool = False,
    ) -> None:
        payload = message_payload(chat_id, text, buttons, reply_to, self.quiet, protect)
        self.outs.append(Out("sendMessage", payload, fallback_chat=fallback_chat, keep=not protect))

    def reply(
        self,
        msg: Message,
        text: str,
        buttons: dict[str, Any] | None = None,
        *,
        action_id: int | None = None,
    ) -> None:
        """An answer in the chat the message came from; in a group, as a reply to it.
        ``action_id``: remember the sent message as that action's reply (to edit it later)."""
        reply_to = None if msg.chat.private else msg.message_id
        self.say(msg.chat.id, text, buttons, reply_to=reply_to)
        self.outs[-1].action_id = action_id

    def edit(self, msg: Message | None, text: str, buttons: dict[str, Any] | None = None) -> None:
        if msg is None:
            return
        self.edit_at(msg.chat.id, msg.message_id, text, buttons)

    def edit_at(
        self, chat_id: int, message_id: int, text: str, buttons: dict[str, Any] | None = None
    ) -> None:
        """Change one of the bot's messages; without ``buttons`` its buttons go."""
        payload: dict[str, Any] = {
            "chat_id": chat_id,
            "message_id": message_id,
            "text": text,
            "parse_mode": "HTML",
            "link_preview_options": {"is_disabled": True},
        }
        if buttons is not None:
            payload["reply_markup"] = buttons
        self.outs.append(Out("editMessageText", payload))

    def edit_buttons(self, msg: Message | None, buttons: dict[str, Any]) -> None:
        """Change only the buttons of one of the bot's messages; its text stays as sent."""
        if msg is None:
            return
        payload = {"chat_id": msg.chat.id, "message_id": msg.message_id, "reply_markup": buttons}
        self.outs.append(Out("editMessageReplyMarkup", payload))

    def answer(self, text: str | None = None) -> None:
        """Answer this turn's button press (always, so the button stops spinning)."""
        cq = self.update.callback
        if cq is None or self.answered:
            return
        payload: dict[str, Any] = {"callback_query_id": cq.id}
        if text:
            payload["text"] = text
        self.outs.insert(0, Out("answerCallbackQuery", payload))
        self.answered = True

    def react(self, chat_id: int, message_id: int, emoji: str | None = "👍") -> None:
        """A reaction on a member's message; ``None`` takes the bot's reaction away."""
        reaction = [{"type": "emoji", "emoji": emoji}] if emoji else []
        payload = {"chat_id": chat_id, "message_id": message_id, "reaction": reaction}
        self.outs.append(Out("setMessageReaction", payload))

    def photos(self, chat_id: int, images: list[bytes], captions: list[str]) -> None:
        """Photos back to their owner, always with ``protect_content`` (no forwarding, no
        saving): one ``sendPhoto``, or an album of 2 to 10."""
        payload: dict[str, Any] = {"chat_id": chat_id, "captions": captions}
        self.outs.append(Out("sendPhotos", payload, photos=tuple(images)))

    def photo_card(
        self, chat_id: int, name: str, caption: str, buttons: dict[str, Any] | None = None
    ) -> None:
        """A catalog picture with an HTML caption (an exercise card). The
        picture is named, not carried: the runner's sender finds its Telegram file id or the
        catalog's bytes after the commit."""
        payload: dict[str, Any] = {"chat_id": chat_id, "caption": caption}
        if buttons is not None:
            payload["reply_markup"] = buttons
        if self.quiet:
            payload["disable_notification"] = True
        self.outs.append(Out("sendPicture", payload, picture=name))

    def edit_card(
        self,
        chat_id: int,
        message_id: int,
        name: str,
        caption: str,
        buttons: dict[str, Any] | None = None,
        *,
        otherwise: tuple[Out, ...] = (),
    ) -> None:
        """One of our messages becomes a picture card in place (``editMessageMedia``: another
        card's picture, or a text): the picture by its name, as :meth:`photo_card`. Never kept
        for later: an edit that comes minutes after the tap would change a message the member
        has moved on from. ``otherwise``: what to send when Telegram refuses the change."""
        payload: dict[str, Any] = {"chat_id": chat_id, "message_id": message_id, "caption": caption}
        if buttons is not None:
            payload["reply_markup"] = buttons
        out = Out("editPicture", payload, picture=name, keep=False, otherwise=otherwise)
        self.outs.append(out)

    def leave(self, chat_id: int) -> None:
        self.outs.append(Out("leaveChat", {"chat_id": chat_id}))

    def document(self, chat_id: int, filename: str, content: bytes, caption: str) -> None:
        payload = {"chat_id": chat_id, "caption": caption}
        self.outs.append(Out("sendDocument", payload, document=(filename, content)))

    def start_button(self, label: str = "Open me in private") -> dict[str, Any]:
        return texts.keyboard([(label, "url:" + texts.start_url(self.bot.username))])


CommandFn = Callable[[Turn, Message, Member | None, str], None]
ButtonFn = Callable[[Turn, CallbackQuery, Member, str], None]
