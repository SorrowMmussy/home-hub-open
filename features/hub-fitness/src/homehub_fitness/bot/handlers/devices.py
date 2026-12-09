"""A watch file in the private chat.

A ``document`` whose name ends in ``.fit`` or ``.zip`` is a watch file; any other document goes
on to the photo handler ("send it as a photo") as before. In a group a watch file is ignored:
not downloaded, not answered. In the private chat:

1. Telegram's own ``file_size`` above 8 MB: refused before any download.
2. The member has not switched watch data on: the question (``services/devices.WATCH_CONSENT``)
   with [Yes, keep it] [No]. The file waits as its Telegram id in an action row
   (``watch_ask``), which goes after 24 h like an unanswered photo offer. Yes switches it on
   (audit ``watch_on``) and reads the waiting file; No keeps nothing.
3. Commit what the turn wrote so far, download (no write open), read the file in memory
   (``devices.read_upload``, no database), store the numbers, drop the bytes.
4. The reply (``bot/render_devices``), sent with ``protect_content`` and never kept for a later
   try: it holds heart-rate numbers (the same for every later change of it). Under it
   [Not this session] and [Delete], or one button a session when the matcher could not decide.

``/watch`` explains the export in four lines. ``/privacy`` shows the switch (``priv:watch``)
and [Delete my watch data] (``wt:da``: everything, one tap, audit ``watch_delete``). Every
``wt`` press checks that the activity or the waiting file is the presser's own. No log line
holds a file name, a heart rate or anything else of a file: the member id and a code at most.
At most 10 files a member a day.
"""

from typing import Any

from homehub_fitness.bot import render_devices as rdv
from homehub_fitness.bot import texts
from homehub_fitness.bot.context import Turn, parse_id
from homehub_fitness.bot.handlers import logs
from homehub_fitness.bot.telegram import CallbackQuery, Message, TelegramError
from homehub_fitness.models import ACTION_WATCH_OFFER, BotAction, Member, Workout
from homehub_fitness.services import devices
from homehub_fitness.services.common import FitnessError

VERB = "wt"
ENDINGS = (".fit", ".zip")


def is_watch_file(msg: Message) -> bool:
    doc = msg.document
    return doc is not None and not msg.photo and (doc.file_name or "").lower().endswith(ENDINGS)


def _session(turn: Turn, member: Member, workout_id: int | None) -> tuple[str, str] | None:
    w = turn.db.get(Workout, workout_id) if workout_id is not None else None
    if w is None or w.user_id != member.id:
        return None
    return w.date.isoformat(), w.name


