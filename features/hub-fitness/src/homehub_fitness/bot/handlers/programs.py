"""Setup in private, programs and meal plans on demand.

Everything goes through the Hub's own services, so the bot shows the Hub's numbers:
``profile.setup`` (profile, targets, program and this week's plan in one transaction),
``profile.update`` for ``/setup`` again, ``workouts.regenerate_program``, ``plans.generate`` and
``plans.undo``, and the read services behind ``/today``, ``/program``, ``/plan``, ``/shop`` and
``/targets``. Nothing new in the engine.

- **Where.** Answers go to the private chat. Asked in a group (a command, or "@bot program" /
  "@bot meal plan"), the bot sends them privately and says "Sent you a private message"; a
  member with no private chat yet gets the start button and nothing else.
- **The dialog** (``bot/dialogs.py``) lives in ``fitness_bot_dialogs`` (kind ``setup``): one
  message per step, buttons edit it in place, a typed answer gets the next question as a new
  message. A button only works for the open step. The row goes on finish, cancel and after 24 h.
- **Generations** (setup, ``/program new``, ``/plan new``): 10 a member a day (``limits``). A
  meal plan takes about half a second of CPU, so "Working on it…" goes out first
  (``Turn.send_now``, which commits the turn's bookkeeping, so no write is open while Telegram
  answers). The loop handles one update at a time, so one member's generations never overlap.
- **Undo** of a new plan or program: an action row (kind ``plan`` or ``program``, natural key
  the request message, so a replayed update does nothing twice) and ``pundo:<action>`` (24 h,
  the member's own): ``plans.undo`` brings the earlier plan back, ``workouts.undo_program`` the
  earlier program.
"""

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from homehub_fitness.bot import dialogs, texts
from homehub_fitness.bot import render_howto as rh
from homehub_fitness.bot import render_plans as rp
from homehub_fitness.bot import render_preview as rpv
from homehub_fitness.bot.context import Out, Turn
from homehub_fitness.bot.handlers import logs
from homehub_fitness.bot.telegram import CallbackQuery, Message, message_payload
from homehub_fitness.engine.units import iso_week
from homehub_fitness.models import BotAction, Member, Profile
from homehub_fitness.services import catalog as catalog_svc
from homehub_fitness.services import notify, plans, shopping, workouts
from homehub_fitness.services import profile as profile_svc
from homehub_fitness.services import today as today_svc
from homehub_fitness.services.common import Ctx, FitnessError, get_profile

PLAN, PROGRAM = "plan", "program"  # action kinds: what an Undo takes back
TYPED_FRESH = timedelta(hours=1)  # after that, only a number is still read as the typed answer
EQUIPMENT_WORDS = dict(dialogs.EQUIPMENT)
MENTIONS: dict[str, tuple[str, str]] = {
    "program": ("program", ""), "programme": ("program", ""), "gym program": ("program", ""),
    "my program": ("program", ""), "workout": ("program", ""), "workouts": ("program", ""),
    "new program": ("program", "new"), "program new": ("program", "new"),
    "meal plan": ("plan", ""), "plan": ("plan", ""), "meals": ("plan", ""),
    "food plan": ("plan", ""), "my meal plan": ("plan", ""), "food": ("plan", ""),
    "new meal plan": ("plan", "new"), "new plan": ("plan", "new"), "plan new": ("plan", "new"),
    "shopping": ("shop", ""), "shopping list": ("shop", ""), "shop": ("shop", ""),
    "today": ("today", ""), "targets": ("targets", ""), "setup": ("setup", ""),
}  # fmt: skip


@dataclass(frozen=True)
class Dest:
    """Where an answer goes: the member's private chat; ``group``: the request came from there."""

    chat_id: int
    group: int | None = None


def _dest(turn: Turn, msg: Message, member: Member, command: str) -> Dest | None:
    if msg.chat.private:
        return Dest(msg.chat.id)
    if not member.can_dm or member.tg_user_id is None:
        turn.reply(msg, texts.open_private_for(command), turn.start_button())
        return None
    return Dest(member.tg_user_id, msg.chat.id)


