"""Insights in Telegram: ``/progress``, ``/recap``, the
Monday recap, the effort question and the level question.

**Commands** (private chat only): ``/progress`` (``/progress 12``: twelve weeks) is
``GET /progress/insights`` in words, from the same service; ``/recap`` shows the member's two
switches (the weekly recap; "ask me how hard it was") with buttons ``ins:recap:on|off``,
``ins:effort:on|off`` and ``ins:now`` (last week's recap at once); ``/recap on``, ``off``,
``now`` do the same by word.

**The Monday job** (:func:`recap_job`; only with ``HUB_FITNESS_PREVIEW=on``, the stop for
everything the bot sends by itself): from 08:00 on the member's Monday, for members with the
recap on, once per member and week (a ``fitness_previews`` row, channel ``recap``, keyed by
the recapped Monday). Build (it may commit), claim and commit, send with nothing open, mark,
as the evening preview does; a week with no session and no weigh-in is a ``skipped`` row
(``empty``) and sends nothing. The recap goes to the member's own Telegram id, never a group.

**The effort question** (:func:`effort_job`): for members with ``ask_effort`` on, once per
training day (a row with channel ``effort``, keyed by the session's date), 45 minutes after
the last done set of a strength session that has no answer yet: ten buttons
``eff:<workout id>:<1..10>``. A press checks the session is the presser's and saves
``workouts.set_rpe``; nothing else is written.

**The level question** rides on a recap: [Yes, Intermediate] (``lvl:yes``) applies the
pending level suggestion (``progress.apply``: only the level changes); [Not now]
(``lvl:later``) dismisses it (it is made once, so it is not asked again). ``/level`` changes
the level any time.

Log lines hold the member id, a date and a code.
"""

import logging
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from sqlalchemy import select

from homehub_fitness.bot import render_insights as rin
from homehub_fitness.bot import texts
from homehub_fitness.bot.context import Out, Turn, parse_id
from homehub_fitness.bot.handlers import preview as preview_handler
from homehub_fitness.bot.telegram import (
    CallbackQuery,
    Message,
    NetworkError,
    TelegramError,
    message_payload,
)
from homehub_fitness.catalog.model import Catalog
from homehub_fitness.models import Member, Suggestion, Workout
from homehub_fitness.schemas import NotifyIn
from homehub_fitness.services import insights as svc
from homehub_fitness.services import notify, progress, workouts
from homehub_fitness.services import preview as rows
from homehub_fitness.services.common import (
    LEVEL_WORDS,
    Ctx,
    FitnessError,
    get_profile,
    level_word,
)

if TYPE_CHECKING:
    from homehub_fitness.bot.runner import Runner

log = logging.getLogger("homehub_fitness.bot")

SCAN_EVERY = 60.0  # seconds between two scans of each job
MAX_PER_CYCLE = 3  # members a cycle, as the preview
RECAP_SCAN, EFFORT_SCAN = "recap_scan", "effort_scan"  # the runner's memory


# --- /progress ----------------------------------------------------------------------------------


def progress_cmd(turn: Turn, msg: Message, member: Member | None, args: str) -> None:
    """``/progress``: the member's own numbers, as the Hub's Progress shows them."""
    if member is None:
        return
    ctx = turn.ctx(member)
    profile = get_profile(ctx)
    if profile is None:
        turn.reply(msg, texts.NEED_SETUP)
        return
    weeks = 12 if args.strip() == "12" else 8
    turn.reply(msg, rin.progress(svc.insights(ctx, profile, weeks)))


# --- /recap: the switches -----------------------------------------------------------------------


def _view(turn: Turn, member: Member) -> tuple[str, dict[str, Any]]:
    paused = turn.bot.runtime.config.preview != "on"
    return rin.settings(notify.get(turn.ctx(member)), paused=paused)


def _put(turn: Turn, member: Member, **fields: Any) -> str | None:
    try:
        notify.put(turn.ctx(member), NotifyIn(**fields))
    except FitnessError as exc:
        return f"{exc.message}."
    return None


def recap_cmd(turn: Turn, msg: Message, member: Member | None, args: str) -> None:
    """``/recap``: the two switches. ``/recap on``, ``off``, ``now``."""
    if member is None:
        return
    word = args.strip().lower()
    said = None
    if word == "now":
        show_recap(turn, member, msg.chat.id)
        return
    if word in ("on", "off"):
        said = _put(turn, member, recap=word == "on")
    elif word:
        said = texts.RECAP_USAGE
    if said is not None:
        turn.reply(msg, esc_said(said))
        return
    turn.reply(msg, *_view(turn, member))


def esc_said(said: str) -> str:
    return said if said == texts.RECAP_USAGE else texts.esc(said)


def settings_button(turn: Turn, cq: CallbackQuery, member: Member, arg: str) -> None:
    """``ins:recap:on|off``, ``ins:effort:on|off``, ``ins:now``."""
    msg = cq.message
    what, _, state = arg.partition(":")
    if what == "now":
        turn.answer()
        if msg is not None:
            show_recap(turn, member, msg.chat.id)
        return
    field = {"recap": "recap", "effort": "ask_effort"}.get(what)
    if field is None or state not in ("on", "off"):
        turn.answer(texts.EXPIRED_BUTTON)
        return
    said = _put(turn, member, **{field: state == "on"})
    if said is not None:
        turn.answer(said)
        return
    turn.edit(msg, *_view(turn, member))
    turn.answer(texts.SAVED)


