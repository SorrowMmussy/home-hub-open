"""The weekly group summary: Sunday from 20:00, module time.

For each allowed group with ``weekly_summary``: the members who said yes to the summary, are
in that group (``getChatMember``, cached 10 minutes) and had at least one finished or logged
session that week (Monday to Sunday). With at least two of them, one message:
``Ann: 4 sessions, 2 PRs`` sorted by sessions, then name. Never weight, kcal or notes.
PRs are counted as the Hub's finish summary counts them. Posted once per
``weekly:<chat>:<ISO week>`` (``fitness_bot_posts``; also when too few took part, so it is decided
once). The message goes through the outbox. No database write is open while Telegram answers.
"""

from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from homehub_fitness.bot import texts
from homehub_fitness.bot.telegram import TelegramError
from homehub_fitness.engine.units import iso_week
from homehub_fitness.models import BotChat, BotPost, Member, Workout, WorkoutExercise, WorkoutSet
from homehub_fitness.services import group, workouts

if TYPE_CHECKING:
    from homehub_fitness.bot.runner import Runner

HOUR = 20  # Sunday 20:00
MIN_MEMBERS = 2


def key(chat_id: int, week: str) -> str:
    return f"weekly:{chat_id}:{week}"


def _logged(db: Session, w: Workout) -> bool:
    if w.status == "finished":
        return True
    q = (
        select(WorkoutSet.id)
        .join(WorkoutExercise, WorkoutExercise.id == WorkoutSet.workout_exercise_id)
        .where(WorkoutExercise.workout_id == w.id, WorkoutSet.done.is_(True))
    )
    return bool(db.scalar(select(exists(q))))


def stats(
    runner: "Runner", db: Session, sunday: date, now: datetime
) -> list[tuple[Member, int, int]]:
    """(member, sessions, PRs) of the opted-in active members with a session this week."""
    monday = sunday - timedelta(days=6)
    rows = db.scalars(
        select(Member)
        .where(Member.status == "active", Member.tg_user_id.is_not(None))
        .order_by(Member.id)
    )
    out = []
    for m in rows:
        if not (m.settings or {}).get("weekly_summary"):
            continue
        ctx = runner.runtime.ctx_for(db, m.id, today=sunday, now=lambda: now)
        week = db.scalars(
            select(Workout)
            .where(Workout.user_id == m.id, Workout.date >= monday, Workout.date <= sunday)
            .order_by(Workout.date, Workout.id)
        ).all()
        sessions = [w for w in week if _logged(db, w)]
        if sessions:
            prs = sum(len(workouts.summary(ctx, w)["prs"]) for w in sessions)
            out.append((m, len(sessions), prs))
    return out


def _in_chat(runner: "Runner", chat_id: int, tg_id: int) -> bool:
    limits = runner.bot.limits
    known = limits.in_chat(chat_id, tg_id)
    if known is None:
        try:
            known = runner.telegram.get_chat_member(chat_id, tg_id).in_chat
        except TelegramError:
            known = False
        limits.remember_in_chat(chat_id, tg_id, known)
    return known


def weekly(runner: "Runner") -> None:
    """A cycle job: due on Sunday from 20:00 until midnight, once per group and week."""
    now = runner.clock.now()
    local = now.replace(tzinfo=UTC).astimezone(ZoneInfo(runner.runtime.config.tz))
    if local.isoweekday() != 7 or local.hour < HOUR:
        return
    week = iso_week(local.date())
    if runner.memory.get("weekly") == week:
        return
    with runner.session() as db:
        chats = db.scalars(
            select(BotChat.chat_id).where(BotChat.allowed, BotChat.weekly_summary)
        ).all()
        due = [c for c in chats if db.get(BotPost, key(c, week)) is None]
        found = [
            (m.display_name, m.tg_user_id, n, prs)
            for m, n, prs in (stats(runner, db, local.date(), now) if due else [])
        ]
        db.rollback()  # reads only: nothing is open while Telegram answers
    posts: dict[int, str | None] = {}
    for chat in due:  # a network error leaves the week to the next cycle
        rows = [
            (name or "", n, prs) for name, tg, n, prs in found if tg and _in_chat(runner, chat, tg)
        ]
        rows.sort(key=lambda r: (-r[1], r[0].casefold()))
        posts[chat] = texts.weekly_summary(rows) if len(rows) >= MIN_MEMBERS else None
    with runner.session() as db:
        for chat, text in posts.items():
            if db.get(BotPost, key(chat, week)) is not None:
                continue
            db.add(BotPost(key=key(chat, week), at=now))
            if text is not None:
                group.enqueue(db, chat, "sendMessage", {"text": text, "parse_mode": "HTML"}, now)
        db.commit()
    runner.memory["weekly"] = week
    if any(posts.values()):
        runner.drain_outbox()
