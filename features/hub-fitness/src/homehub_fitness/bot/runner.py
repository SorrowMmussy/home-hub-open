"""The bot process: one loop, one update at a time.

It does not start without the data key (journal notes and photos are sealed with it). Each
cycle: check that this process is still the one instance and write the heartbeat;
``getUpdates`` (long poll, 20 s); handle each update (its writes and the new ``offset`` commit
together, so a crash replays nothing that was saved); send the replies after the commit; drain
the outbox; run the daily job and the cycle jobs (the weekly summary). Errors back off (network
1, 2, 4 … 60 s; 409 30 s; 429 ``retry_after``) and never crash the loop. A handler exception
is logged with the update id and the exception type only; its writes roll back and the member
reads "That did not work, nothing was saved". No log line holds message text, a name, a health
number or the token.
"""

import logging
import re
import secrets
import traceback
from collections import deque
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Protocol

from sqlalchemy import select, text
from sqlalchemy.orm import Session, sessionmaker

from homehub_fitness import crypto
from homehub_fitness.bot import router, texts
from homehub_fitness.bot.context import Bot, Clock, Directory, Out, SystemClock, Turn
from homehub_fitness.bot.handlers import garmin, insights, mailing, media, preview, prices, summary
from homehub_fitness.bot.limits import Limits
from homehub_fitness.bot.telegram import (
    POLL_TIMEOUT,
    NetworkError,
    Telegram,
    TelegramError,
    Update,
)
from homehub_fitness.models import BotAction, BotFile, BotOutbox, Member
from homehub_fitness.outbound.barbora import BarboraSource
from homehub_fitness.outbound.garmin_personal import GarminPersonal
from homehub_fitness.outbound.mail import Mailer, mailer_for
from homehub_fitness.runtime import Runtime
from homehub_fitness.services import emails, group, members

log = logging.getLogger("homehub_fitness.bot")

PER_CHAT_GAP = 1.1  # seconds between two messages to one chat
GROUP_PER_MINUTE = 18
LIMITED_METHODS = frozenset(
    {
        "sendMessage",
        "editMessageText",
        "editMessageReplyMarkup",
        "sendDocument",
        "sendMediaGroup",
        "sendPhoto",
        "sendPhotos",
        "sendPicture",
        "editPicture",
    }
)
SCHEMA_RETRY = 10.0
CLAIM_RETRY = 10.0
CONFLICT_WAIT = 30.0
CYCLE_RETRY = 5.0
MAX_BACKOFF = 60.0
OUTBOX_BATCH = 50
EXIT_OK, EXIT_REPLACED, EXIT_NO_TOKEN, EXIT_NO_KEY = 0, 0, 2, 2
TOKEN_PATTERN = re.compile(r"\d{6,}:[\w-]{30,}")
# Jobs that run once a day after the bot's own clean-up.
DailyJob = Callable[["Runner", Session, datetime, date], None]
DAILY_JOBS: list[DailyJob] = []
# Jobs that look at the clock every cycle and open their own sessions (the weekly summary).
CycleJob = Callable[["Runner"], None]
CYCLE_JOBS: list[CycleJob] = [
    summary.weekly, media.linkcheck_weekly, preview.due, mailing.due, garmin.due,
    insights.recap_job, insights.effort_job, prices.weekly,
]  # fmt: skip


class RedactFilter(logging.Filter):
    """The last line of defence: anything shaped like a bot token is blanked."""

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        clean = TOKEN_PATTERN.sub("[token]", message)
        if clean != message or record.args:
            record.msg, record.args = clean, None
        if record.exc_info:
            formatted = "".join(traceback.format_exception(*record.exc_info))
            record.exc_text = TOKEN_PATTERN.sub("[token]", formatted)
            record.exc_info = None
        return True


def configure_logging(level: int = logging.INFO) -> None:
    handler = logging.StreamHandler()
    handler.addFilter(RedactFilter())
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)


def read_token(path: Path) -> str | None:
    try:
        token = path.read_text().strip()
    except OSError:
        return None
    return token or None