def _say(
    turn: Turn, dest: Dest, text: str, buttons: dict[str, Any] | None = None, *, first: bool = True
) -> None:
    """A text in the private chat, split at 4,000 characters (the buttons on the last part).
    Only the first message of an answer carries the group fallback, so a bounce is told once."""
    chunks = rp.split(text)
    for n, chunk in enumerate(chunks):
        fallback = dest.group if first and n == 0 else None
        last = n == len(chunks) - 1
        turn.say(dest.chat_id, chunk, buttons if last else None, fallback_chat=fallback)


def _told(turn: Turn, msg: Message, dest: Dest) -> None:
    if dest.group is not None:
        turn.reply(msg, texts.SENT_PRIVATE)


def _catalog(turn: Turn) -> Any:
    return turn.bot.runtime.catalog


def _measures(turn: Turn) -> dict[str, str]:
    return {xid: x.measure for xid, x in _catalog(turn).exercises.items()}


def _week(turn: Turn, args: set[str]) -> str:
    return iso_week(turn.today + timedelta(days=7) if "next" in args else turn.today)


def _words(args: str) -> set[str]:
    return {w for w in args.lower().replace(",", " ").split() if w}


def _profile(turn: Turn, member: Member) -> tuple[Ctx, Profile | None]:
    ctx = turn.ctx(member)
    return ctx, get_profile(ctx)


# --- /setup and its dialog ------------------------------------------------------------------


def setup_cmd(turn: Turn, msg: Message, member: Member | None, args: str) -> None:
    """``/setup``: the questions in the private chat; again = change the answers. A setup left
    half done carries on where it stopped (Cancel starts over)."""
    if member is None:
        return
    dest = _dest(turn, msg, member, "setup")
    if dest is None:
        return
    open_row = turn.dialog(member, dialogs.KIND)
    if open_row is not None:
        data, note = dict(open_row.data), dialogs.RESUMED
    else:
        data, note = dialogs.start(_profile(turn, member)[1]), ""
    text, buttons = _next_view(turn, member, data, note)
    _say(turn, dest, text, buttons)
    _told(turn, msg, dest)


def _show(
    turn: Turn, chat_id: int, edit: Message | None, text: str, buttons: dict[str, Any] | None
) -> None:
    if edit is not None:
        turn.edit(edit, text, buttons)
    else:
        turn.say(chat_id, text, buttons)


def _next_view(
    turn: Turn, member: Member, data: dict[str, Any], note: str = ""
) -> tuple[str, dict[str, Any]]:
    """The next question (or the summary), with the dialog row saved at that step."""
    catalog = _catalog(turn)
    step = dialogs.next_step(data)
    if step == "sum":
        built = dialogs.build(data)
        if isinstance(built, str):
            dialogs.ask_again(data, built)
            step, note = dialogs.next_step(data), dialogs.ASK_AGAIN
        else:
            try:
                preview = profile_svc.preview(turn.ctx(member), built)
            except FitnessError as exc:
                dialogs.ask_again(data, _step_for(exc.code))
                step, note = dialogs.next_step(data), exc.message
            else:
                turn.open_dialog(member, dialogs.KIND, "sum", data)
                return dialogs.summary(preview, data, catalog)
    turn.open_dialog(member, dialogs.KIND, step, data)
    return dialogs.question(step, data, catalog, turn.today, note)


def _ask(
    turn: Turn,
    member: Member,
    data: dict[str, Any],
    chat_id: int,
    edit: Message | None,
    note: str = "",
) -> None:
    text, buttons = _next_view(turn, member, data, note)
    _show(turn, chat_id, edit, text, buttons)


def _step_for(code: str) -> str:
    return {"bad_birth_year": "birth", "unknown_shop": "shops", "bad_exclusion": "excl",
            "unknown_ingredient": "excl"}.get(code, "goal")  # fmt: skip