# --- the recap ----------------------------------------------------------------------------------


def _member_ctx(turn: Turn, member: Member) -> Ctx:
    """The member's own today (their zone moves the clock)."""
    local = notify.local_now(notify.row(turn.db, member.id), turn.now, turn.bot.runtime.config.tz)
    return turn.bot.runtime.ctx_for(turn.db, member.id, today=local.date(), now=lambda: turn.now)


def show_recap(turn: Turn, member: Member, chat_id: int) -> None:
    """Last week's recap now (``/recap now``): built and sent at once, no row. The level
    question rides on it as on the Monday one, and counts as asked."""
    ctx = _member_ctx(turn, member)
    profile = get_profile(ctx)
    if profile is None:
        turn.say(chat_id, texts.NEED_SETUP)
        return
    monday = ctx.today - timedelta(days=ctx.today.weekday() + 7)
    found = svc.recap(ctx, profile, monday)
    if found is None:
        turn.say(chat_id, rin.NOTHING)
        return
    turn.say(chat_id, rin.recap(found, ctx.today), rin.recap_buttons(found))
    if found.level is not None:
        svc.asked_level(turn.db, int(found.level["id"]), monday)


def recap_job(runner: "Runner") -> None:
    """A cycle job: last week's recap for the members whose Monday morning has come."""
    _scan(runner, RECAP_SCAN, svc.recap_due, send_recap)


def _scan(runner: "Runner", key: str, due: Any, send: Any) -> None:
    config = runner.runtime.config
    if config.preview != "on":
        return
    mono = runner.clock.monotonic()
    if mono - float(runner.memory.get(key, float("-inf"))) < SCAN_EVERY:
        return
    now = runner.clock.now()
    with runner.session() as db:
        found = due(db, now, config.tz)
        db.rollback()  # reads only
    runner.memory[key] = mono if len(found) <= MAX_PER_CYCLE else float("-inf")
    for item in found[:MAX_PER_CYCLE]:
        try:
            send(runner, item, now)
        except Exception as exc:  # one member's bug never stops the others or loops
            log.warning(
                "%s: member %s failed: %s at %s",
                key, item.member_id, type(exc).__name__, preview_handler._where(exc),
            )  # fmt: skip


def _reachable(db: Any, member_id: int, switch: str) -> tuple[Member, int] | None:
    """The member and their Telegram id, if they still want this and can be written to."""
    member = db.get(Member, member_id)
    n = notify.row(db, member_id)
    if (
        member is None
        or member.status != "active"
        or member.tg_user_id is None
        or not member.can_dm
        or n is None
        or not getattr(n, switch)
    ):
        return None
    return member, int(member.tg_user_id)


def send_recap(runner: "Runner", item: svc.RecapDue, now: datetime) -> None:
    """Build, claim, send, mark (the preview's order: nothing is open while Telegram answers)."""
    text: str | None = None
    buttons: dict[str, Any] | None = None
    level_id: int | None = None
    reason = "empty"
    with runner.session() as db:
        found = _reachable(db, item.member_id, "recap")
        if found is None:
            return
        _, chat_id = found
        ctx = runner.runtime.ctx_for(db, item.member_id, today=item.local_date, now=lambda: now)
        try:
            profile = get_profile(ctx)
            built = svc.recap(ctx, profile, item.monday) if profile is not None else None
            if profile is None:
                reason = "no_profile"
            elif built is not None:
                text, buttons = rin.recap(built, item.local_date), rin.recap_buttons(built)
                level_id = int(built.level["id"]) if built.level is not None else None
        except Exception as exc:  # a bug in the build: a failed attempt (3 in all), never a loop
            reason = f"error:{type(exc).__name__}"
            log.warning(
                "recap: member %s, %s: build failed: %s at %s",
                item.member_id, item.monday, type(exc).__name__, preview_handler._where(exc),
            )  # fmt: skip
        db.rollback()  # the build's own commits are done; reads only from here
    _claim_send_mark(
        runner, item.member_id, item.monday, svc.RECAP, chat_id, text, buttons, now, reason,
        after=(lambda db: svc.asked_level(db, level_id, item.monday)) if level_id else None,
    )  # fmt: skip


