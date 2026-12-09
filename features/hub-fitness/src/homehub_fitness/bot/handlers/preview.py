"""Tomorrow's workout in the private chat.

**The job** (:func:`due`, a cycle job next to the weekly summary; only with
``HUB_FITNESS_PREVIEW=on``): at most once a minute it asks ``services/preview.due`` who is due
(two queries) and sends at most 3 members a cycle, so the bot keeps answering at 18:00. For
each member, in this order:

1. build the session (``preview.build``; it may commit, so nothing of ours is written yet);
2. one short transaction: the row as ``claimed`` (or ``skipped`` with its reason: a rest day
   is decided once), committed **before** any send;
3. with no session open: the summary to the member's own Telegram id (never a group), then the
   picture cards, silently (a card that fails, for any reason, never fails the preview);
4. one short transaction: ``sent`` with the message ids, or ``failed`` (tried again after 10
   minutes, 3 attempts in all), or ``skipped`` ``no_dm`` when the member blocked the bot.

A crash between 3 and 4 can send one preview twice (accepted, like the outbox). Log lines hold
the member id, the date and a code.

**The member's side**: ``/tomorrow`` (the settings; ``/tomorrow 19:30``, ``on``, ``off``,
``now``, a zone name), the last question of ``/setup``, and the ``pv`` buttons:

- under a preview: ``pv:how:<preview id>`` (every card), ``pv:swap:<preview id>`` (the
  session's exercises as ``sw:<slot id>`` buttons; ``pv:back:<preview id>``), ``pv:time``,
  ``pv:off``;
- in the settings: ``pv:s:<what>`` (``on``, ``off``, ``no``, ``now``, ``time``, ``tz``,
  ``cards``, ``back``), ``pv:t:<HHMM>``, ``pv:z:<n>``, ``pv:c:<mode>``.

``pv`` stays pressable for 72 hours (a preview sent at 18:00 is a day old by the session) and
checks state instead: the preview row is the presser's own, the slots are read from the
presser's own program. After a swap made from a preview the summary is edited in place
(:func:`refresh`). "Show it now" has its own row (channel ``now``), so it never stands in the
evening job's way.
"""

import logging
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING, Any

from homehub_fitness.bot import render_preview as rpv
from homehub_fitness.bot import texts
from homehub_fitness.bot.context import Out, Turn, parse_id
from homehub_fitness.bot.handlers import programs
from homehub_fitness.bot.telegram import (
    CallbackQuery,
    Message,
    NetworkError,
    TelegramError,
    message_payload,
)
from homehub_fitness.models import Member, PreviewRow, Program, ProgramDay
from homehub_fitness.schemas import NotifyIn
from homehub_fitness.services import media_status, notify, workouts
from homehub_fitness.services import preview as svc
from homehub_fitness.services.common import Ctx, FitnessError, get_profile

if TYPE_CHECKING:
    from homehub_fitness.bot.runner import Runner

log = logging.getLogger("homehub_fitness.bot")

BUTTON_AGE = timedelta(hours=72)  # how long ``pv`` stays pressable (the router's age)
SCAN_EVERY = 60.0  # seconds between two scans for due previews
HOW_EVERY = 300.0  # [How to do them]: once in 5 minutes a member
NOW_EVERY = 30.0  # "show it now": once in 30 seconds a member (it sends cards too)
MAX_PER_CYCLE = 3  # members a cycle: the sender waits 1.1 s between messages to one chat
SCAN = "preview_scan"  # the runner's memory: when the last scan ran (monotonic)


# --- the job --------------------------------------------------------------------------------


def due(runner: "Runner") -> None:
    """A cycle job: send tomorrow's session to the members whose time has come."""
    config = runner.runtime.config
    if config.preview != "on":
        return
    mono = runner.clock.monotonic()
    if mono - float(runner.memory.get(SCAN, float("-inf"))) < SCAN_EVERY:
        return
    now = runner.clock.now()
    with runner.session() as db:
        found = svc.due(db, now, config.tz)
        db.rollback()  # reads only
    # more than fit in this cycle: the next cycle scans again at once
    runner.memory[SCAN] = mono if len(found) <= MAX_PER_CYCLE else float("-inf")
    for item in found[:MAX_PER_CYCLE]:
        send_one(runner, item, now)