def _minor(turn: Turn, member: Member, chat_id: int, edit: Message | None) -> None:
    turn.close_dialog(member)
    _show(turn, chat_id, edit, dialogs.MINOR, None)


def dialog_text(turn: Turn, msg: Message, member: Member) -> bool:
    """Gate step 10: a typed answer (birth year, height, weight, budget). Text at a button step
    is not the dialog's: it goes on to the log handlers. After an hour only a number still
    counts as the answer, so a member who left the setup half done can log again."""
    dialog = turn.dialog(member, dialogs.KIND)
    if dialog is None or dialog.step not in dialogs.TYPED or not msg.text:
        return False
    is_number = dialogs.number(msg.text) is not None
    if not is_number and turn.now - dialog.updated_at > TYPED_FRESH:
        return False
    data = dict(dialog.data)
    out = dialogs.typed(dialog.step, msg.text, data, turn.today)
    if out.kind == "minor":
        _minor(turn, member, msg.chat.id, None)
    elif out.kind == "again":
        text, buttons = dialogs.question(dialog.step, data, _catalog(turn), turn.today, out.text)
        turn.reply(msg, text, buttons)
        dialog.updated_at = turn.now
        turn.db.flush()
    else:
        _ask(turn, member, data, msg.chat.id, None)
    return True


def setup_button(turn: Turn, cq: CallbackQuery, member: Member, arg: str) -> None:
    """``su:<step>:<value>``: the open step's buttons only; ``su:x:-`` stops the dialog."""
    msg = cq.message
    if msg is None or not msg.chat.private:
        turn.answer(texts.EXPIRED_BUTTON)
        return
    step, _, value = arg.partition(":")
    dialog = turn.dialog(member, dialogs.KIND)
    if dialog is None:
        turn.answer(texts.EXPIRED_BUTTON)
        return
    data = dict(dialog.data)
    if step == "x":
        turn.close_dialog(member)
        turn.edit(msg, dialogs.CANCELLED_EDIT if dialogs.editing(data) else dialogs.CANCELLED)
        return
    if step != dialog.step:
        turn.answer(texts.EXPIRED_BUTTON)
        return
    if step == "sum":
        if value == "chg":
            dialogs.restart(data)
            _ask(turn, member, data, msg.chat.id, msg)
        elif value == "go":
            _finish(turn, cq, member, data)
        else:
            turn.answer(texts.EXPIRED_BUTTON)
        return
    out = dialogs.press(step, value, data, _catalog(turn), turn.today)
    if out.kind == "minor":
        _minor(turn, member, msg.chat.id, msg)
    elif out.kind == "again":
        turn.answer(out.text)
    elif out.kind == "stay":  # a toggle: the same question with the new marks
        turn.open_dialog(member, dialogs.KIND, step, data)
        text, buttons = dialogs.question(step, data, _catalog(turn), turn.today)
        turn.edit(msg, text, buttons)
    else:
        _ask(turn, member, data, msg.chat.id, msg)