def _claim_send_mark(
    runner: "Runner",
    member_id: int,
    key: Any,
    channel: str,
    chat_id: int,
    text: str | None,
    buttons: dict[str, Any] | None,
    now: datetime,
    reason: str,
    after: Any = None,
) -> None:
    """Steps 2 to 4 of the preview's order for one message: the row as ``claimed`` (or
    ``skipped`` with ``reason`` when ``text`` is None; ``failed`` when the reason is an
    ``error:``) committed before the send; the send to
    the member's own chat; then ``sent`` (and ``after(db)``), ``failed`` or, on 403,
    ``skipped`` ``no_dm`` with ``can_dm`` false."""
    with runner.session() as db:
        row_id = rows.claim(db, member_id, key, channel, now)
        if row_id is None:
            return
        if text is None:
            state = rows.FAILED if reason.startswith("error:") else rows.SKIPPED
            rows.mark(db, row_id, state, now, reason=reason)
        db.commit()
    if text is None:
        log.info("%s: member %s, %s: %s", channel, member_id, key, reason)
        return
    try:
        sent = runner.send(Out("sendMessage", message_payload(chat_id, text, buttons)))
    except TelegramError as exc:
        blocked = exc.status == 403
        state = rows.SKIPPED if blocked else rows.FAILED
        code = "no_dm" if blocked else f"error:telegram{exc.status}"
        preview_handler._mark(
            runner, row_id, state, reason=code, blocked=member_id if blocked else None
        )
        log.info("%s: member %s, %s: %s", channel, member_id, key, code)
        return
    except NetworkError:
        preview_handler._mark(runner, row_id, rows.FAILED, reason="error:network")
        log.info("%s: member %s, %s: error:network", channel, member_id, key)
        return
    with runner.session() as db:
        rows.mark(db, row_id, rows.SENT, runner.clock.now(), message_ids={"summary": sent})
        if after is not None:
            after(db)
        db.commit()
    log.info("%s: member %s, %s: sent", channel, member_id, key)


# --- the effort question -----------------------------------------------------------------------


def effort_job(runner: "Runner") -> None:
    """A cycle job: "how hard was it?" 45 minutes after a member's last log of the day."""
    _scan(runner, EFFORT_SCAN, svc.effort_due, send_effort)


def send_effort(runner: "Runner", item: svc.EffortDue, now: datetime) -> None:
    with runner.session() as db:
        found = _reachable(db, item.member_id, "ask_effort")
        w = db.get(Workout, item.workout_id)
        if found is None or w is None or w.user_id != item.member_id or w.rpe is not None:
            return
        _, chat_id = found
        text, buttons = rin.effort_question(w.id, w.name)
        db.rollback()
    _claim_send_mark(
        runner, item.member_id, item.day, svc.EFFORT, chat_id, text, buttons, now, "answered"
    )


def effort_button(turn: Turn, cq: CallbackQuery, member: Member, arg: str) -> None:
    """``eff:<workout id>:<1..10>``: the presser's own session only."""
    head, _, tail = arg.partition(":")
    workout_id, rpe = parse_id(head), parse_id(tail)
    if workout_id is None or rpe is None or not workouts.RPE_MIN <= rpe <= workouts.RPE_MAX:
        turn.answer(texts.EXPIRED_BUTTON)
        return
    w = turn.db.get(Workout, workout_id)
    if w is None:
        turn.answer(texts.EXPIRED_BUTTON)
        return
    if w.user_id != member.id:
        turn.answer(texts.NOT_YOURS)
        return
    try:
        workouts.set_rpe(turn.ctx(member), workout_id, rpe)
    except FitnessError:
        turn.answer(texts.EXPIRED_BUTTON)
        return
    turn.edit(cq.message, rin.effort_saved(rpe, w.name))
    turn.answer(texts.SAVED)


# --- the level question ------------------------------------------------------------------------


def _pending_level(turn: Turn, member: Member) -> Suggestion | None:
    return turn.db.scalar(
        select(Suggestion)
        .where(
            Suggestion.user_id == member.id,
            Suggestion.kind == "level",
            Suggestion.status == "pending",
        )
        .order_by(Suggestion.id)
        .limit(1)
    )


def level_answer(turn: Turn, cq: CallbackQuery, member: Member, arg: str) -> None:
    """``lvl:yes`` and ``lvl:later`` under a recap (``/level``'s own ``lvl:<level>`` stays)."""
    msg = cq.message
    row = _pending_level(turn, member)
    if row is None:
        turn.edit_buttons(msg, {"inline_keyboard": []})
        turn.answer(texts.EXPIRED_BUTTON)
        return
    ctx = turn.ctx(member)
    to = str(row.payload.get("to"))
    try:
        if arg == "yes":
            progress.apply(ctx, row.id)
        else:
            progress.dismiss(ctx, row.id)
    except (FitnessError, ValueError):  # the level changed since: /level shows it
        turn.answer(texts.FAILED)
        return
    turn.edit_buttons(msg, {"inline_keyboard": []})
    if arg == "yes" and msg is not None:
        turn.say(msg.chat.id, level_text(turn.bot.runtime.catalog, to))
    elif msg is not None:
        turn.say(msg.chat.id, texts.LEVEL_LATER)
    turn.answer(texts.DONE)


def level_text(catalog: Catalog, level: str) -> str:
    sets = [catalog.programs.sets[level][priority] for priority in (1, 2, 3)]
    max_days = catalog.programs.max_lifting_days_new if level == "new" else None
    word = LEVEL_WORDS.get(level, level_word(level))
    return texts.level_changed(word, level, sets, catalog.muscles.bands[level], max_days)