def _keepable(out: Out) -> bool:
    """May this call wait in the outbox? Not files, photos or a button answer (stale soon), and
    nothing sent protected: the outbox is a plain table, and those words are sealed. A catalog
    picture may: it waits as its name."""
    return (
        out.keep
        and out.document is None
        and not out.photos
        and out.method != "answerCallbackQuery"
        and not out.payload.get("protect_content")
    )


def _unchanged(exc: TelegramError) -> bool:
    """Telegram's answer to an edit that changes nothing (a second tap on the same button):
    the message already shows what was asked for."""
    return "not modified" in exc.description.lower()


def _where(exc: BaseException) -> str:
    """``file:line`` of the innermost frame: enough to find a bug, no data."""
    frames = traceback.extract_tb(exc.__traceback__)
    if not frames:
        return "?"
    last = frames[-1]
    return f"{Path(last.filename).name}:{last.lineno}"


class Pictures(Protocol):
    """Catalog pictures for the sender: Telegram's file id of each, else the catalog's bytes."""

    def file_id(self, name: str) -> str | None: ...

    def png(self, name: str) -> bytes | None: ...

    def remember(self, name: str, file_id: str) -> None: ...

    def forget(self, name: str) -> None: ...


class CatalogPictures:
    """:class:`Pictures` over ``fitness_bot_files`` and the catalog's picture folder. Each
    database touch is its own short session: nothing is open while Telegram answers."""

    def __init__(self, runner: "Runner") -> None:
        self.runner = runner

    def file_id(self, name: str) -> str | None:
        with self.runner.session() as db:
            row = db.get(BotFile, name)
            return row.file_id if row is not None else None

    def png(self, name: str) -> bytes | None:
        path = self.runner.runtime.catalog.media.paths.get(name)
        return path.read_bytes() if path is not None and path.is_file() else None

    def remember(self, name: str, file_id: str) -> None:
        with self.runner.session() as db:
            row = db.get(BotFile, name)
            if row is None:
                db.add(BotFile(name=name, file_id=file_id, at=self.runner.clock.now()))
            else:
                row.file_id, row.at = file_id, self.runner.clock.now()
            db.commit()

    def forget(self, name: str) -> None:
        with self.runner.session() as db:
            row = db.get(BotFile, name)
            if row is not None:
                db.delete(row)
                db.commit()


