"""Lifts, body weight and journal notes from plain text.

A message the grammar reads becomes one action (``fitness_bot_actions``, natural key
``chat_id, message_id``) that records what it wrote, so Undo, ``/undo`` and an edit of the
message take back exactly that. Everything goes through the same services as the Hub:

- **Lift**: the day's session (``create_workout`` with client id ``tg:w:<member>:<date>``, the
  date of the message in the module time zone), the session's row of that exercise or a new one,
  then ``put_set(edit=True)`` per set (client id ``tg:<chat>:<message>:<n>``, the next free
  ``set_index``, ``done``, ``client_ts`` = the message's date, or the edit's, in ms).
- **Weight**: ``progress.put_weight``; the action keeps the earlier value of that day for Undo.
- **Journal**: ``journal.add``, sealed; never repeated anywhere.

Lifts and weight need a profile (``/setup``); journal notes do not. Replies: in a group a lift
gets a reply with Undo; weight and journal only a 👍 (the weight's details and Undo go to the
private chat). In private every log is confirmed with Undo, the journal without its text.

**Records.** ``put_set`` gives the PR kinds by the app's own rules (``set_prs``: finished earlier
sessions only; the first session is a baseline). A kind is kept only if the set also beats every
other done set of that exercise in the session, and announced once per
``pr:<member>:<exercise>:<kind>:<date>`` (``fitness_bot_posts``). In a group the "PR!" shows only
when the member and the chat both say yes; in private it always shows.

**Unclear text** (``grammar.Ask``): the question with one button per reading; the readings wait in
the action (a journal line of that message is saved at once, it is never unclear). A chosen
exercise word is remembered (``fitness_member_aliases``).
"""

import uuid
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select

from homehub_fitness.bot import render, texts
from homehub_fitness.bot.aliases import AliasTable, default_aliases, load_aliases
from homehub_fitness.bot.context import TOO_OLD, Turn, parse_id, utc_of
from homehub_fitness.bot.grammar import (
    Ask,
    Item,
    Journal,
    Lift,
    NoMatch,
    Parsed,
    SetSpec,
    Weight,
    parse,
)
from homehub_fitness.bot.telegram import CallbackQuery, Message
from homehub_fitness.catalog.loader import default_catalog
from homehub_fitness.catalog.model import Catalog
from homehub_fitness.engine.progression import e1rm, fmt_kg
from homehub_fitness.models import (
    BotAction,
    BotChat,
    BotPost,
    Member,
    MemberAlias,
    Workout,
    WorkoutSet,
)
from homehub_fitness.schemas import SetIn, WorkoutIn
from homehub_fitness.services import journal, photos, progress, workouts
from homehub_fitness.services.common import Ctx, FitnessError, get_profile

NS = workouts.BOT_NS  # client ids of the bot's sets and sessions
UNDO_WINDOW = timedelta(hours=24)
MAX_SET_INDEX = 50  # SetIn's bound
LOG, ASK = "log", "ask"
_TABLES: dict[int, AliasTable] = {}


@dataclass(frozen=True)
class Source:
    """The member's message a log comes from."""

    chat_id: int
    message_id: int
    private: bool
    date: int  # unix seconds of the message (an edit keeps the original date)
    client_ts: int  # ms: the message's date, or the edit's


@dataclass
class Applied:
    """What one log wrote (``payload``, kept in the action) and what its reply shows."""

    payload: dict[str, Any]
    lifts: list[Lift] = field(default_factory=list)
    prs: dict[str, list[str]] = field(default_factory=dict)
    weight: tuple[Decimal, float | None] | None = None  # the last weigh-in and its trend
    journal: bool = False


class SetupFirst(Exception):
    """Lifts and weight need a profile."""


# --- lookups ---------------------------------------------------------------------------------


def alias_table(catalog: Catalog) -> AliasTable:
    if catalog is default_catalog():
        return default_aliases()
    if id(catalog) not in _TABLES:
        _TABLES[id(catalog)] = load_aliases(catalog)
    return _TABLES[id(catalog)]