def _finish(turn: Turn, cq: CallbackQuery, member: Member, data: dict[str, Any]) -> None:
    """[Create my plan] or [Save changes]: the guards once more, then the service."""
    msg = cq.message
    if msg is None:  # pragma: no cover - setup_button checked it
        return
    built = dialogs.build(data)
    if isinstance(built, str):
        dialogs.ask_again(data, built)
        _ask(turn, member, data, msg.chat.id, msg, dialogs.ASK_AGAIN)
        return
    if dialogs.is_minor(data, turn.today):
        _minor(turn, member, msg.chat.id, msg)
        return
    if dialogs.thin_guard(data):
        _ask(turn, member, data, msg.chat.id, msg)
        return
    ctx, profile = _profile(turn, member)
    if profile is not None:  # an edit (or a profile made in the Hub meanwhile)
        _update(turn, ctx, member, profile, built, msg)
        return
    if not turn.bot.limits.take(member.id, "generate"):
        turn.answer(texts.GENERATE_LIMIT)
        return
    _working(turn, msg)
    try:
        made = profile_svc.setup(ctx, built)
    except FitnessError as exc:  # nothing of it was kept (the service rolled back)
        _show(turn, msg.chat.id, msg, f"{texts.esc(exc.message)}. {texts.FAILED}", None)
        turn.close_dialog(member)
        return
    turn.close_dialog(member)
    turn.edit(msg, texts.SETUP_READY + "\n" + rp.targets_block(made["targets"], why=False))
    dest = Dest(msg.chat.id)
    _send_program(turn, dest, made["program"], first=False)
    for plan in made["plans"]:
        _say(turn, dest, rp.plan_week(plan), _day_buttons(plan), first=False)
    turn.say(msg.chat.id, texts.SETUP_NEXT)
    if notify.row(turn.db, member.id) is None:  # asked once; No writes nothing
        turn.say(msg.chat.id, *dialogs.tomorrow_question())


def _working(turn: Turn, msg: Message) -> None:
    """The summary message becomes "Working on it…" before the generation starts."""
    payload = {"chat_id": msg.chat.id, "message_id": msg.message_id, "text": texts.WORKING}
    turn.send_now(Out("editMessageText", payload))


def _update(
    turn: Turn, ctx: Ctx, member: Member, profile: Profile, body: Any, msg: Message
) -> None:
    before = profile.version
    out = profile_svc.update(ctx, body)
    turn.close_dialog(member)
    if out["profile"]["version"] == before:
        turn.edit(msg, texts.SETUP_UNCHANGED)
        return
    lines = [texts.SAVED]
    t = out.get("targets")
    if out.get("target_changed") and t:
        lines.append(texts.new_targets(rp.kcal(t["kcal"]), rp.grams(t["protein_g"])))
    else:
        lines.append(texts.TARGETS_SAME)
    if out.get("program_outdated"):
        lines.append(texts.PROGRAM_OUTDATED)
    turn.edit(msg, "\n".join(lines))


# --- /program -------------------------------------------------------------------------------


def _send_program(turn: Turn, dest: Dest, p: dict[str, Any], *, first: bool = True,
                  new: bool = False, buttons: dict[str, Any] | None = None) -> None:  # fmt: skip
    """The header, then one message per day. Under each day one button per exercise, numbered
    as its lines (``hw:x:<slot id>``: that exercise's card), then [How to do them]
    (``phow:<day id>``: all of the day's cards); the last day ends with the hint."""
    header = rp.program_header(p, turn.today, new=new, equipment=EQUIPMENT_WORDS)
    _say(turn, dest, header, buttons, first=first)
    days = list(p.get("days", ()))
    for n, (d, text) in enumerate(zip(days, rp.program_days(p, _measures(turn)), strict=True)):
        if n == len(days) - 1:
            text += f"\n\n<i>{texts.PROGRAM_HOW_HINT}</i>"
        slots = [(int(s["id"]), str(s["exercise_id"])) for s in d.get("slots", ())]
        _say(turn, dest, text, _how_buttons(turn, slots, int(d["id"])), first=False)


def _how_buttons(turn: Turn, slots: list[tuple[int, str]], day_id: int) -> dict[str, Any]:
    """The buttons under a day of the member's program: each exercise, then all of them."""
    rows = rh.plan_rows(_catalog(turn), slots)
    return texts.keyboard(*rows, [(rpv.HOW, f"phow:{day_id}")])


