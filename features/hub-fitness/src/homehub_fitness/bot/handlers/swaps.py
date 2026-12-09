"""Swaps the program remembers, and the level, in the private chat.

Everything goes through the Hub's own services (``workouts.slot_alternatives``, ``swap_slot``,
``undo_swap``, ``swaps_out``, ``forget_swap``, ``profile.update``), so the bot and the Hub offer
the same options and write the same rows.

- ``/swap``: the program's days as buttons (``swd:<day id>``), then that day's exercises
  (``sw:<slot id>``), then the options, then the swap: three taps.
- ``sw:<slot id>`` (also the button under a preview card, and ``/start sw_<slot id>`` from a
  mail): the options go out as **a new message**, and their action row (kind ``swap_ask``,
  payload ``{slot_id, options: [ids]}``) is keyed on that message's own id. The table is unique
  on (``chat_id``, ``message_id``), so two swaps started from one message never share a row.
  The row is written first under a placeholder id (minus the update id, which no real message
  has) because the buttons carry its id; a replayed update finds that row again.
- ``swp:<action id>:<n>``: option n of that row. The row becomes kind ``swap`` and keeps the
  snapshot ``workouts.undo_swap`` needs; the message is edited in place and gets [Undo].
- ``swu:<action id>``: Undo, for 24 hours after the swap.
- ``/swaps``: the remembered swaps, each with [Forget] (``swf:<exercise id>``).
- ``/level``: three buttons (``lvl:<level>``) through ``profile.update``; it says what a new
  program gets and offers ``/program new``. The current program stays.

After a swap or its Undo, the member's preview summaries for today or later are edited in place
to the session as it is now (``preview.refresh``).

**Who may press.** The router lets ``sw``, ``swp`` and ``swu`` through for 72 hours (a preview
sent the evening before is that old by the session) and each checks state instead: the slot is
in the presser's own active program (``own_slot``: 404 for anyone else's), the action row is
the presser's own. A button forwarded to someone else does nothing for them.
"""

from datetime import datetime, timedelta
from typing import Any

from homehub_fitness.bot import render_preview, texts
from homehub_fitness.bot.context import Out, Turn, parse_id
from homehub_fitness.bot.handlers import logs, preview
from homehub_fitness.bot.telegram import CallbackQuery, Message, message_payload
from homehub_fitness.models import BotAction, Member, Profile
from homehub_fitness.schemas import ProfileIn
from homehub_fitness.services import profile as profile_svc
from homehub_fitness.services import workouts
from homehub_fitness.services.common import (
    LEVEL_HELP,
    LEVEL_WORDS,
    WEEKDAY_SHORT,
    Ctx,
    FitnessError,
    get_profile,
    level_word,
)

SWAP_ASK, SWAP = "swap_ask", "swap"  # action kinds: the options offered, the swap made
BUTTON_AGE = timedelta(hours=72)  # how long sw, swp and swu stay pressable (the router's age)
UNDO_WINDOW = timedelta(hours=24)  # Undo, counted from the swap
# The Undo button sits on the options message, which may be 72 h old when the swap is made:
# it stays pressable 24 h past that, and the swap's own 24 h decide.
UNDO_BUTTON_AGE = BUTTON_AGE + UNDO_WINDOW


def _profile(turn: Turn, member: Member) -> tuple[Ctx, Profile | None]:
    ctx = turn.ctx(member)
    return ctx, get_profile(ctx)


def _private(turn: Turn, cq: CallbackQuery) -> Message | None:
    if cq.message is None or not cq.message.chat.private:
        turn.answer(texts.EXPIRED_BUTTON)
        return None
    return cq.message


def _names(turn: Turn) -> dict[str, str]:
    return {xid: x.name_en for xid, x in turn.bot.runtime.catalog.exercises.items()}


# --- /swap: day, exercise --------------------------------------------------------------------


def _day_buttons(p: dict[str, Any]) -> dict[str, Any]:
    rows = []
    for d in p["days"]:
        weekday = WEEKDAY_SHORT[d["weekday"] - 1] if 1 <= int(d["weekday"]) <= 7 else "?"
        rows.append([(f"{weekday} · {d['name']}"[:60], f"swd:{d['id']}")])
    return texts.keyboard(*rows)