@dataclass
class Sender:
    """Sends the bot's calls with Telegram's limits: one message per chat every 1.1 s, 18 a
    minute per group; a 429 waits ``retry_after`` and tries again."""

    telegram: Telegram
    clock: Clock
    pictures: Pictures | None = None
    last: dict[int, float] = field(default_factory=dict)
    windows: dict[int, deque[float]] = field(default_factory=dict)

    def _wait(self, chat_id: int) -> None:
        now = self.clock.monotonic()
        wait = self.last.get(chat_id, float("-inf")) + PER_CHAT_GAP - now
        if chat_id < 0:
            window = self.windows.setdefault(chat_id, deque())
            while window and now - window[0] >= 60.0:
                window.popleft()
            if len(window) >= GROUP_PER_MINUTE:
                wait = max(wait, window[0] + 60.0 - now)
        if wait > 0:
            self.clock.sleep(wait)
        at = self.clock.monotonic()
        self.last[chat_id] = at
        if chat_id < 0:
            self.windows.setdefault(chat_id, deque()).append(at)

    def send(self, out: Out) -> Any:
        chat = out.payload.get("chat_id")
        if out.method in LIMITED_METHODS and isinstance(chat, int):
            self._wait(chat)
        for _ in range(3):
            try:
                return self._do(out)
            except TelegramError as exc:
                if exc.status != 429:
                    raise
                pause = min(exc.retry_after if exc.retry_after is not None else 5.0, 300.0)
                log.warning("telegram %s: 429, waiting %.0f s", out.method, pause)
                self.clock.sleep(pause)
        raise TelegramError(out.method, 429)

    def _picture(self, out: Out) -> dict[str, Any]:
        """A catalog picture: by Telegram's file id when one is kept; a file id Telegram no
        longer knows (400 naming the file) is dropped and the picture uploaded again; the new
        id is kept. ``editPicture`` puts it in place of the picture of a message of ours
        (a card becomes the next one), the same way."""
        name, p = str(out.picture), out.payload
        if self.pictures is None:
            raise LookupError("no picture store")
        chat = int(p["chat_id"])
        edit = int(p["message_id"]) if out.method == "editPicture" else None
        kw: dict[str, Any] = {"caption": p.get("caption"), "reply_markup": p.get("reply_markup")}
        if edit is None:
            kw["disable_notification"] = bool(p.get("disable_notification"))

        def go(**picture: Any) -> tuple[dict[str, Any], str | None]:
            if edit is not None:
                made = self.telegram.edit_picture(chat, edit, **picture, **kw)
                return {"message_id": edit, "chat": {"id": chat}}, made
            sent, made = self.telegram.send_picture(chat, **picture, **kw)
            return {"message_id": sent.message_id, "chat": {"id": sent.chat_id}}, made

        known = self.pictures.file_id(name)
        if known is not None:
            try:
                return go(file_id=known)[0]
            except TelegramError as exc:
                if exc.status != 400 or "file" not in exc.description.lower():
                    raise  # a bad caption or button is not cured by uploading again
                self.pictures.forget(name)
        png = self.pictures.png(name)
        if png is None:
            raise LookupError("not a catalog picture")
        result, file_id = go(png=png)
        if file_id:
            self.pictures.remember(name, file_id)
        return result

    def _do(self, out: Out) -> Any:
        if out.picture is not None:
            return self._picture(out)
        if out.photos:
            chat, captions = int(out.payload["chat_id"]), list(out.payload.get("captions", []))
            if len(out.photos) == 1:
                caption = captions[0] if captions else None
                return self.telegram.send_photo(chat, out.photos[0], caption=caption)
            return self.telegram.send_media_group(chat, out.photos, captions=captions)
        if out.document is not None:
            name, content = out.document
            p = out.payload
            return self.telegram.send_document(
                int(p["chat_id"]), name, content, caption=p.get("caption")
            )
        return self.telegram.call(out.method, out.payload)