def _render(turn: Turn, member: Member, a: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    session = _session(turn, member, a["workout_id"])
    return rdv.summary(a, session, a.get("candidates") or ())


def _show_in_place(turn: Turn, msg: Message, text: str, buttons: dict[str, Any]) -> None:
    """Change a reply that holds a file's numbers. Like the reply itself it never waits in the
    outbox (a plain table): when Telegram cannot be reached, the change is lost instead."""
    turn.edit(msg, text, buttons)
    turn.outs[-1].keep = False


def on_message(turn: Turn, msg: Message, member: Member) -> bool:
    """A ``.fit`` or ``.zip`` document, before the photo handler; False: not a watch file."""
    if not is_watch_file(msg) or msg.document is None:
        return False
    if not msg.chat.private:
        return True  # a group is no place for it: not downloaded, not answered
    doc = msg.document
    if doc.file_size is not None and doc.file_size > devices.MAX_BYTES:
        turn.reply(msg, texts.WATCH_REFUSED["too_big"])
        return True
    if logs.action_of(turn, msg.chat.id, msg.message_id) is not None:
        return True  # this message was asked about already (an update that came twice)
    if not devices.watch_on(turn.ctx(member)):
        _offer(turn, msg, member, doc.file_id)
        return True
    _take(turn, msg.chat.id, member, doc.file_id)
    return True


def _offer(turn: Turn, msg: Message, member: Member, file_id: str) -> None:
    row = BotAction(
        user_id=member.id,
        kind=ACTION_WATCH_OFFER,
        chat_id=msg.chat.id,
        message_id=msg.message_id,
        payload={"file_id": file_id},
        created_at=turn.now,
    )
    turn.db.add(row)
    turn.db.flush()
    text = texts.watch_consent(devices.WATCH_CONSENT)
    turn.say(msg.chat.id, text, texts.consent_buttons_watch(row.id))
    turn.outs[-1].action_id = row.id


def _take(turn: Turn, chat_id: int, member: Member, file_id: str) -> None:
    """Download, read and store one file, then show it. Every failure is one short line."""
    if not turn.bot.limits.take(member.id, "watch"):
        turn.say(chat_id, texts.WATCH_LIMIT)
        return
    turn.checkpoint()  # nothing is open while Telegram sends the file and while it is read
    try:
        info = turn.bot.telegram.get_file(file_id)
        if info.file_path is None or (info.file_size or 0) > devices.MAX_BYTES:
            turn.say(chat_id, texts.WATCH_REFUSED["too_big"] if info.file_path else texts.FAILED)
            return
        data = turn.bot.telegram.download(info.file_path, max_bytes=devices.MAX_BYTES)
    except TelegramError as exc:  # NetworkError goes up: the turn fails and says so
        turn.say(chat_id, texts.WATCH_REFUSED["too_big"] if exc.status == 413 else texts.FAILED)
        return
    try:
        activity, digest = devices.read_upload(data)
        del data  # the file is gone from here on; only the numbers go to the database
        out = devices.store(turn.ctx(member), activity, digest, devices.SOURCE_FILE)
    except devices.FitRefused as exc:
        turn.say(chat_id, texts.watch_refused(exc.reason))
        return
    except FitnessError as exc:  # switched off in between, or the member's limit
        turn.say(chat_id, texts.esc(exc.message) + ".")
        return
    text, buttons = _render(turn, member, out)
    turn.say(chat_id, text, buttons, protect=True)


def watch_cmd(turn: Turn, msg: Message, member: Member | None, args: str) -> None:
    """``/watch``: how to export the file, and where the member's switch stands."""
    if member is None:
        return
    state = devices.state(turn.ctx(member))
    buttons = None
    if not state["on"]:
        buttons = texts.consent_buttons_watch(0)
    elif state["activities"] or state["days"]:
        buttons = texts.keyboard([(texts.WATCH_DELETE_ALL, "wt:da")])
    text = texts.watch_help(state["on"], state["activities"], state["days"])
    if not state["on"]:
        text += "\n\n" + texts.esc(devices.WATCH_CONSENT)
    turn.reply(msg, text, buttons)


def ask(turn: Turn, msg: Message | None) -> None:
    """The question in place of a message (``/privacy``'s switch, pressed while off)."""
    turn.edit(msg, texts.watch_consent(devices.WATCH_CONSENT), texts.consent_buttons_watch(0))


# --- buttons --------------------------------------------------------------------------------


def _waiting(turn: Turn, cq: CallbackQuery, member: Member, arg: str) -> BotAction | None:
    """The waiting file a consent button names (the presser's own, not answered yet)."""
    row = logs.own_action(turn, cq, member, arg)
    if row is None:
        return None
    if row.kind != ACTION_WATCH_OFFER or row.undone_at is not None:
        turn.answer(texts.EXPIRED_BUTTON)
        return None
    return row


def _consent(turn: Turn, cq: CallbackQuery, member: Member, yes: bool, arg: str) -> None:
    msg = cq.message
    row: BotAction | None = None
    if arg != "0":
        row = _waiting(turn, cq, member, arg)
        if row is None:
            return
    file_id = str(row.payload.get("file_id") or "") if row is not None else ""
    if row is not None:  # answered: the file's reference goes either way
        row.payload, row.undone_at = {}, turn.now
        turn.db.flush()
    if not yes:
        turn.edit(msg, texts.WATCH_NOT_KEPT)
        return
    devices.set_watch(turn.ctx(member), True)
    turn.edit(msg, texts.WATCH_ON if file_id else texts.WATCH_ON_SEND)
    turn.answer(texts.DONE)
    if file_id and msg is not None:
        _take(turn, msg.chat.id, member, file_id)


def button(turn: Turn, cq: CallbackQuery, member: Member, arg: str) -> None:
    """Every ``wt:*`` press, in the private chat only."""
    msg = cq.message
    if msg is None or not msg.chat.private:
        turn.answer(texts.EXPIRED_BUTTON)
        return
    head, _, rest = arg.partition(":")
    ctx = turn.ctx(member)
    if head in ("y", "n"):
        _consent(turn, cq, member, head == "y", rest)
        return
    if head == "da":
        n, days = devices.count(ctx), devices.count_days(ctx)
        devices.delete_all_for(ctx)
        turn.edit(msg, texts.watch_deleted_all(n, days) if n or days else texts.WATCH_NOTHING)
        return
    first, _, second = rest.partition(":")
    activity_id = parse_id(first)
    if activity_id is None or head not in ("m", "x", "d"):
        turn.answer(texts.EXPIRED_BUTTON)
        return
    try:
        if head == "d":
            devices.delete(ctx, activity_id)
            turn.edit(msg, texts.WATCH_DELETED)
            return
        workout_id = parse_id(second) if head == "m" else None
        if head == "m" and workout_id is None:
            turn.answer(texts.EXPIRED_BUTTON)
            return
        out = devices.rematch(ctx, activity_id, workout_id)
    except FitnessError:  # not theirs, or gone: the same answer for both
        turn.answer(texts.EXPIRED_BUTTON)
        return
    _show_in_place(turn, msg, *_render(turn, member, out))
    turn.answer(texts.SAVED)