def _build(runner: "Runner", item: svc.Due, now: datetime) -> tuple[svc.Preview | svc.Skip, Any]:
    """Step 1: (the preview or the skip, what the send needs). None: the member changed since
    the scan (left, switched it off) and nothing is to be done."""
    with runner.session() as db:
        member = db.get(Member, item.member_id)
        n = notify.row(db, item.member_id)
        if (
            member is None
            or member.status != "active"
            or member.tg_user_id is None
            or n is None
            or n.preview not in notify.TELEGRAM_MODES
        ):
            return svc.Skip("off"), None
        to = (member.tg_user_id, n.cards)
        if not member.can_dm:
            return svc.Skip("no_dm"), to
        ctx = runner.runtime.ctx_for(db, member.id, today=item.local_date, now=lambda: now)
        profile = get_profile(ctx)
        if profile is None:
            return svc.Skip("no_profile"), to
        built = svc.build(ctx, profile, item.for_date)
        db.rollback()  # the build's own commit (an old session closed) is done; reads only
        return built, to


def send_one(runner: "Runner", item: svc.Due, now: datetime) -> None:
    """One member's preview: build, claim, send, mark (see the module text)."""
    reason: str | None = None
    try:
        built, to = _build(runner, item, now)
    except Exception as exc:  # a bug in the build: counted as a failed attempt, never a loop
        built, to = svc.Skip(f"error:{type(exc).__name__}"), (0, "none")
        log.warning(
            "preview: member %s, %s: build failed: %s at %s",
            item.member_id, item.for_date, type(exc).__name__, _where(exc),
        )  # fmt: skip
    if to is None:
        return
    chat_id, cards_mode = to
    with runner.session() as db:
        preview_id = svc.claim(db, item.member_id, item.for_date, svc.TELEGRAM, now)
        if preview_id is None:
            return
        if isinstance(built, svc.Skip):
            reason = built.reason
            state = svc.FAILED if reason.startswith("error:") else svc.SKIPPED
            svc.mark(db, preview_id, state, now, reason=reason)
        db.commit()
    if isinstance(built, svc.Skip):
        log.info("preview: member %s, %s: %s", item.member_id, item.for_date, reason)
        return
    # No database session is open from here until the mark.
    catalog = runner.runtime.catalog
    buttons = rpv.summary_buttons(preview_id, catalog, rpv.slots_of(built))
    body = message_payload(chat_id, rpv.summary(built, item.local_date), buttons)
    try:
        summary_id = runner.send(Out("sendMessage", body))
    except TelegramError as exc:
        blocked = exc.status == 403
        state = svc.SKIPPED if blocked else svc.FAILED
        reason = "no_dm" if blocked else f"error:telegram{exc.status}"
        _mark(runner, preview_id, state, reason=reason, blocked=item.member_id if blocked else None)
        log.info("preview: member %s, %s: %s", item.member_id, item.for_date, reason)
        return
    except NetworkError:
        _mark(runner, preview_id, svc.FAILED, reason="error:network")
        log.info("preview: member %s, %s: error:network", item.member_id, item.for_date)
        return
    card_ids: list[int] = []
    for e in rpv.cards_for(built, cards_mode):
        try:
            sent = runner.send(_card_out(chat_id, rpv.card(catalog, e)))
        except Exception as exc:
            # The summary arrived: that is the preview. Whatever a card does (Telegram, the
            # network, a bug in one card), the row must still be marked, or the summary would
            # go out again in 10 minutes.
            log.info(
                "preview: member %s, %s: a card failed: %s",
                item.member_id, item.for_date, type(exc).__name__,
            )  # fmt: skip
            if isinstance(exc, (TelegramError, NetworkError)):
                break  # the next card would meet the same answer
            continue
        if sent is not None:
            card_ids.append(sent)
    _mark(runner, preview_id, svc.SENT, message_ids={"summary": summary_id, "cards": card_ids})
    log.info(
        "preview: member %s, %s: sent with %s cards", item.member_id, item.for_date, len(card_ids)
    )


def _where(exc: BaseException) -> str:
    from homehub_fitness.bot.runner import _where as where

    return where(exc)


def _mark(
    runner: "Runner",
    preview_id: int,
    state: str,
    *,
    reason: str | None = None,
    message_ids: dict[str, Any] | None = None,
    blocked: int | None = None,
) -> None:
    """Step 4, one short transaction; ``blocked``: that member can no longer be written to."""
    with runner.session() as db:
        svc.mark(db, preview_id, state, runner.clock.now(), reason=reason, message_ids=message_ids)
        member = db.get(Member, blocked) if blocked is not None else None
        if member is not None and member.can_dm:
            member.can_dm = False
        db.commit()