def member_aliases(turn: Turn, member: Member) -> dict[str, str]:
    rows = turn.db.execute(
        select(MemberAlias.alias, MemberAlias.exercise_id).where(MemberAlias.user_id == member.id)
    )
    return {alias: xid for alias, xid in rows}


def action_of(turn: Turn, chat_id: int, message_id: int) -> BotAction | None:
    return turn.db.scalar(
        select(BotAction).where(BotAction.chat_id == chat_id, BotAction.message_id == message_id)
    )


def day_of(turn: Turn, ts: int) -> date:
    return turn.bot.today(utc_of(ts))


def source_of(msg: Message, edited: bool = False) -> Source:
    at = msg.edit_date if edited and msg.edit_date else msg.date
    return Source(msg.chat.id, msg.message_id, msg.chat.private, msg.date, at * 1000)


def _names(turn: Turn) -> dict[str, str]:
    return {xid: x.name_en for xid, x in turn.bot.runtime.catalog.exercises.items()}


# --- writing ---------------------------------------------------------------------------------


def _beats(sets: list[WorkoutSet], mine: WorkoutSet, kind: str) -> bool:
    """Does this set also beat every other done set of the exercise in the session?"""
    others = [s for s in sets if s.id != mine.id and s.done and not s.is_warmup]
    w = float(mine.weight_kg) if mine.weight_kg is not None else None
    if kind == "e1rm":
        v = e1rm(w, mine.reps)
        rest = [e for s in others if (e := e1rm(_f(s.weight_kg), s.reps)) is not None]
        return v is not None and all(v > e + 1e-9 for e in rest)
    if kind == "weight":
        rest_w = [float(s.weight_kg) for s in others if s.weight_kg is not None]
        return w is not None and all(w > x + 1e-9 for x in rest_w)
    same = [s.reps or 0 for s in others if s.weight_kg == mine.weight_kg]
    return all((mine.reps or 0) > r for r in same)


def _f(x: Decimal | None) -> float | None:
    return None if x is None else float(x)


def _set_in(we_id: int, index: int, spec: SetSpec, ts: int) -> SetIn:
    return SetIn(
        workout_exercise_id=we_id,
        set_index=index,
        weight_kg=float(spec.weight_kg) if spec.weight_kg is not None else None,
        reps=spec.reps,
        seconds=spec.seconds,
        done=True,
        client_ts=ts,
    )


def _write_lifts(
    ctx: Ctx, member: Member, src: Source, lifts: list[Lift], day: date
) -> tuple[dict[str, Any], dict[str, set[str]]]:
    profile = get_profile(ctx)
    if profile is None:
        raise SetupFirst
    client_id = workouts.bot_session_id(member.id, day)
    w, created = workouts.create_workout(ctx, profile, WorkoutIn(date=day, client_id=client_id))
    rows = workouts.workout_exercises(ctx, w)
    entries: list[dict[str, Any]] = []
    kinds: dict[str, set[str]] = {}
    n = 0
    for lift in lifts:
        we = next((r for r in rows if r.exercise_id == lift.exercise_id), None)
        added = we is None
        if we is None:  # a program day pre-fills its exercises: those rows take the sets
            we = workouts.add_exercise_row(ctx, w, lift.exercise_id, edit=True)
            rows.append(we)
        free = max((s.set_index for s in workouts.exercise_sets(ctx, we.id)), default=-1) + 1
        ids: list[str] = []
        for spec in lift.sets:
            n += 1
            set_id = str(uuid.uuid5(NS, f"tg:{src.chat_id}:{src.message_id}:{n}"))
            found = workouts.set_by_client(ctx, w, set_id)
            index = found.set_index if found is not None else free
            if found is None:
                free += 1
            if index > MAX_SET_INDEX:
                raise FitnessError(409, "full", texts.SET_LIMIT)
            out = workouts.put_set(
                ctx, w.id, set_id, _set_in(we.id, index, spec, src.client_ts), True
            )
            stored = workouts.exercise_sets(ctx, we.id)
            mine = next(s for s in stored if s.client_id == set_id)
            got = {k for k in out["prs"] if _beats(stored, mine, k)}
            kinds.setdefault(lift.exercise_id, set()).update(got)
            ids.append(set_id)
        entries.append({"x": lift.exercise_id, "we": we.id, "sets": ids, "added": added})
    return {"workout": w.id, "new_workout": created, "lifts": entries}, kinds