def program_cmd(turn: Turn, msg: Message, member: Member | None, args: str) -> None:
    """``/program``: one message per training day; ``/program new``: a new program from next
    Monday (the Hub's rule), with Undo."""
    if member is None:
        return
    dest = _dest(turn, msg, member, "program")
    if dest is None:
        return
    ctx, profile = _profile(turn, member)
    if profile is None:
        _say(turn, dest, texts.NEED_SETUP)
    elif _words(args) & {"new", "again"}:
        _new_program(turn, msg, member, ctx, profile, dest)
    else:
        p = workouts.get_program(ctx)["program"]
        if p is None:
            _say(turn, dest, texts.NO_PROGRAM)
        else:
            _send_program(turn, dest, p)
    _told(turn, msg, dest)


def _new_program(
    turn: Turn, msg: Message, member: Member, ctx: Ctx, profile: Profile, dest: Dest
) -> None:
    if logs.action_of(turn, msg.chat.id, msg.message_id) is not None:
        return  # this request was handled already (a replayed update)
    if not turn.bot.limits.take(member.id, "generate"):
        _say(turn, dest, texts.GENERATE_LIMIT)
        return
    old = workouts.active_program(ctx)
    p = workouts.regenerate_program(ctx, profile, None)
    buttons = None
    if old is not None:
        row = _action(turn, member, msg, PROGRAM, {"new": p["id"], "old": old.id})
        buttons = texts.keyboard([(texts.UNDO, f"pundo:{row.id}")])
    _send_program(turn, dest, p, new=True, buttons=buttons)


def _action(
    turn: Turn, member: Member, msg: Message, kind: str, payload: dict[str, Any]
) -> BotAction:
    row = BotAction(
        user_id=member.id,
        kind=kind,
        chat_id=msg.chat.id,
        message_id=msg.message_id,
        payload=payload,
        created_at=turn.now,
    )
    turn.db.add(row)
    turn.db.flush()
    return row


# --- /plan, its days and recipes ------------------------------------------------------------


def _day_buttons(plan: dict[str, Any], undo: int | None = None) -> dict[str, Any] | None:
    days = [d for d in plan.get("days", ()) if d.get("entries")]
    row = [(rp.WEEKDAYS[date.fromisoformat(d["date"]).weekday()], f"pday:{d['date']}")
           for d in days]  # fmt: skip
    rows = [row[n : n + 4] for n in range(0, len(row), 4)]
    if undo is not None:
        rows.append([(texts.UNDO, f"pundo:{undo}")])
    return texts.keyboard(*rows) if rows else None


def plan_cmd(turn: Turn, msg: Message, member: Member | None, args: str) -> None:
    """``/plan``: this week's meals (``/plan next``: next week's); ``/plan new``: a new plan for
    that week, with Undo."""
    if member is None:
        return
    dest = _dest(turn, msg, member, "plan")
    if dest is None:
        return
    ctx, profile = _profile(turn, member)
    words = _words(args)
    week = _week(turn, words)
    if profile is None:
        _say(turn, dest, texts.NEED_SETUP)
    elif words & {"new", "again"}:
        _new_plan(turn, msg, member, ctx, profile, dest, week)
    else:
        out = plans.get_plan(ctx, profile, week)
        if "days" not in out:  # no plan for that week: {week, plan: None, plan_from, weeks}
            _say(turn, dest, texts.no_plan("next" in words))
        else:
            _say(turn, dest, rp.plan_week(out), _day_buttons(out))
    _told(turn, msg, dest)