def _card_out(chat_id: int, card: Any) -> Out:
    """A card as a call: the picture by name with its caption, else the caption as text. Sent
    without a sound (the summary already rang), and never protected: a catalog drawing."""
    if card.picture is None:
        return Out("sendMessage", message_payload(chat_id, card.caption, card.buttons, None, True))
    payload: dict[str, Any] = {
        "chat_id": chat_id,
        "caption": card.caption,
        "disable_notification": True,
    }
    if card.buttons is not None:
        payload["reply_markup"] = card.buttons
    return Out("sendPicture", payload, picture=card.picture)


# --- the member's clock and choices ---------------------------------------------------------


def _local(turn: Turn, member: Member) -> date:
    """The member's own today (their zone moves the clock)."""
    n = notify.row(turn.db, member.id)
    return notify.local_now(n, turn.now, turn.bot.runtime.config.tz).date()


def _ctx(turn: Turn, member: Member, local: date) -> Ctx:
    return turn.bot.runtime.ctx_for(turn.db, member.id, today=local, now=lambda: turn.now)


def _view(turn: Turn, member: Member) -> tuple[str, dict[str, Any]]:
    paused = turn.bot.runtime.config.preview != "on"
    return rpv.settings(notify.get(turn.ctx(member)), paused=paused)


def _put(turn: Turn, member: Member, **fields: Any) -> str | None:
    """Change the member's choices; the sentence to say when the rules refuse it."""
    try:
        notify.put(turn.ctx(member), NotifyIn(**fields))
    except FitnessError as exc:
        return f"{exc.message}."
    except ValueError:  # pydantic: a value the schema does not take
        return texts.TOMORROW_USAGE
    return None


def _current(turn: Turn, member: Member) -> str:
    return str(notify.values(notify.row(turn.db, member.id))["preview"])


def _on(turn: Turn, member: Member) -> str:
    """The channel with Telegram switched on (the mail, if on, stays on)."""
    return notify.with_telegram(_current(turn, member))


def _timed(turn: Turn, member: Member) -> str:
    """The channel when a time is picked: as it is, or Telegram when everything was off."""
    current = _current(turn, member)
    return current if current != "off" else "telegram"


def settings(turn: Turn, chat_id: int, member: Member) -> None:
    """The settings view as a new message (``/start tomorrow`` uses it too)."""
    text, buttons = _view(turn, member)
    turn.say(chat_id, text, buttons)


def tomorrow_cmd(turn: Turn, msg: Message, member: Member | None, args: str) -> None:
    """``/tomorrow``: the settings. With a word: ``on``, ``off``, ``now``, a time (``19:30``)
    or a zone (``Europe/Riga``). The answer is always private."""
    if member is None:
        return
    dest = programs._dest(turn, msg, member, "tomorrow")
    if dest is None:
        return
    word = args.strip()
    low = word.lower()
    said: str | None = None
    if low in ("now", "show"):
        if show_now(turn, member, dest.chat_id, fallback=dest.group):
            programs._told(turn, msg, dest)
        return
    if low in ("off", "stop"):
        said = _put(turn, member, preview="off")
    elif low == "on":
        said = _put(turn, member, preview=_on(turn, member))
    elif (at := notify.parse_time(word)) is not None:
        said = _put(turn, member, preview=_timed(turn, member), preview_time=at)
    elif "/" in word:
        said = _put(turn, member, tz=word[:40])
    elif word:
        said = texts.TOMORROW_USAGE
    if said is not None:
        programs._say(turn, dest, texts.esc(said) if said != texts.TOMORROW_USAGE else said)
    else:
        text, buttons = _view(turn, member)
        programs._say(turn, dest, text, buttons)
    programs._told(turn, msg, dest)


# --- show it now ----------------------------------------------------------------------------


def show_now(turn: Turn, member: Member, chat_id: int, *, fallback: int | None = None) -> bool:
    """The member's local tomorrow, built now. It has its own row (channel ``now``), claimed
    and committed before the summary goes out, so its buttons work like a preview's. False
    when it could not be sent (the member is told) or came too soon again."""
    if not turn.bot.limits.hint_due(("pv_now", member.id), NOW_EVERY):
        turn.say(chat_id, texts.SENT_A_MOMENT_AGO, fallback_chat=fallback)
        return False
    local = _local(turn, member)
    ctx = _ctx(turn, member, local)
    profile = get_profile(ctx)
    if profile is None:
        turn.say(chat_id, texts.NEED_SETUP, fallback_chat=fallback)
        return True
    for_date = local + timedelta(days=1)
    built = svc.build(ctx, profile, for_date)
    if isinstance(built, svc.Skip):
        text = (
            texts.NO_PROGRAM
            if built.reason == "no_program"
            else rpv.nothing(built.reason, for_date, local, built.next)
        )
        turn.say(chat_id, text, fallback_chat=fallback)
        return True
    preview_id = svc.claim(turn.db, member.id, for_date, svc.NOW, turn.now, redo=True)
    if preview_id is None:  # pragma: no cover - redo always claims
        turn.say(chat_id, texts.FAILED)
        return False
    catalog = turn.bot.runtime.catalog
    buttons = rpv.summary_buttons(preview_id, catalog, rpv.slots_of(built))
    body = message_payload(chat_id, rpv.summary(built, local), buttons)
    sent = turn.send_now(Out("sendMessage", body, fallback_chat=fallback))
    if sent is None:
        svc.mark(turn.db, preview_id, svc.FAILED, turn.now, reason="error:telegram")
        turn.say(chat_id, texts.FAILED, fallback_chat=fallback)  # never silence
        return False
    n = notify.row(turn.db, member.id)
    for e in rpv.cards_for(built, n.cards if n is not None else "new"):
        turn.outs.append(_card_out(chat_id, rpv.card(catalog, e)))
    svc.mark(turn.db, preview_id, svc.SENT, turn.now, message_ids={"summary": sent, "cards": []})
    return True