def _announce(
    turn: Turn,
    member: Member,
    src: Source,
    day: date,
    kinds: dict[str, set[str]],
    before: dict[str, list[str]],
) -> dict[str, list[str]]:
    """The PR kinds to show: once per post key (a kind this action showed already stays)."""
    if not src.private:
        chat = turn.db.get(BotChat, src.chat_id)
        if not (member.settings or {}).get("announce_prs") or chat is None or not chat.announce_prs:
            return {}
    out: dict[str, list[str]] = {}
    for xid, found in kinds.items():
        shown = []
        for kind in sorted(found):
            key = f"pr:{member.id}:{xid}:{kind}:{day.isoformat()}"
            if kind in before.get(xid, []):
                shown.append(kind)
            elif turn.db.get(BotPost, key) is None:
                turn.db.add(BotPost(key=key, at=turn.now))
                shown.append(kind)
        if shown:
            out[xid] = shown
    turn.db.flush()
    return out


def apply(
    turn: Turn,
    member: Member,
    src: Source,
    items: list[Item],
    before: dict[str, list[str]] | None = None,
    day: date | None = None,
) -> Applied:
    """Write a message's items (on the message's local date, or ``day``). Raises
    :class:`SetupFirst` before writing when lifts or weight come without a profile."""
    ctx = turn.ctx(member)
    day = day or day_of(turn, src.date)
    lifts = [i for i in items if isinstance(i, Lift)]
    weights = [i for i in items if isinstance(i, Weight)]
    notes = [i.text for i in items if isinstance(i, Journal)]
    if (lifts or weights) and get_profile(ctx) is None:
        raise SetupFirst
    payload: dict[str, Any] = {"date": day.isoformat()}
    done = Applied(payload, lifts=lifts)
    if lifts:
        written, kinds = _write_lifts(ctx, member, src, lifts, day)
        payload |= written
        done.prs = _announce(turn, member, src, day, kinds, before or {})
        payload["prs"] = done.prs
    entries = []
    for item in weights:
        row = progress.weight_on(ctx, day)
        prev = Decimal(row.kg) if row is not None else None
        out = progress.put_weight(ctx, day, float(item.kg))
        entries.append({"kg": str(item.kg), "prev": None if prev is None else str(prev)})
        done.weight = (item.kg, out["trend_kg"])
    if entries:
        payload["weights"] = entries
    if notes:
        note = journal.add(ctx, day, "\n".join(notes), source=(src.chat_id, src.message_id))
        payload["journal"] = note.id
        done.journal = True
    payload["react"] = not src.private and not lifts
    return done


def revert(turn: Turn, member: Member, payload: dict[str, Any]) -> None:
    """Take back what one log wrote (its own rows only)."""
    ctx = turn.ctx(member)
    wid = payload.get("workout")
    if isinstance(wid, int):
        w = turn.db.get(Workout, wid)
        added: list[int] = []
        for entry in reversed(payload.get("lifts", [])):
            for set_id in entry.get("sets", []):
                if w is not None and (row := workouts.set_by_client(ctx, w, set_id)) is not None:
                    turn.db.delete(row)
            if entry.get("added"):
                added.append(int(entry["we"]))
        turn.db.flush()
        workouts.drop_if_empty(ctx, wid, added, bool(payload.get("new_workout")))
    day = date.fromisoformat(payload["date"]) if payload.get("date") else None
    for entry in reversed(payload.get("weights", [])):
        if day is not None:
            prev = entry.get("prev")
            before = Decimal(prev) if prev is not None else None
            progress.restore_weight(ctx, day, Decimal(entry["kg"]), before)
    if isinstance(payload.get("journal"), int):
        journal.delete(ctx, payload["journal"])
    if isinstance(payload.get("photo"), int):
        photos.delete(ctx, payload["photo"])
    turn.db.flush()


