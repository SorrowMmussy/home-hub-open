"""Exercise cards and picture credits in the private chat, and the weekly link check.

- ``/how`` and the cards themselves are ``handlers/howto.py`` (the
  picker, forgiving search, a card's way on).
- ``/credits``: who drew the pictures, the licence and what we changed; ``/credits <exercise>``:
  the source of that exercise's picture, found by the alias table the logs use (``squat``,
  ``bench``, ``pritūpimai``); a word that names several asks with buttons.
- :func:`linkcheck_weekly`: a cycle job, Monday from 04:00 module time, once per ISO week
  (``fitness_bot_state["linkcheck"]``). Only with ``HUB_FITNESS_LINKCHECK=on``. It checks a few
  videos each cycle (one request a second, so the bot never stops answering for long), writes
  the verdicts in a short transaction after each batch and never holds a write open while
  YouTube answers.
"""

from datetime import UTC
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from homehub_fitness.bot import aliases, render_media, texts
from homehub_fitness.bot.context import Turn
from homehub_fitness.bot.handlers.logs import alias_table
from homehub_fitness.bot.telegram import CallbackQuery, Message
from homehub_fitness.catalog.model import Catalog
from homehub_fitness.engine.units import iso_week
from homehub_fitness.models import Member
from homehub_fitness.outbound import linkcheck
from homehub_fitness.services import group, media_status

if TYPE_CHECKING:
    from homehub_fitness.bot.runner import Runner

MAX_OPTIONS = 4
WEEKDAY, HOUR = 1, 4  # Monday from 04:00, module time
BATCH = 6  # videos a cycle (about 6 s at one request a second)
STATE = "linkcheck"


def find(c: Catalog, words: str) -> tuple[str, ...]:
    """Exercise ids the words name: the whole text, else its longest leading run of words."""
    table = alias_table(c)
    tokens = [aliases.normal(t) for t in words.split()][: aliases.MAX_WORDS]
    for k in range(len(tokens), 0, -1):
        key = " ".join(t for t in tokens[:k] if t)
        if key and (ids := table.lookup(key)):
            return tuple(i for i in ids if i in c.exercises and not c.exercises[i].retired)
    return ()


def _options(c: Catalog, ids: tuple[str, ...], verb: str) -> dict[str, Any]:
    rows = [[(c.exercises[i].name_en[:60], f"{verb}:{i}")] for i in ids[:MAX_OPTIONS]]
    return texts.keyboard(*rows)


def _exercise_arg(turn: Turn, arg: str) -> str | None:
    x = turn.bot.runtime.catalog.exercises.get(arg)
    return x.id if x is not None and not x.retired else None


def credits_cmd(turn: Turn, msg: Message, member: Member | None, args: str) -> None:
    """``/credits``: the summary; ``/credits <exercise>``: one picture's source."""
    if member is None:
        return
    c = turn.bot.runtime.catalog
    if not args.strip():
        turn.reply(msg, render_media.credits_summary(c))
        return
    ids = find(c, args)
    if not ids:
        turn.reply(msg, texts.CREDITS_UNKNOWN)
    elif len(ids) > 1:
        turn.reply(msg, texts.HOW_WHICH, _options(c, ids, "cred"))
    else:
        turn.reply(msg, _credit(c, ids[0]))


def _credit(c: Catalog, exercise_id: str) -> str:
    found = c.media.picture(exercise_id)
    row = c.media.credit_for(found[0].file) if found is not None else None
    of = found[1] if found is not None else None
    return render_media.credit_line(c, c.exercises[exercise_id], row, of)


def credits_button(turn: Turn, cq: CallbackQuery, member: Member, arg: str) -> None:
    """``cred:<exercise id>``: one picture's source, in place of the question."""
    exercise_id = _exercise_arg(turn, arg)
    if exercise_id is None or cq.message is None or not cq.message.chat.private:
        turn.answer(texts.EXPIRED_BUTTON)
        return
    turn.edit(cq.message, _credit(turn.bot.runtime.catalog, exercise_id))
    turn.answer()


# --- the weekly link check -------------------------------------------------------------------


def linkcheck_weekly(runner: "Runner") -> None:
    """A cycle job (see the module text). The state row holds the week and how far it got."""
    runtime = runner.runtime
    if runtime.config.linkcheck != "on":
        return
    now = runner.clock.now()
    local = now.replace(tzinfo=UTC).astimezone(ZoneInfo(runtime.config.tz))
    if local.isoweekday() != WEEKDAY or local.hour < HOUR:
        return
    week = iso_week(local.date())
    if runner.memory.get(STATE) == week:
        return
    items = media_status.videos(runtime.catalog)
    with runner.session() as db:
        row = group.get_state(db, STATE)
        state = dict(row.value) if row is not None and isinstance(row.value, dict) else {}
        db.rollback()  # reads only: nothing is open while YouTube answers
    if state.get("week") == week and state.get("done"):
        runner.memory[STATE] = week
        return
    start = int(state.get("next", 0)) if state.get("week") == week else 0
    batch = items[start : start + BATCH]
    verdicts = linkcheck.check(batch) if batch else []
    done = start + len(batch) >= len(items)
    with runner.session() as db:
        media_status.apply(db, verdicts, now)
        value: dict[str, Any] = {"week": week, "next": start + len(batch), "done": done}
        group.put_state(db, STATE, value, now)
        db.commit()
    if done:
        runner.memory[STATE] = week