def _new_plan(
    turn: Turn,
    msg: Message,
    member: Member,
    ctx: Ctx,
    profile: Profile,
    dest: Dest,
    week: str,
) -> None:
    if logs.action_of(turn, msg.chat.id, msg.message_id) is not None:
        return  # handled already (a replayed update)
    if not turn.bot.limits.take(member.id, "generate"):
        _say(turn, dest, texts.GENERATE_LIMIT)
        return
    payload = message_payload(dest.chat_id, texts.WORKING, None, None, turn.quiet, False)
    sent = turn.send_now(Out("sendMessage", payload))
    try:
        plan = plans.generate(ctx, profile, week)
    except FitnessError as exc:  # the week is over or out of range: nothing was written
        text = f"{texts.esc(exc.message)}."
        if sent is not None:
            turn.edit_at(dest.chat_id, sent, text)
        else:
            _say(turn, dest, text)
        return
    out = plans.plan_out(ctx, profile, plan)
    undo = None
    if out.get("can_undo"):
        undo = _action(turn, member, msg, PLAN, {"week": week, "version": plan.version}).id
    chunks = rp.split(rp.plan_week(out))
    buttons = _day_buttons(out, undo)
    for n, chunk in enumerate(chunks):
        last = n == len(chunks) - 1
        if n == 0 and sent is not None:
            turn.edit_at(dest.chat_id, sent, chunk, buttons if last else None)
        else:
            turn.say(dest.chat_id, chunk, buttons if last else None,
                     fallback_chat=dest.group if n == 0 else None)  # fmt: skip


def _private_press(turn: Turn, cq: CallbackQuery) -> Message | None:
    if cq.message is None or not cq.message.chat.private:
        turn.answer(texts.EXPIRED_BUTTON)
        return None
    return cq.message


def _day_of(turn: Turn, member: Member, day: date) -> tuple[Ctx, dict[str, Any] | None]:
    ctx, profile = _profile(turn, member)
    if profile is None:
        return ctx, None
    try:  # button data can be forged: a date outside the app's years is just "no meals"
        out = plans.get_plan(ctx, profile, iso_week(day))
    except FitnessError:
        return ctx, None
    for d in out.get("days", ()):
        if d["date"] == day.isoformat():
            return ctx, d
    return ctx, None


def _parse_day(text: str) -> date | None:
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def day_button(turn: Turn, cq: CallbackQuery, member: Member, arg: str) -> None:
    """``pday:<date>``: that day's meals in detail, a button per recipe."""
    msg = _private_press(turn, cq)
    if msg is None:
        return
    day = _parse_day(arg)
    if day is None:
        turn.answer(texts.EXPIRED_BUTTON)
        return
    _, d = _day_of(turn, member, day)
    if d is None or not d.get("entries"):
        turn.answer(texts.NO_MEALS_THAT_DAY)
        return
    rows = [[(f"{e['slot_label']}: {e['short_en']}"[:60], f"rcp:{d['date']}:{e['slot']}")]
            for e in d["entries"]]  # fmt: skip
    turn.say(msg.chat.id, rp.plan_day(d), texts.keyboard(*rows))


def recipe_button(turn: Turn, cq: CallbackQuery, member: Member, arg: str) -> None:
    """``rcp:<date>:<slot>``: the recipe of that meal, amounts for the member's portion."""
    msg = _private_press(turn, cq)
    if msg is None:
        return
    day_text, _, slot = arg.partition(":")
    day = _parse_day(day_text)
    if day is None or not slot:
        turn.answer(texts.EXPIRED_BUTTON)
        return
    ctx, d = _day_of(turn, member, day)
    entry = next((e for e in (d or {}).get("entries", ()) if e["slot"] == slot), None)
    if entry is None:
        turn.answer(texts.MEAL_GONE)
        return
    try:
        page = catalog_svc.recipe_page(ctx, entry["recipe_id"], None, f"{day.isoformat()}.{slot}")
    except FitnessError:
        turn.answer(texts.MEAL_GONE)
        return
    for chunk in rp.split(rp.recipe(page)):
        turn.say(msg.chat.id, chunk)