class Runner:
    def __init__(
        self,
        runtime: Runtime,
        telegram: Telegram,
        clock: Clock | None = None,
        *,
        poll_timeout: int = POLL_TIMEOUT,
        instance: str | None = None,
        mailer: Mailer | None = None,
        garmin_factory: garmin.Factory | None = None,
        prices_factory: prices.Factory | None = None,
    ) -> None:
        clock = clock or SystemClock()
        self.bot = Bot(runtime, telegram, clock, Limits(clock.monotonic), Directory())
        self.clock = clock
        self.instance = instance or secrets.token_hex(8)
        self.poll_timeout = poll_timeout
        self.sender = Sender(telegram, clock, CatalogPictures(self))
        self.bot.sender = self.sender.send
        self.offset = 0
        self.saved_offset = 0
        self.stopping = False
        self.backoff = 0.0
        self.daily_done: date | None = None
        self.memory: dict[str, Any] = {}  # what cycle jobs remember (the week last summed up)
        # HUB_FITNESS_MAIL=off gives the NullMailer, which opens nothing
        self.mailer: Mailer = mailer if mailer is not None else mailer_for(runtime.config)
        # makes the client of the owner's Garmin key (the tests' fake transport);
        # HUB_FITNESS_GARMIN=off never calls it
        self.garmin_factory: garmin.Factory = garmin_factory or GarminPersonal
        # makes the Barbora page fetcher (the tests' fake
        # transport); HUB_FITNESS_PRICE_IMPORT=off never calls it
        self.prices_factory: prices.Factory = prices_factory or BarboraSource

    # --- plumbing -----------------------------------------------------------------------------

    @property
    def runtime(self) -> Runtime:
        return self.bot.runtime

    @property
    def telegram(self) -> Telegram:
        return self.bot.telegram

    @contextmanager
    def session(self) -> Iterator[Session]:
        db = self.runtime.session_factory()
        try:
            yield db
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def stop(self) -> None:
        self.stopping = True

    # --- start --------------------------------------------------------------------------------

    def schema_ready(self) -> bool:
        """Every alembic head of this code (core and fitness) is in the database."""
        from alembic.script import ScriptDirectory
        from homehub.migrate import make_config

        from homehub_fitness import MIGRATIONS

        engine = self.runtime.session_factory.kw["bind"]
        heads = set(
            ScriptDirectory.from_config(make_config(engine, {"fitness": MIGRATIONS})).get_heads()
        )
        try:
            with engine.connect() as conn:
                have = set(conn.execute(text("SELECT version_num FROM alembic_version")).scalars())
        except Exception:  # no table yet: not migrated
            return False
        return heads <= have

    def wait_for_schema(self, tries: int | None = None) -> bool:
        """The bot never migrates: it waits (every 10 s) until the web app has."""
        n = 0
        while not self.schema_ready():
            if n == 0:
                log.warning("database schema is behind the code; waiting for the migration")
            n += 1
            if self.stopping or (tries is not None and n >= tries):
                return False
            self.clock.sleep(SCHEMA_RETRY)
        return True

    def claim(self, tries: int | None = None) -> bool:
        """Become the one instance. While another one beats (heartbeat under 90 s), wait."""
        n = 0
        while True:
            now = self.clock.now()
            with self.session() as db:
                row = group.get_state(db, "instance")
                beat = group.heartbeat_at(db)
                other = row is not None and row.value not in (None, self.instance)
                alive = beat is not None and now - beat < group.HEARTBEAT_FRESH
                if not (other and alive):
                    group.put_state(db, "instance", self.instance, now)
                    group.put_state(db, "heartbeat", {"instance": self.instance}, now)
                    offset = group.get_state(db, "offset")
                    db.commit()
                    self.offset = self.saved_offset = int(offset.value) if offset else 0
                    return True
            if n == 0:
                log.warning("another bot instance is running; waiting")
            n += 1
            if self.stopping or (tries is not None and n >= tries):
                return False
            self.clock.sleep(CLAIM_RETRY)

    def hello(self, tries: int | None = None) -> bool:
        """``getMe`` (saved as the ``me`` state row for the Hub) and the command menu."""
        n = 0
        while not self.stopping:
            try:
                me = self.telegram.get_me()
                break
            except (NetworkError, TelegramError) as exc:
                n += 1
                if tries is not None and n >= tries:
                    return False
                self._pause_for(exc)
        else:
            return False
        self.bot.me = me
        value = {
            "id": me.id,
            "username": me.username,
            "can_read_all_group_messages": me.can_read_all_group_messages,
            "can_join_groups": me.can_join_groups,
        }
        with self.session() as db:
            group.put_state(db, "me", value, self.clock.now())
            db.commit()
        if not me.can_read_all_group_messages:
            log.warning("privacy mode is on: the bot sees only commands in groups")
        self.set_commands()
        self.publish_outbound()
        return True

    def set_commands(self) -> None:
        """The command menu: the long list with /how first in private chats, a short one in
        groups and anywhere else. One that fails is logged; the bot starts all the same."""
        menus: tuple[tuple[Any, dict[str, Any] | None], ...] = (
            (texts.GROUP_COMMANDS, None),
            (texts.PRIVATE_COMMANDS, texts.PRIVATE_SCOPE),
            (texts.GROUP_COMMANDS, texts.GROUP_SCOPE),
        )
        for commands, scope in menus:
            try:
                self.telegram.set_my_commands(commands, scope)
            except (NetworkError, TelegramError) as exc:
                log.warning("setMyCommands failed: %s", exc)

    def publish_outbound(self, **states: dict[str, Any]) -> None:
        """What this process sends by itself, for the web process, which cannot see the bot's
        switches: ``fitness_bot_state["outbound"]``, written only when
        something changed. ``states``: more parts, or more facts of a part."""
        config = self.runtime.config
        parts: dict[str, dict[str, Any]] = {
            "preview": {"mode": config.preview},
            "linkcheck": {"mode": config.linkcheck},
            "mail": {"mode": config.mail, "provider": config.mail_provider},
            "garmin": {"mode": config.garmin},
            "prices": {"mode": config.price_import},
        }
        for name, facts in states.items():
            parts[name] = parts.get(name, {}) | dict(facts)
        with self.session() as db:
            row = group.get_state(db, "outbound")
            before = dict(row.value) if row is not None and isinstance(row.value, dict) else {}
            value = before | parts
            if value != before:
                group.put_state(db, "outbound", value, self.clock.now())
                db.commit()

    def keys_ready(self) -> bool:
        """The data key is there and readable: without it the bot does not start."""
        try:
            self.bot.keys()
        except crypto.MasterKeyError as exc:
            log.error("data key %s (HUB_FITNESS_DATA_KEY_FILE); not starting", exc.reason)
            return False
        return True

    def start(self, tries: int | None = None) -> bool:
        return (
            self.keys_ready()
            and self.wait_for_schema(tries)
            and self.claim(tries)
            and self.hello(tries)
        )

    def run(self, cycles: int | None = None) -> int:
        if not self.start():
            return EXIT_OK
        log.info("bot running as instance %s", self.instance)
        n = 0
        while not self.stopping and (cycles is None or n < cycles):
            n += 1
            try:
                if not self.cycle():
                    return EXIT_REPLACED
            except Exception as exc:  # the database was locked or away: wait, never crash
                log.error("cycle failed: %s at %s", type(exc).__name__, _where(exc))
                self.clock.sleep(CYCLE_RETRY)
        self.release()
        return EXIT_OK

    def release(self) -> None:
        """A clean stop: free the instance row, so a successor starts at once."""
        with self.session() as db:
            row = group.get_state(db, "instance")
            if row is not None and row.value == self.instance:
                group.put_state(db, "instance", None, self.clock.now())
                db.commit()

    # --- one cycle ----------------------------------------------------------------------------

    def _pause_for(self, exc: Exception) -> None:
        if isinstance(exc, TelegramError) and exc.status == 409:
            log.warning("telegram getUpdates: 409, another poller; waiting %.0f s", CONFLICT_WAIT)
            self.clock.sleep(CONFLICT_WAIT)
            return
        if isinstance(exc, TelegramError) and exc.status == 429:
            pause = min(exc.retry_after if exc.retry_after is not None else 5.0, 300.0)
            log.warning("telegram %s: 429, waiting %.0f s", exc.method, pause)
            self.clock.sleep(pause)
            return
        if isinstance(exc, TelegramError) and exc.status in (401, 404):
            log.error("telegram rejected the token (%s); waiting %.0f s", exc.status, MAX_BACKOFF)
            self.clock.sleep(MAX_BACKOFF)
            return
        self.backoff = min(MAX_BACKOFF, self.backoff * 2 if self.backoff else 1.0)
        log.warning("telegram unreachable (%s); retry in %.0f s", exc, self.backoff)
        self.clock.sleep(self.backoff)

    def beat(self) -> bool:
        """Still the instance? Then the heartbeat. False: another instance took over."""
        now = self.clock.now()
        with self.session() as db:
            row = group.get_state(db, "instance")
            if row is None or row.value != self.instance:
                log.warning("another bot instance took over; stopping")
                return False
            group.put_state(db, "heartbeat", {"instance": self.instance}, now)
            if self.bot.directory.due(self.clock.monotonic()):
                self.bot.directory.load(db, self.clock.monotonic())
            db.commit()
        return True

    def cycle(self) -> bool:
        if not self.beat():
            return False
        try:
            updates = self.telegram.get_updates(self.offset, self.poll_timeout)
        except (NetworkError, TelegramError) as exc:
            self._pause_for(exc)
            return True
        self.backoff = 0.0
        for update in updates:
            if update.update_id < self.offset:  # delivered again: already handled
                continue
            self.handle(update)
        self.save_offset()
        for step in (self.drain_outbox, self.daily, self.cycle_jobs):
            try:  # one failing step never starves the next ones
                step()
            except Exception as exc:
                name = getattr(step, "__name__", "step")
                log.error("%s failed: %s at %s", name, type(exc).__name__, _where(exc))
        return True

    def save_offset(self) -> None:
        if self.offset == self.saved_offset:
            return
        with self.session() as db:
            group.put_state(db, "offset", self.offset, self.clock.now())
            db.commit()
        self.saved_offset = self.offset

    def handle(self, update: Update) -> None:
        """One update: route it; its writes and the new offset commit together; then reply."""
        turn = Turn(self.bot, update)
        after = update.update_id + 1
        try:
            router.route(turn)
            if turn.used_db:
                group.put_state(turn.db, "offset", after, turn.now)
                turn.commit()
                self.saved_offset = after
        except Exception as exc:
            turn.rollback()
            log.warning(
                "update %s failed: %s at %s", update.update_id, type(exc).__name__, _where(exc)
            )
            self.bot.directory.stale = True
            turn.outs = self._failure(turn)
        finally:
            turn.close()
            self.offset = after
        turn.answer()  # every button press is answered
        self.deliver(turn.outs)

    def _failure(self, turn: Turn) -> list[Out]:
        u = turn.update
        turn.outs, turn.answered = [], False
        msg = u.message or (u.callback.message if u.callback is not None else None)
        if u.callback is not None:
            turn.answer(texts.FAILED)
        elif msg is not None and msg.chat.private:
            turn.say(msg.chat.id, texts.FAILED)
        elif msg is not None and self.bot.directory.allows(msg.chat.id):
            turn.say(msg.chat.id, texts.FAILED, reply_to=msg.message_id)
        return turn.outs

    # --- sending ------------------------------------------------------------------------------

    def deliver(self, outs: list[Out]) -> None:
        for out in outs:
            try:
                sent = self.sender.send(out)
                if out.action_id is not None and isinstance(sent, dict):
                    self._remember_reply(out.action_id, sent.get("message_id"))
                if out.then:  # only now: what this message took the place of goes
                    self.deliver(list(out.then))
            except TelegramError as exc:
                log.info("telegram %s: %s", out.method, exc.status)
                if exc.status == 403 and out.method == "sendMessage":
                    self._cannot_dm(out)
                if out.otherwise and exc.status == 400 and not _unchanged(exc):
                    self.deliver(list(out.otherwise))  # not in place, then: as a new message
            except NetworkError as exc:
                kept = _keepable(out)
                log.warning(
                    "telegram %s: %s; %s", out.method, exc.reason, "kept in the outbox" if kept
                    else "not kept",
                )  # fmt: skip
                if kept:
                    self._keep(out)
            except Exception as exc:  # a bug in one call: log it, send the rest
                log.error("telegram %s: %s at %s", out.method, type(exc).__name__, _where(exc))

    def _remember_reply(self, action_id: int, message_id: Any) -> None:
        """The bot's reply to a log: an edit of the member's message edits this one."""
        if not isinstance(message_id, int):
            return
        with self.session() as db:
            row = db.get(BotAction, action_id)
            if row is not None:
                row.reply_message_id = message_id
                db.commit()

    def send(self, out: Out) -> int | None:
        """One call from a job, now, through the rate-limited sender; the sent message's id.
        It raises what Telegram answers (``TelegramError``, ``NetworkError``): the job decides
        what a failure means. Call it with no database write open."""
        sent = self.sender.send(out)
        message_id = sent.get("message_id") if isinstance(sent, dict) else None
        return message_id if isinstance(message_id, int) else None

    def send_card(
        self, chat_id: int, name: str, caption: str, buttons: dict[str, Any] | None = None
    ) -> None:
        """A catalog picture card from a job, which has no :class:`Turn` (the preview):
        the same path as ``Turn.photo_card``; call it with no database write open."""
        payload: dict[str, Any] = {"chat_id": chat_id, "caption": caption}
        if buttons is not None:
            payload["reply_markup"] = buttons
        self.deliver([Out("sendPicture", payload, picture=name)])

    def _keep(self, out: Out) -> None:
        chat = out.payload.get("chat_id")
        if not isinstance(chat, int):
            return
        payload = out.payload | ({"picture": out.picture} if out.picture is not None else {})
        with self.session() as db:
            group.enqueue(db, chat, out.method, payload, self.clock.now())
            db.commit()

    def _cannot_dm(self, out: Out) -> None:
        """A private message bounced (they never opened the chat or blocked the bot)."""
        chat = out.payload.get("chat_id")
        if not isinstance(chat, int) or chat <= 0:
            return
        with self.session() as db:
            row = members.by_telegram(db, chat)
            if row is not None and row.can_dm:
                row.can_dm = False
                db.commit()
        if out.fallback_chat is not None:
            button = texts.keyboard(
                [("Open me in private", "url:" + texts.start_url(self.bot.username))]
            )
            line = Out(
                "sendMessage",
                {"chat_id": out.fallback_chat, "text": "Open me in private first.",
                 "reply_markup": button},
            )  # fmt: skip
            try:
                self.sender.send(line)
            except (NetworkError, TelegramError) as exc:
                log.info("telegram sendMessage: %s", exc)

    # --- the outbox ---------------------------------------------------------------------------

    def render(self, db: Session, row: BotOutbox) -> Out | None:
        """An outbox row as a Telegram call; a notice gets its words here. None: nothing to say."""
        if row.method == "sendPicture":  # a catalog picture waits as its name
            card = dict(row.payload) | {"chat_id": row.chat_id}
            name = card.pop("picture", None)
            return Out(row.method, card, picture=name) if isinstance(name, str) else None
        if row.method != "notice":
            return Out(row.method, dict(row.payload) | {"chat_id": row.chat_id})
        kind = row.payload.get("kind")
        member_id = row.payload.get("member_id")
        subject = db.get(Member, member_id) if isinstance(member_id, int) else None
        buttons = None
        if kind in ("pending", "back"):
            wanted = ("pending",) if kind == "pending" else ("left", "removed")
            if subject is None or subject.status not in wanted:
                return None
            body = texts.ask_approve(
                subject.display_name, subject.tg_username, subject.id, back=kind == "back"
            )
            buttons = texts.approve_buttons(subject.id)
        elif kind == "email_ask":  # to the owner: the masked address only, while it waits
            email = emails.row(db, subject.id) if subject is not None else None
            if subject is None or subject.status != "active" or email is None:
                return None
            if email.state != "asked":
                return None
            body = texts.email_ask(
                subject.display_name, subject.tg_username, subject.id, email.masked
            )
            buttons = texts.email_buttons(subject.id, emails.stamp(email))
        elif kind in texts.HUB_NOTICE_TEXT and subject is not None and subject.core_user_id:
            body = texts.HUB_NOTICE_TEXT[str(kind)]  # a Hub login: no 30-day rule
        elif kind in texts.NOTICE_TEXT:
            body = texts.NOTICE_TEXT[str(kind)]
        else:
            return None
        payload: dict[str, Any] = {"chat_id": row.chat_id, "text": body, "parse_mode": "HTML"}
        if buttons is not None:
            payload["reply_markup"] = buttons
        return Out("sendMessage", payload)

    def _render_safe(self, db: Session, row: BotOutbox) -> tuple[Out | None, str | None]:
        """:meth:`render`, or the reason it broke (that row is then never tried again)."""
        try:
            return self.render(db, row), None
        except Exception as exc:
            log.error("outbox row %s: %s at %s", row.id, type(exc).__name__, _where(exc))
            return None, f"bug {type(exc).__name__}"[:120]

    def drain_outbox(self) -> int:
        """Send what the web API and the jobs left; each row once (``sent_at``)."""
        with self.session() as db:
            rows = db.scalars(
                select(BotOutbox)
                .where(
                    BotOutbox.sent_at.is_(None),
                    BotOutbox.attempts < group.OUTBOX_MAX_ATTEMPTS,
                )
                .order_by(BotOutbox.id)
                .limit(OUTBOX_BATCH)
            ).all()
            jobs = [(row.id, *self._render_safe(db, row)) for row in rows]
            db.rollback()  # reads only; nothing is open while sending
        sent = 0
        for row_id, out, broken in jobs:
            error: str | None = broken
            final = broken is not None
            if out is None and broken is None:
                error, final = "nothing to say", True
            elif out is not None:
                try:
                    self.sender.send(out)
                except TelegramError as exc:
                    error, final = f"telegram {exc.status}", exc.status in (400, 403, 404)
                    if exc.status == 403:
                        self._cannot_dm(out)
                except NetworkError as exc:
                    error = f"network {exc.reason}"[:120]
                except Exception as exc:  # a bug, not Telegram: this row never goes again
                    error, final = f"bug {type(exc).__name__}"[:120], True
                    log.error("outbox row %s: %s at %s", row_id, type(exc).__name__, _where(exc))
            with self.session() as db:
                row = db.get(BotOutbox, row_id)
                if row is not None:
                    row.attempts += 1
                    if error is None:
                        row.sent_at, row.error = self.clock.now(), None
                        sent += 1
                    else:
                        row.error = error
                        if final:
                            row.attempts = max(row.attempts, group.OUTBOX_MAX_ATTEMPTS)
                    db.commit()
            if error is not None and error.startswith("network"):
                break  # Telegram is away: the rest waits for the next cycle
        if sent:
            self.bot.directory.stale = True  # notices follow member changes made in the Hub
        return sent

    # --- jobs ---------------------------------------------------------------------------------

    def daily(self) -> None:
        """Once a day: delete members 30 days after leaving, purge old bot rows, daily jobs."""
        now = self.clock.now()
        today = self.bot.today(now)
        if self.daily_done == today:
            return
        with self.session() as db:
            row = group.get_state(db, "daily")
            if row is not None and row.value == today.isoformat():
                self.daily_done = today
                return
            due = [m.id for m in group.due_for_deletion(db, today)]
        outcomes = [self.delete_expired(member_id, now, today) for member_id in due]
        purged: dict[str, int] = {}
        try:  # a bug here is logged once a day, not every cycle; the purge catches up tomorrow
            with self.session() as db:
                purged = group.purge(db, now)
                for job in DAILY_JOBS:
                    job(self, db, now, today)
                db.commit()
        except Exception as exc:
            log.error("daily clean-up failed: %s at %s", type(exc).__name__, _where(exc))
        with self.session() as db:
            group.put_state(db, "daily", today.isoformat(), now)
            db.commit()
        self.daily_done = today
        self.bot.directory.stale = True
        counts = purged | {f"members {k}": outcomes.count(k) for k in ("deleted", "failed")}
        log.info("daily job done: %s", ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))

    def delete_expired(self, member_id: int, now: datetime, today: date) -> str:
        """Delete one member 30 days after leaving in its own transaction, so one that
        fails (logged with the member id and the exception type only) neither stops the others
        nor the clean-up; its rows stay for tomorrow's try. ``deleted``, ``skipped`` (back in, or
        gone meanwhile) or ``failed``."""
        try:
            with self.session() as db:
                member = db.get(Member, member_id)
                if member is None or not group.is_due(member, today):
                    return "skipped"
                ctx = self.runtime.ctx_for(db, member.id, today=today, now=lambda: now)
                group.forget(ctx, member, actor_id=None, detail="expired")
                db.commit()
        except Exception as exc:
            log.error(
                "deleting member %s failed: %s at %s", member_id, type(exc).__name__, _where(exc)
            )
            return "failed"
        return "deleted"

    def cycle_jobs(self) -> None:
        """Each job decides from the clock whether it is due; one failing does not stop the
        others or the loop (logged with the exception type and place only)."""
        for job in CYCLE_JOBS:
            try:
                job(self)
            except Exception as exc:
                log.warning(
                    "job %s failed: %s at %s", job.__name__, type(exc).__name__, _where(exc)
                )


def health(
    factory: sessionmaker[Session], now: datetime, fresh: timedelta = group.HEARTBEAT_FRESH
) -> bool:
    """The container health check: a heartbeat younger than 90 s (no catalog is loaded)."""
    with factory() as db:
        at = group.heartbeat_at(db)
    return at is not None and now - at < fresh