# --- after a swap ---------------------------------------------------------------------------


def refresh(turn: Turn, member: Member, note: str) -> None:
    """A swap (or its Undo) just changed the member's program: the summaries of their previews
    for today or later are edited in place to the session as it is now, with ``note`` (escaped
    HTML) under it. A session started since is left as it was sent."""
    if member.tg_user_id is None:
        return
    local = _local(turn, member)
    rows = svc.shown(turn.db, member.id, min(local, turn.today))
    if not rows:
        return
    ctx = _ctx(turn, member, local)
    profile = get_profile(ctx)
    if profile is None:
        return
    for row in rows:
        built = svc.build(ctx, profile, row.for_date)
        if isinstance(built, svc.Skip):
            continue
        summary_id = int((row.message_ids or {})["summary"])
        text = rpv.swapped(built, local, note)
        buttons = rpv.summary_buttons(row.id, turn.bot.runtime.catalog, rpv.slots_of(built))
        turn.edit_at(member.tg_user_id, summary_id, text, buttons)


# --- buttons --------------------------------------------------------------------------------


def _own(turn: Turn, member: Member, arg: str) -> PreviewRow | None:
    """The preview a button names, if it is the presser's own; else the press is answered."""
    preview_id = parse_id(arg)
    row = turn.db.get(PreviewRow, preview_id) if preview_id is not None else None
    if row is None:
        turn.answer(texts.EXPIRED_BUTTON)
        return None
    if row.user_id != member.id:
        turn.answer(texts.NOT_YOURS)
        return None
    return row


def _slots(turn: Turn, member: Member, row: PreviewRow) -> list[tuple[int, str]]:
    return svc.session_slots(_ctx(turn, member, _local(turn, member)), row.for_date)


def button(turn: Turn, cq: CallbackQuery, member: Member, arg: str) -> None:
    """Every ``pv:*`` press, in the private chat only."""
    msg = cq.message
    if msg is None or not msg.chat.private:
        turn.answer(texts.EXPIRED_BUTTON)
        return
    head, _, rest = arg.partition(":")
    if head == "how":
        _how(turn, msg, member, rest)
    elif head in ("swap", "back"):
        _swap_menu(turn, msg, member, rest, back=head == "back")
    elif head == "time":  # under a preview: the picker as a new message
        text, buttons = rpv.time_picker(notify.get(turn.ctx(member)))
        turn.say(msg.chat.id, text, buttons)
    elif head == "off":  # under a preview: one tap stops them here (a mail, if on, still comes)
        left = notify.without_telegram(_current(turn, member))
        said = _put(turn, member, preview=left)
        done = texts.TOMORROW_STOPPED if left == "off" else texts.TOMORROW_STOPPED_TG
        turn.say(msg.chat.id, said or done)
    elif head == "s":
        _settings_press(turn, msg, member, rest)
    elif head == "t" and len(rest) == 4 and rest.isascii() and rest.isdigit():
        at = f"{rest[:2]}:{rest[2:]}"
        _changed(turn, msg, member, preview=_timed(turn, member), preview_time=at)
    elif head == "z":
        n = parse_id(rest)
        if n is None or n >= len(rpv.ZONES):
            turn.answer(texts.EXPIRED_BUTTON)
        else:
            _changed(turn, msg, member, tz=rpv.ZONES[n][1])
    elif head == "c" and rest in rpv.CARD_LABELS:
        _changed(turn, msg, member, cards=rest)
    else:
        turn.answer(texts.EXPIRED_BUTTON)