def undo_button(turn: Turn, cq: CallbackQuery, member: Member, arg: str) -> None:
    """``pundo:<action>``: the earlier plan or program back (24 h, the member's own)."""
    row = logs.own_action(turn, cq, member, arg)
    if row is None:
        return
    if row.undone_at is not None or row.kind not in (PLAN, PROGRAM):
        turn.answer(texts.EXPIRED_BUTTON)
        return
    ctx, profile = _profile(turn, member)
    if profile is None:
        turn.answer(texts.EXPIRED_BUTTON)
        return
    try:
        if row.kind == PLAN:
            out = plans.undo(ctx, profile, str(row.payload["week"]), int(row.payload["version"]))
            text = texts.PLAN_UNDONE + "\n\n" + rp.plan_week(out)
            buttons = _day_buttons(out)
        else:
            workouts.undo_program(ctx, int(row.payload["new"]), int(row.payload["old"]))
            text, buttons = texts.PROGRAM_UNDONE, None
    except FitnessError:
        turn.answer(texts.CHANGED_SINCE)
        return
    row.undone_at = turn.now
    turn.db.flush()
    turn.edit(cq.message, rp.split(text)[0], buttons)
    turn.answer(texts.DONE)


# --- /shop, /today, /targets ----------------------------------------------------------------


def shop_cmd(turn: Turn, msg: Message, member: Member | None, args: str) -> None:
    """``/shop``: this week's list (``/shop next``: next week's), in shop order."""
    if member is None:
        return
    dest = _dest(turn, msg, member, "shop")
    if dest is None:
        return
    ctx, profile = _profile(turn, member)
    if profile is None:
        _say(turn, dest, texts.NEED_SETUP)
    else:
        words = _words(args)
        out = shopping.shopping_out(ctx, profile, _week(turn, words), None, None)
        if not out["has_plan"]:
            _say(turn, dest, texts.no_plan("next" in words))
        else:
            for n, chunk in enumerate(rp.shopping(out)):
                _say(turn, dest, chunk, first=n == 0)
    _told(turn, msg, dest)


def today_cmd(turn: Turn, msg: Message, member: Member | None, args: str) -> None:
    if member is None:
        return
    dest = _dest(turn, msg, member, "today")
    if dest is None:
        return
    ctx, profile = _profile(turn, member)
    if profile is None:
        _say(turn, dest, texts.NEED_SETUP)
    else:
        _say(turn, dest, rp.today(today_svc.today(ctx, None)), _today_buttons(turn, ctx))
    _told(turn, msg, dest)


def _today_buttons(turn: Turn, ctx: Ctx) -> dict[str, Any] | None:
    """Under ``/today`` on a training day: the session's exercises as buttons, as under a
    ``/program`` day (planned, started or done: the way to a card is the same)."""
    program = workouts.active_program(ctx)
    day = workouts.scheduled_day(ctx, program, turn.today) if program is not None else None
    if day is None:
        return None
    slots = [(s.id, s.exercise_id) for s in workouts.day_slots(ctx, day)]
    return _how_buttons(turn, slots, day.id) if slots else None


def targets_cmd(turn: Turn, msg: Message, member: Member | None, args: str) -> None:
    if member is None:
        return
    dest = _dest(turn, msg, member, "targets")
    if dest is None:
        return
    ctx, profile = _profile(turn, member)
    if profile is None:
        _say(turn, dest, texts.NEED_SETUP)
    else:
        _say(turn, dest, rp.targets(profile_svc.targets(ctx)))
    _told(turn, msg, dest)


COMMAND_FNS = {
    "setup": setup_cmd, "program": program_cmd, "plan": plan_cmd, "shop": shop_cmd,
    "today": today_cmd, "targets": targets_cmd,
}  # fmt: skip


def on_mention(turn: Turn, msg: Message, member: Member) -> bool:
    """ "@bot program", "@bot meal plan" (and the other command words) in a group mean the
    command; anything else after the mention is not ours."""
    username = turn.bot.username
    if msg.chat.private or not msg.text or not username:
        return False
    text = msg.text.strip()
    prefix = f"@{username}"
    if text[: len(prefix)].casefold() != prefix.casefold():
        return False
    rest = " ".join(text[len(prefix) :].strip(" ,:;.!?").casefold().split())
    hit = MENTIONS.get(rest)
    if hit is None:
        return False
    name, args = hit
    COMMAND_FNS[name](turn, msg, member, args)
    return True