# --- replies ---------------------------------------------------------------------------------


def reply_text(turn: Turn, src: Source, done: Applied) -> str | None:
    """The confirmation; None in a group when only a 👍 is due (weight, journal)."""
    lines = []
    if done.lifts:
        lines.append(render.logged(done.lifts, _names(turn), done.prs))
    if not src.private:
        return lines[0] if lines else None
    if done.weight is not None:
        lines.append(render.weight_private(*done.weight))
    if done.journal:
        lines.append(texts.JOURNAL_SAVED)
    return "\n".join(lines) or "Logged."


def answer(
    turn: Turn, member: Member, src: Source, row: BotAction, done: Applied, new: bool
) -> None:
    """Reply to a log, or edit the earlier reply (an edited message, a picked reading)."""
    text = reply_text(turn, src, done)
    buttons = texts.undo_buttons(row.id)
    if text is None:  # a group weigh-in or note: 👍, never the value
        turn.react(src.chat_id, src.message_id)
        if row.reply_message_id is not None:
            turn.edit_at(src.chat_id, row.reply_message_id, "Logged.", buttons)
        if new and done.weight is not None and member.can_dm and member.tg_user_id is not None:
            turn.say(member.tg_user_id, render.weight_private(*done.weight), buttons)
        return
    if row.reply_message_id is not None:
        turn.edit_at(src.chat_id, row.reply_message_id, text, buttons)
        return
    reply_to = None if src.private else src.message_id
    turn.say(src.chat_id, text, buttons, reply_to=reply_to)
    turn.outs[-1].action_id = row.id


def _new_action(turn: Turn, member: Member, src: Source, kind: str) -> BotAction:
    row = BotAction(
        user_id=member.id,
        kind=kind,
        chat_id=src.chat_id,
        message_id=src.message_id,
        payload={},
        created_at=turn.now,
    )
    turn.db.add(row)
    turn.db.flush()
    return row


def _setup_first(turn: Turn, member: Member, src: Source) -> None:
    if src.private or turn.bot.limits.hint_due(("setup", member.id)):
        reply_to = None if src.private else src.message_id
        turn.say(src.chat_id, texts.NEED_SETUP, reply_to=reply_to)


# --- unclear text ----------------------------------------------------------------------------