def _slot_buttons(day: dict[str, Any]) -> dict[str, Any]:
    rows = [[(str(s["name_en"])[:60], f"sw:{s['id']}")] for s in day["slots"]]
    return texts.keyboard(*rows, [(texts.SWAP_ALL_DAYS, "swd:all")])


def _program(turn: Turn, member: Member) -> tuple[dict[str, Any] | None, str]:
    """The member's program, or None and the sentence that says why not."""
    ctx, profile = _profile(turn, member)
    if profile is None:
        return None, texts.NEED_SETUP
    p = workouts.get_program(ctx)["program"]
    return (p, "") if p is not None else (None, texts.NO_PROGRAM)


def swap_cmd(turn: Turn, msg: Message, member: Member | None, args: str) -> None:
    """``/swap``: which day, which exercise, what instead."""
    if member is None:
        return
    p, why = _program(turn, member)
    if p is None:
        turn.reply(msg, why)
        return
    turn.reply(msg, texts.SWAP_WHICH_DAY, _day_buttons(p))


def day_button(turn: Turn, cq: CallbackQuery, member: Member, arg: str) -> None:
    """``swd:<day id>``: that day's exercises as buttons; ``swd:all``: the days again."""
    msg = _private(turn, cq)
    if msg is None:
        return
    p, why = _program(turn, member)
    if p is None:
        turn.answer(why)
        return
    if arg == "all":
        turn.edit(msg, texts.SWAP_WHICH_DAY, _day_buttons(p))
        return
    day_id = parse_id(arg)
    day = next((d for d in p["days"] if d["id"] == day_id), None)
    if day is None:  # a day of an earlier program, or of someone else's
        turn.answer(texts.SWAP_GONE)
        return
    turn.edit(msg, texts.swap_which_exercise(day["name"]), _slot_buttons(day))


# --- the options of one slot -----------------------------------------------------------------


def _offer(turn: Turn, member: Member, chat_id: int, slot_id: int | None) -> str | None:
    """Send the options of ``slot_id`` as a new message with its own action row. Returns the
    sentence to say instead when there is nothing to offer."""
    ctx, profile = _profile(turn, member)
    if profile is None:
        return texts.NEED_SETUP
    if slot_id is None:
        return texts.SWAP_GONE
    try:  # 404: not a slot of this member's active program (another member's, an old program)
        _, slot, day = workouts.own_slot(ctx, slot_id)
        out = workouts.slot_alternatives(ctx, slot_id)
    except FitnessError:
        return texts.SWAP_GONE
    items = out["items"]
    if not items:
        return texts.SWAP_NONE
    names = _names(turn)
    text = texts.swap_ask(
        names.get(slot.exercise_id, slot.exercise_id),
        day.name,
        [i["name_en"] for i in items if i["tier"] == "same"],
        [i["name_en"] for i in items if i["tier"] == "muscle"],
        [h["name_en"] for h in out["swapped_away"]],
    )
    payload = {"slot_id": slot_id, "options": [i["exercise_id"] for i in items]}
    placeholder = -turn.update.update_id  # no real message has a negative id
    row = logs.action_of(turn, chat_id, placeholder)  # a replayed update: the same row
    if row is None:
        row = BotAction(
            user_id=member.id,
            kind=SWAP_ASK,
            chat_id=chat_id,
            message_id=placeholder,
            payload=payload,
            created_at=turn.now,
        )
        turn.db.add(row)
    row.kind, row.payload, row.undone_at = SWAP_ASK, payload, None
    turn.db.flush()
    buttons = texts.swap_buttons(row.id, [i["name_en"] for i in items])
    body = message_payload(chat_id, text, buttons, None, turn.quiet, False)
    sent = turn.send_now(Out("sendMessage", body))
    if sent is None:  # Telegram did not take it: no message, so no row
        turn.db.delete(row)
        turn.db.flush()
        return texts.FAILED
    row.message_id = sent
    turn.db.flush()
    return None