def _changed(turn: Turn, msg: Message, member: Member, **fields: Any) -> None:
    """A picker's choice: saved, and the picker becomes the settings view again."""
    said = _put(turn, member, **fields)
    if said is not None:
        turn.answer(said)
        return
    text, buttons = _view(turn, member)
    turn.edit(msg, text, buttons)
    turn.answer(texts.SAVED)


def _settings_press(turn: Turn, msg: Message, member: Member, what: str) -> None:
    n = notify.get(turn.ctx(member))
    if what == "on":
        _changed(turn, msg, member, preview=_on(turn, member))
    elif what == "off":
        _changed(turn, msg, member, preview=notify.without_telegram(n["preview"]))
    elif what == "no":  # the setup's question, answered No: nothing is written
        turn.edit(msg, texts.TOMORROW_LATER)
    elif what == "now":
        show_now(turn, member, msg.chat.id)
    elif what == "time":
        turn.edit(msg, *rpv.time_picker(n))
    elif what == "tz":
        turn.edit(msg, *rpv.zone_picker(n))
    elif what == "cards":
        turn.edit(msg, *rpv.cards_picker(n))
    elif what == "back":
        turn.edit(msg, *_view(turn, member))
    else:
        turn.answer(texts.EXPIRED_BUTTON)


def _how(turn: Turn, msg: Message, member: Member, arg: str) -> None:
    """``pv:how:<preview id>``: the card of every exercise of that session, as it is now."""
    row = _own(turn, member, arg)
    if row is None:
        return
    slots = _slots(turn, member, row)
    if not slots:
        turn.answer(texts.SWAP_GONE)
        return
    _send_cards(turn, member, msg.chat.id, slots)


def _send_cards(turn: Turn, member: Member, chat_id: int, slots: list[tuple[int, str]]) -> None:
    """The cards of ``slots`` (slot id, exercise id), as [How to do them] under a preview and
    under a ``/program`` day send them. Every card is a message, and the sender keeps 1.1 s
    between two to one chat: repeated presses would hold up the
    whole bot. So once in 5 minutes a member, whichever message the button is under."""
    if not turn.bot.limits.hint_due(("pv_how", member.id), HOW_EVERY):
        turn.answer(texts.SENT_A_MOMENT_AGO)
        return
    catalog = turn.bot.runtime.catalog
    dead = media_status.dead_ids(turn.db, catalog)
    for slot_id, exercise_id in slots:
        card = rpv.slot_card(catalog, slot_id, exercise_id, video_dead=exercise_id in dead)
        turn.outs.append(_card_out(chat_id, card))


def program_how_button(turn: Turn, cq: CallbackQuery, member: Member, arg: str) -> None:
    """``phow:<program day id>``, under a ``/program`` day: that day's cards as the day is now
    (a swap shows), private chat only. The day must be of the presser's own active program."""
    msg = cq.message
    if msg is None or not msg.chat.private:
        turn.answer(texts.EXPIRED_BUTTON)
        return
    day_id = parse_id(arg)
    day = turn.db.get(ProgramDay, day_id) if day_id is not None else None
    program = turn.db.get(Program, day.program_id) if day is not None else None
    if day is None or program is None:
        turn.answer(texts.EXPIRED_BUTTON)
        return
    if program.user_id != member.id:
        turn.answer(texts.NOT_YOURS)
        return
    ctx = turn.ctx(member)
    current = workouts.active_program(ctx)
    if current is None or current.id != program.id:
        turn.answer(texts.PROGRAM_GONE)
        return
    c = turn.bot.runtime.catalog
    slots = [
        (s.id, s.exercise_id) for s in workouts.day_slots(ctx, day) if s.exercise_id in c.exercises
    ]
    if not slots:
        turn.answer(texts.PROGRAM_GONE)
        return
    _send_cards(turn, member, msg.chat.id, slots)


def _swap_menu(turn: Turn, msg: Message, member: Member, arg: str, *, back: bool) -> None:
    """``pv:swap:<preview id>``: the summary's buttons become the session's exercises (one tap
    shows an exercise's options, ``sw``); ``pv:back:<preview id>``: the four again."""
    row = _own(turn, member, arg)
    if row is None:
        return
    slots = _slots(turn, member, row)
    if back:
        turn.edit_buttons(msg, rpv.summary_buttons(row.id, turn.bot.runtime.catalog, slots))
        return
    if not slots:
        turn.answer(texts.SWAP_GONE)
        return
    exercises = turn.bot.runtime.catalog.exercises
    named = [(slot_id, exercises[exercise_id].name_en) for slot_id, exercise_id in slots]
    turn.edit_buttons(msg, rpv.swap_menu(row.id, named))