def _items_out(items: list[Item]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for item in items:
        if isinstance(item, Lift):
            sets = [
                [None if s.weight_kg is None else str(s.weight_kg), s.reps, s.seconds]
                for s in item.sets
            ]
            out.append({"x": item.exercise_id, "s": sets})
        elif isinstance(item, Weight):
            out.append({"kg": str(item.kg)})
    return out


def _items_in(raw: list[dict[str, Any]]) -> list[Item]:
    out: list[Item] = []
    for r in raw:
        if "x" in r:
            sets = tuple(
                SetSpec(None if w is None else Decimal(w), reps, secs) for w, reps, secs in r["s"]
            )
            out.append(Lift(r["x"], sets))
        elif "kg" in r:
            out.append(Weight(Decimal(r["kg"])))
    return out


def _ask(turn: Turn, member: Member, src: Source, ask: Ask, row: BotAction | None) -> None:
    """Save the message's journal line now; the readings wait for a press."""
    notes = [i.text for i in ask.options[0].parsed.items if isinstance(i, Journal)]
    payload: dict[str, Any] = {"date": day_of(turn, src.date).isoformat(), "ts": src.client_ts}
    if notes:
        if row is None and not turn.bot.limits.take(member.id, "journal"):
            turn.say(
                src.chat_id, texts.JOURNAL_LIMIT, reply_to=None if src.private else src.message_id
            )
            return
        ctx = turn.ctx(member)
        note = journal.add(
            ctx, day_of(turn, src.date), "\n".join(notes), (src.chat_id, src.message_id)
        )
        payload["journal"] = note.id
    payload["options"] = [
        {
            "label": o.label,
            "items": _items_out([i for i in o.parsed.items if not isinstance(i, Journal)]),
            "remember": list(o.remember) if o.remember else None,
        }
        for o in ask.options
    ]
    row = row or _new_action(turn, member, src, ASK)
    row.kind, row.payload, row.undone_at = ASK, payload, None
    turn.db.flush()
    text = render.ask(ask.question, ask.options)
    buttons = texts.pick_buttons(row.id, [o.label for o in ask.options])
    if row.reply_message_id is not None:
        turn.edit_at(src.chat_id, row.reply_message_id, text, buttons)
        return
    turn.say(src.chat_id, text, buttons, reply_to=None if src.private else src.message_id)
    turn.outs[-1].action_id = row.id


def pick_button(turn: Turn, cq: CallbackQuery, member: Member, arg: str) -> None:
    """``pick:<action>:<n>`` (a reading) or ``pick:<action>:x`` (none of them)."""
    action_arg, _, choice = arg.partition(":")
    row = own_action(turn, cq, member, action_arg)
    if row is None:
        return
    if row.kind != ASK or row.undone_at is not None or cq.message is None:
        turn.answer(texts.EXPIRED_BUTTON)
        return
    if row.reply_message_id is None:
        row.reply_message_id = cq.message.message_id
    payload = dict(row.payload)
    options = payload.get("options") or []
    src = Source(row.chat_id, row.message_id, row.chat_id > 0, 0, int(payload.get("ts", 0)))
    if choice == "x":
        kept = payload.get("journal")
        row.kind, row.payload = LOG, {"date": payload.get("date"), "journal": kept}
        if kept is None:
            row.undone_at = turn.now
        turn.edit(cq.message, texts.ASK_CANCELLED_JOURNAL if kept else texts.ASK_CANCELLED)
        turn.answer()
        return
    n = parse_id(choice)
    if n is None or n >= len(options):
        turn.answer(texts.EXPIRED_BUTTON)
        return
    option = options[n]
    day = date.fromisoformat(payload["date"])
    try:
        done = apply(turn, member, src, _items_in(option["items"]), day=day)
    except SetupFirst:
        turn.answer(texts.NEED_SETUP)
        return
    if option.get("remember"):
        alias, xid = option["remember"]
        _remember(turn, member, str(alias), str(xid))
    if payload.get("journal") is not None:
        done.payload["journal"] = payload["journal"]
        done.journal = True
    row.kind, row.payload = LOG, done.payload
    turn.db.flush()
    turn.answer(texts.DONE)
    answer(turn, member, src, row, done, new=True)


def _remember(turn: Turn, member: Member, alias: str, exercise_id: str) -> None:
    row = turn.db.get(MemberAlias, (member.id, alias))
    if row is None:
        turn.db.add(MemberAlias(user_id=member.id, alias=alias[:80], exercise_id=exercise_id))
    else:
        row.exercise_id = exercise_id
    turn.db.flush()


# --- the entry points ------------------------------------------------------------------------


def read(turn: Turn, member: Member, text: str) -> Parsed | Ask | NoMatch:
    table = alias_table(turn.bot.runtime.catalog)
    return parse(text, table, member_aliases(turn, member))


def on_text(turn: Turn, msg: Message, member: Member) -> bool:
    """Step 11 of the gate: a log, a question, or not ours (False)."""
    if msg.text is None:
        return False
    return log_text(turn, msg, member, msg.text)


def log_text(turn: Turn, msg: Message, member: Member, text: str) -> bool:
    result = read(turn, member, text)
    if isinstance(result, NoMatch):
        return False
    src = source_of(msg)
    if action_of(turn, src.chat_id, src.message_id) is not None:
        return True  # this message was handled already
    if isinstance(result, Ask):
        _ask(turn, member, src, result, None)
        return True
    _log(turn, member, src, list(result.items), None, new=True)
    return True


def _log(
    turn: Turn,
    member: Member,
    src: Source,
    items: list[Item],
    row: BotAction | None,
    *,
    new: bool,
    before: dict[str, list[str]] | None = None,
) -> None:
    journal_line = any(isinstance(i, Journal) for i in items)
    if row is None and journal_line and not turn.bot.limits.take(member.id, "journal"):
        turn.say(src.chat_id, texts.JOURNAL_LIMIT, reply_to=None if src.private else src.message_id)
        return
    try:
        done = apply(turn, member, src, items, before)
    except SetupFirst:
        _setup_first(turn, member, src)
        return
    except FitnessError as exc:
        if exc.code != "full":
            raise
        turn.say(src.chat_id, texts.SET_LIMIT, reply_to=None if src.private else src.message_id)
        return
    row = row or _new_action(turn, member, src, LOG)
    row.kind, row.payload, row.undone_at = LOG, done.payload, None
    turn.db.flush()
    answer(turn, member, src, row, done, new)


def on_edit(turn: Turn, msg: Message, member: Member) -> bool:
    """An edited message corrects its log: undo it, apply the new reading, edit the reply. An
    edit that no longer reads as a log undoes it and says so. Edits never save a photo."""
    text = msg.text if msg.text is not None else (msg.caption if msg.photo else None)
    if text is None or msg.date <= 0 or turn.now - utc_of(msg.date) > TOO_OLD:
        return False
    if msg.photo and photos_caption_is_progress(text):
        return True
    src = source_of(msg, edited=True)
    row = action_of(turn, src.chat_id, src.message_id)
    if row is not None and (row.user_id != member.id or _is_photo(row)):
        return True  # a saved or offered photo stays as it is
    live = row is not None and row.undone_at is None
    before = dict(row.payload.get("prs") or {}) if row is not None and live else {}
    if row is not None and live:
        revert(turn, member, row.payload)
        if row.payload.get("react"):  # a 👍 comes back below if the new reading earns one
            turn.react(src.chat_id, src.message_id, None)
    result = read(turn, member, text)
    if isinstance(result, NoMatch):
        if row is None:
            return False
        if live:
            row.undone_at = turn.now
            if row.reply_message_id is not None:
                turn.edit_at(row.chat_id, row.reply_message_id, texts.UNDONE_EDIT)
        return True
    if isinstance(result, Ask):
        _ask(turn, member, src, result, row)
        return True
    _log(turn, member, src, list(result.items), row, new=row is None, before=before)
    return True


def _is_photo(row: BotAction) -> bool:
    return row.kind != ASK and (row.kind != LOG or "photo" in row.payload)


def photos_caption_is_progress(text: str) -> bool:
    from homehub_fitness.bot.handlers.photos import progress_note

    return progress_note(text) is not None


# --- undo ------------------------------------------------------------------------------------


def own_action(
    turn: Turn, cq: CallbackQuery, member: Member, arg: str, window: timedelta = UNDO_WINDOW
) -> BotAction | None:
    """The action a button names, if it is this member's and younger than ``window`` (24 h);
    else the press is answered and None comes back."""
    action_id = parse_id(arg)
    row = turn.db.get(BotAction, action_id) if action_id is not None else None
    if row is None:
        turn.answer(texts.EXPIRED_BUTTON)
        return None
    if row.user_id != member.id:
        turn.answer(texts.NOT_YOURS)
        return None
    if turn.now - row.created_at > window:
        turn.answer(texts.EXPIRED_BUTTON)
        return None
    return row


def _undo(turn: Turn, member: Member, row: BotAction) -> None:
    if row.kind in (LOG, ASK):
        revert(turn, member, row.payload)
    row.undone_at = turn.now
    turn.db.flush()


def _told_undone(turn: Turn, row: BotAction, text: str) -> None:
    if row.reply_message_id is not None:
        turn.edit_at(row.chat_id, row.reply_message_id, text)
    if row.payload.get("react"):
        turn.react(row.chat_id, row.message_id, None)


def undo_button(turn: Turn, cq: CallbackQuery, member: Member, arg: str) -> None:
    row = own_action(turn, cq, member, arg)
    if row is None:
        return
    if row.undone_at is not None or row.kind not in (LOG, ASK):
        turn.answer(texts.EXPIRED_BUTTON)
        return
    _undo(turn, member, row)
    turn.edit(cq.message, texts.UNDONE)
    if row.payload.get("react"):
        turn.react(row.chat_id, row.message_id, None)
    if row.reply_message_id is not None and cq.message is not None:
        same = (cq.message.chat.id, cq.message.message_id) == (row.chat_id, row.reply_message_id)
        if not same:
            turn.edit_at(row.chat_id, row.reply_message_id, texts.UNDONE)
    turn.answer(texts.DONE)


def undo(turn: Turn, msg: Message, member: Member | None, args: str) -> None:
    """``/undo``: the member's last log of the last 24 h (in a group: in that group)."""
    if member is None:
        return
    q = select(BotAction).where(
        BotAction.user_id == member.id,
        BotAction.undone_at.is_(None),
        BotAction.kind.in_((LOG, ASK)),
        BotAction.created_at >= turn.now - UNDO_WINDOW,
    )
    if not msg.chat.private:
        q = q.where(BotAction.chat_id == msg.chat.id)
    row = turn.db.scalar(q.order_by(BotAction.created_at.desc(), BotAction.id.desc()).limit(1))
    if row is None:
        turn.reply(msg, texts.NOTHING_TO_UNDO)
        return
    _undo(turn, member, row)
    _told_undone(turn, row, texts.UNDONE)
    turn.reply(msg, texts.UNDONE)


# --- reading back (private) -------------------------------------------------------------------


def _chunks(lines: list[str], limit: int = 3500) -> list[str]:
    out, cur = [], ""
    for line in lines:
        if cur and len(cur) + len(line) + 1 > limit:
            out.append(cur)
            cur = ""
        cur = f"{cur}\n{line}" if cur else line
    if cur:
        out.append(cur)
    return out


def journal_cmd(turn: Turn, msg: Message, member: Member | None, args: str) -> None:
    """``/journal``: the last 10 notes, oldest first, protected from forwarding."""
    if member is None:
        return
    rows = journal.recent(turn.ctx(member), 10)
    if not rows:
        turn.reply(msg, texts.NO_JOURNAL)
        return
    lines = [
        f"<b>{texts.short_date(row.date)}</b> {texts.esc(text) if text else texts.NOT_OPENED}"
        for row, text in reversed(rows)
    ]
    for chunk in _chunks(lines):
        turn.say(msg.chat.id, chunk, protect=True)


def _kg(x: Any) -> str:
    return fmt_kg(float(x))


def records(turn: Turn, msg: Message, member: Member | None, args: str) -> None:
    """``/records``: best e1RM, heaviest and most reps of the 10 most logged exercises."""
    if member is None:
        return
    ctx = turn.ctx(member)
    workouts.auto_close(ctx)
    lines = []
    for xid in workouts.most_logged(ctx, 10):
        rec = workouts.exercise_history(ctx, xid, "all")["records"]
        parts = []
        if rec["best_e1rm"]:
            parts.append(f"est. 1RM {_kg(rec['best_e1rm']['value'])} kg")
        if rec["heaviest"]:
            s = rec["heaviest"]["set"]
            parts.append(f"heaviest {_kg(s['weight_kg'])} kg × {s['reps'] or 0}")
        if rec["most_reps"]:
            parts.append(f"most reps {int(rec['most_reps']['value'])}")
        if parts:
            name = texts.esc(ctx.catalog.exercises[xid].name_en)
            lines.append(f"<b>{name}</b>: " + " · ".join(parts))
    turn.reply(msg, "\n".join(lines) if lines else texts.NO_RECORDS)