def open_button(turn: Turn, cq: CallbackQuery, member: Member, arg: str) -> None:
    """``sw:<slot id>``: the options for that exercise, as a new message."""
    msg = _private(turn, cq)
    if msg is None:
        return
    said = _offer(turn, member, msg.chat.id, parse_id(arg))
    if said is not None:
        turn.answer(said)


def open(turn: Turn, msg: Message, member: Member, args: str) -> None:
    """``/start sw_<slot id>`` in the private chat (the [Swap] link of a mail): the same
    options. It acts for the account that tapped, whoever the mail was sent to."""
    said = _offer(turn, member, msg.chat.id, parse_id(args.removeprefix("sw_")))
    if said is not None:
        turn.reply(msg, said)


def _own(
    turn: Turn,
    cq: CallbackQuery,
    member: Member,
    arg: str,
    kind: str,
    window: timedelta = BUTTON_AGE,
) -> BotAction | None:
    """The presser's own action of ``kind``, not taken back; else the press is answered."""
    row = logs.own_action(turn, cq, member, arg, window=window)
    if row is None:
        return None
    if row.kind != kind or row.undone_at is not None or cq.message is None:
        turn.answer(texts.EXPIRED_BUTTON)
        return None
    return row


def pick_button(turn: Turn, cq: CallbackQuery, member: Member, arg: str) -> None:
    """``swp:<action>:<n>``: take option n, from now on; ``swp:<action>:x``: keep it."""
    action_arg, _, choice = arg.partition(":")
    row = _own(turn, cq, member, action_arg, SWAP_ASK)
    if row is None:
        return
    if choice == "x":
        row.undone_at = turn.now
        turn.db.flush()
        turn.edit(cq.message, texts.SWAP_KEPT)
        return
    options = list(row.payload.get("options") or [])
    n = parse_id(choice)
    slot_id = parse_id(str(row.payload.get("slot_id", "")))
    ctx, profile = _profile(turn, member)
    if n is None or n >= len(options) or slot_id is None or profile is None:
        turn.answer(texts.EXPIRED_BUTTON)
        return
    try:
        out = workouts.swap_slot(ctx, profile, slot_id, str(options[n]))
    except FitnessError:  # the program or the slot changed since the options were sent
        turn.answer(texts.SWAP_GONE)
        return
    row.kind = SWAP
    row.payload = {"snapshot": out["snapshot"], "at": turn.now.isoformat()}
    turn.db.flush()
    names = _names(turn)
    kept = set(out["slots_kept"])
    kept_days = [
        d["name"] for d in out["program"]["days"] if any(s["id"] in kept for s in d["slots"])
    ]
    text = texts.swapped(
        names.get(out["from"], out["from"]), names.get(out["to"], out["to"]), kept_days
    )
    turn.edit(cq.message, text, texts.swap_undo_buttons(row.id))
    old, new = names.get(out["from"], out["from"]), names.get(out["to"], out["to"])
    preview.refresh(turn, member, render_preview.swap_note(old, new))  # a preview shows it too
    turn.answer(texts.DONE)


def undo_button(turn: Turn, cq: CallbackQuery, member: Member, arg: str) -> None:
    """``swu:<action>``: the slots, their ranges and the swap rows as they were (24 h)."""
    row = _own(turn, cq, member, arg, SWAP, UNDO_BUTTON_AGE)
    if row is None:
        return
    snapshot = dict(row.payload.get("snapshot") or {})
    try:
        made = datetime.fromisoformat(str(row.payload.get("at")))
    except ValueError:
        made = row.created_at
    if turn.now - made > UNDO_WINDOW:
        turn.answer(texts.SWAP_UNDO_LATE)
        return
    try:
        workouts.undo_swap(turn.ctx(member), snapshot)
    except FitnessError:
        turn.answer(texts.CHANGED_SINCE)
        return
    row.undone_at = turn.now
    turn.db.flush()
    old = _names(turn).get(str(snapshot.get("from", "")), str(snapshot.get("from", "")))
    turn.edit(cq.message, texts.swap_undone(old))
    preview.refresh(turn, member, render_preview.undo_note(old))
    turn.answer(texts.DONE)


# --- /swaps ----------------------------------------------------------------------------------


def _swaps_view(turn: Turn, member: Member) -> tuple[str, dict[str, Any] | None]:
    items = workouts.swaps_out(turn.ctx(member))["items"]
    if not items:
        return texts.NO_SWAPS, None
    rows = [
        [(f"Forget {i['name_en'].lower()}"[:60], f"swf:{i['exercise_id']}")]
        for i in items
        if len(f"swf:{i['exercise_id']}".encode()) <= 64
    ]
    text = texts.swaps_list([(i["name_en"], i["replacement_name"]) for i in items])
    return text, texts.keyboard(*rows) if rows else None


def swaps_cmd(turn: Turn, msg: Message, member: Member | None, args: str) -> None:
    """``/swaps``: what a new program will keep, each with [Forget]."""
    if member is None:
        return
    text, buttons = _swaps_view(turn, member)
    turn.reply(msg, text, buttons)


def forget_button(turn: Turn, cq: CallbackQuery, member: Member, arg: str) -> None:
    """``swf:<exercise id>``: forget that swap; the exercise is offered again."""
    msg = _private(turn, cq)
    if msg is None:
        return
    try:
        workouts.forget_swap(turn.ctx(member), arg[:60])
    except FitnessError:  # forgotten already (a second press, or the Hub did it)
        turn.answer(texts.EXPIRED_BUTTON)
        return
    text, buttons = _swaps_view(turn, member)
    turn.edit(msg, text, buttons)
    names = _names(turn)
    turn.answer(texts.swap_forgotten(names.get(arg, arg)))


# --- /level ----------------------------------------------------------------------------------


def _level_view(profile: Profile) -> tuple[str, dict[str, Any]]:
    help_lines = [(LEVEL_WORDS[level], LEVEL_HELP[level]) for level in LEVEL_WORDS]
    text = texts.level_text(level_word(profile.experience), help_lines)
    return text, texts.level_buttons(list(LEVEL_WORDS.items()), profile.experience)


def level_cmd(turn: Turn, msg: Message, member: Member | None, args: str) -> None:
    """``/level``: Beginner, Intermediate or Advanced. The member's own statement."""
    if member is None:
        return
    _, profile = _profile(turn, member)
    if profile is None:
        turn.reply(msg, texts.NEED_SETUP)
        return
    text, buttons = _level_view(profile)
    turn.reply(msg, text, buttons)


def level_button(turn: Turn, cq: CallbackQuery, member: Member, arg: str) -> None:
    """``lvl:<level>``: saved through ``profile.update``; the program changes only when the
    member asks for a new one. ``lvl:yes`` and ``lvl:later`` answer the recap's level question
    (``handlers/insights.level_answer``)."""
    msg = _private(turn, cq)
    if msg is None:
        return
    if arg in ("yes", "later"):
        from homehub_fitness.bot.handlers import insights  # it reads the preview handlers

        insights.level_answer(turn, cq, member, arg)
        return
    ctx, profile = _profile(turn, member)
    if profile is None or arg not in LEVEL_WORDS:
        turn.answer(texts.EXPIRED_BUTTON if profile is not None else texts.NEED_SETUP)
        return
    if arg == profile.experience:
        turn.answer(texts.LEVEL_SAME)
        return
    current = profile_svc.profile_out(ctx, profile)
    fields = {name: current[name] for name in ProfileIn.model_fields} | {"experience": arg}
    try:
        profile_svc.update(ctx, ProfileIn(**fields))
    except (FitnessError, ValueError):  # a stored answer the rules no longer take: /setup fixes it
        turn.answer(texts.FAILED)
        return
    catalog = turn.bot.runtime.catalog
    sets = [catalog.programs.sets[arg][priority] for priority in (1, 2, 3)]
    max_days = catalog.programs.max_lifting_days_new if arg == "new" else None
    text = texts.level_changed(LEVEL_WORDS[arg], arg, sets, catalog.muscles.bands[arg], max_days)
    turn.edit(msg, text)
    turn.answer(texts.DONE)
