"""Tomorrow's workout as data, and the record of what was sent.

:func:`build` turns ``workouts.plan_for_date`` into a :class:`Preview` (the same sets, reps,
target weights and rests the Hub shows for that date), adds which exercises the member has
never finished a set of (``known``: they get a picture card) and each exercise's media. Only a
``planned`` day is a preview; anything else is a :class:`Skip` with its reason. The bot renders
it as Telegram text (``bot/render_preview.py``); ``GET /workouts/preview`` gives it as JSON.

``fitness_previews`` says what was sent or decided, once per member, day and channel:

- :func:`due`: who is due now. A member with the preview on, at or after their own time and
  before 23:30 on their own clock, for their local tomorrow, with no row yet (or one that
  failed, or was claimed over 10 minutes ago: a crash in between; 3 attempts in all).
- :func:`claim`: the row as ``claimed``, written and committed by the caller **before** any
  send. :func:`mark`: ``sent`` (with the Telegram message ids), ``failed`` or ``skipped``.

A rest day is decided once: its ``skipped`` row keeps the next scans from building it again.
Nothing here sends, and nothing holds a message body.
"""

from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from homehub_fitness.catalog.model import Catalog
from homehub_fitness.models import (
    Email,
    Member,
    Notify,
    PreviewRow,
    Profile,
    Workout,
    WorkoutExercise,
    WorkoutSet,
)
from homehub_fitness.services import catalog as catalog_svc
from homehub_fitness.services import (
    devices,
    emails,
    group,
    media_status,
    notify,
    prices_import,
    workouts,
)
from homehub_fitness.services.common import Ctx, level_word

TELEGRAM, EMAIL, NOW = "telegram", "email", "now"  # channels; ``now`` = "show it now"
CLAIMED, SENT, FAILED, SKIPPED = "claimed", "sent", "failed", "skipped"
MAX_ATTEMPTS = 3
RETRY_AFTER = timedelta(minutes=10)
# plan_for_date's states that are no preview, and the reason kept for each
SKIP_REASON = {
    "rest": "rest",
    "cardio": "rest",
    "none": "no_program",
    "in_progress": "started",
    "done": "started",
}


@dataclass(frozen=True)
class PreviewExercise:
    slot_id: int
    exercise_id: str
    name_en: str
    name_lt: str
    sets: int
    rep_lo: int
    rep_hi: int
    rest_s: int
    measure: str  # reps | seconds
    load: str  # external | bodyweight | assisted (the catalog's)
    target_weight_kg: float | None
    target_reps: tuple[int, ...]
    delta_kg: float | None  # the target against last time's load
    suggestion: dict[str, Any] | None  # {kind, text}
    last: dict[str, Any] | None  # {date, sets}
    known: bool  # the member has finished a set of it before
    media: dict[str, Any] | None  # services/catalog.media_of: image, steps, video


@dataclass(frozen=True)
class Preview:
    for_date: date
    name: str
    est_min: int
    experience: str  # new | some | experienced
    is_deload: bool
    exercises: tuple[PreviewExercise, ...]
    # the recovery sentence of the session's own day (``devices.recovery``): only
    # when that night is known, so an evening preview of tomorrow never has one
    recovery: str | None = None


@dataclass(frozen=True)
class Skip:
    """No preview for that date. ``next``: the next session's date and name, if any."""

    reason: str
    next: tuple[date, str] | None = None


@dataclass(frozen=True)
class Due:
    member_id: int
    for_date: date  # the member's local tomorrow
    local_date: date  # the member's local today
    channel: str = TELEGRAM


# --- building -------------------------------------------------------------------------------


def known_ids(ctx: Ctx, exercise_ids: Sequence[str]) -> set[str]:
    """Which of these exercises this member has ever finished a set of (one query)."""
    if not exercise_ids:
        return set()
    q = (
        select(WorkoutExercise.exercise_id)
        .join(Workout, Workout.id == WorkoutExercise.workout_id)
        .join(WorkoutSet, WorkoutSet.workout_exercise_id == WorkoutExercise.id)
        .where(
            Workout.user_id == ctx.user_id,
            WorkoutSet.done.is_(True),
            WorkoutExercise.exercise_id.in_(list(exercise_ids)),
        )
        .distinct()
    )
    return set(ctx.db.scalars(q))


def build(ctx: Ctx, profile: Profile, for_date: date) -> Preview | Skip:
    """The session of ``for_date`` as a preview, or why there is none. May commit (the plan
    closes a session left open for 12 hours), so the caller writes nothing before it."""
    plan = workouts.plan_for_date(ctx, profile, for_date)
    nxt = plan.get("next")
    upcoming = (date.fromisoformat(nxt["date"]), str(nxt["name"])) if nxt else None
    if plan["state"] != "planned":
        return Skip(SKIP_REASON.get(str(plan["state"]), "rest"), upcoming)
    day = plan["day"]
    rows = list(day["exercises"])
    if not rows:
        return Skip("rest", upcoming)
    c = ctx.catalog
    known = known_ids(ctx, [r["exercise_id"] for r in rows])
    dead = media_status.dead_ids(ctx.db, c)
    exercises = tuple(_exercise(c, r, known, dead) for r in rows)
    return Preview(
        for_date=for_date,
        name=str(day["name"]),
        est_min=int(day["est_min"]),
        # the level the session was built for: the program's, not a newer one in the profile
        # (after /level the header said Advanced over an Intermediate session)
        experience=str(plan.get("experience") or profile.experience),
        is_deload=bool(plan["is_deload"]),
        exercises=exercises,
        recovery=devices.recovery(ctx, for_date),
    )


def _exercise(c: Catalog, r: dict[str, Any], known: set[str], dead: set[str]) -> PreviewExercise:
    x = c.exercises[r["exercise_id"]]
    return PreviewExercise(
        slot_id=int(r["slot_id"]),
        exercise_id=x.id,
        name_en=x.name_en,
        name_lt=x.name_lt,
        sets=int(r["sets"]),
        rep_lo=int(r["rep_lo"]),
        rep_hi=int(r["rep_hi"]),
        rest_s=int(r["rest_s"]),
        measure=str(r["measure"]),
        load=x.load,
        target_weight_kg=r["target_weight_kg"],
        target_reps=tuple(r["target_reps"]),
        delta_kg=r["delta_kg"],
        suggestion=r["suggestion"],
        last=r["last"],
        known=x.id in known,
        media=catalog_svc.media_of(c, x.id, x.id in dead),
    )


def to_json(built: Preview | Skip, for_date: date) -> dict[str, Any]:
    """``GET /workouts/preview``: the preview, or ``{state: "skipped", reason, next}``."""
    if isinstance(built, Skip):
        nxt = built.next
        return {
            "state": "skipped",
            "for_date": for_date.isoformat(),
            "reason": built.reason,
            "next": {"date": nxt[0].isoformat(), "name": nxt[1]} if nxt else None,
        }
    exercises = [asdict(e) | {"target_reps": list(e.target_reps)} for e in built.exercises]
    return {
        "state": "planned",
        "for_date": built.for_date.isoformat(),
        "day": {"name": built.name, "est_min": built.est_min, "exercises": exercises},
        "is_deload": built.is_deload,
        "experience": built.experience,
        "experience_label": level_word(built.experience),
        "recovery": built.recovery,
    }


def session_slots(ctx: Ctx, for_date: date) -> list[tuple[int, str]]:
    """(slot id, exercise id) of the program day scheduled on ``for_date``, in order, whether
    or not that session was started since (the buttons of a preview work at the gym too).
    Empty: no program, or no training that day."""
    program = workouts.active_program(ctx)
    if program is None:
        return []
    day = workouts.scheduled_day(ctx, program, for_date)
    if day is None:
        return []
    return [
        (s.id, s.exercise_id)
        for s in workouts.day_slots(ctx, day)
        if s.exercise_id in ctx.catalog.exercises
    ]


# --- who is due -----------------------------------------------------------------------------


def due(db: Session, now: datetime, module_tz: str, channel: str = TELEGRAM) -> list[Due]:
    """Members whose preview on ``channel`` (``telegram``, or ``email``: only with a
    proved address) is due at ``now`` (naive UTC), by member id. Two queries whatever the
    number of members; no session is built here."""
    modes = notify.EMAIL_MODES if channel == EMAIL else notify.TELEGRAM_MODES
    q = (
        select(Member.id, Notify)
        .join(Notify, Notify.user_id == Member.id)
        .where(
            Member.status == "active",
            Member.tg_user_id.is_not(None),
            Notify.preview.in_(sorted(modes)),
        )
        .order_by(Member.id)
    )
    if channel == EMAIL:
        q = q.join(Email, Email.user_id == Member.id).where(Email.state == "active")
    rows = db.execute(q).all()
    timely: list[Due] = []
    for member_id, n in rows:
        local = notify.local_now(n, now, module_tz)
        if n.preview_time <= local.strftime("%H:%M") < notify.LAST_SEND:
            timely.append(Due(member_id, local.date() + timedelta(days=1), local.date(), channel))
    if not timely:
        return []
    have = {
        (r.user_id, r.for_date): r
        for r in db.scalars(
            select(PreviewRow).where(
                PreviewRow.channel == channel,
                PreviewRow.user_id.in_([d.member_id for d in timely]),
                PreviewRow.for_date.in_(sorted({d.for_date for d in timely})),
            )
        )
    }
    return [d for d in timely if _open(have.get((d.member_id, d.for_date)), now)]


def _open(row: PreviewRow | None, now: datetime) -> bool:
    """May this (member, date) be tried now? Not once it is sent or skipped; a failed row, or
    a claimed one (a crash before the mark), again after 10 minutes, 3 attempts in all."""
    if row is None:
        return True
    if row.state not in (FAILED, CLAIMED) or row.attempts >= MAX_ATTEMPTS:
        return False
    return now - row.claimed_at >= RETRY_AFTER


def claim(
    db: Session, member_id: int, for_date: date, channel: str, now: datetime, *, redo: bool = False
) -> int | None:
    """Write the row as ``claimed`` (one more attempt) and give its id; the caller commits
    before it sends. None: it is sent or decided already (``redo`` claims it anyway: the member
    asked to see it again), or someone else just claimed it."""
    row = db.scalar(
        select(PreviewRow).where(
            PreviewRow.user_id == member_id,
            PreviewRow.for_date == for_date,
            PreviewRow.channel == channel,
        )
    )
    if row is None:
        row = PreviewRow(
            user_id=member_id, for_date=for_date, channel=channel, state=CLAIMED, attempts=0,
            claimed_at=now,
        )  # fmt: skip
        db.add(row)
    elif not redo and not _open(row, now):
        return None
    row.state, row.reason, row.claimed_at = CLAIMED, None, now
    row.attempts = (row.attempts or 0) + 1
    try:
        db.flush()
    except IntegrityError:  # the unique key: another writer was first
        db.rollback()
        return None
    return row.id


def mark(
    db: Session,
    preview_id: int,
    state: str,
    now: datetime,
    *,
    reason: str | None = None,
    message_ids: dict[str, Any] | None = None,
) -> None:
    """The outcome of a claimed row. The caller commits."""
    row = db.get(PreviewRow, preview_id)
    if row is None:
        return
    row.state, row.reason = state, reason[:24] if reason else None
    if state == SENT:
        row.sent_at, row.message_ids = now, message_ids
    db.flush()


def shown(db: Session, member_id: int, since: date) -> list[PreviewRow]:
    """The member's sent previews for ``since`` or later whose summary message is known: what
    a swap edits in place."""
    rows = db.scalars(
        select(PreviewRow)
        .where(
            PreviewRow.user_id == member_id,
            PreviewRow.state == SENT,
            PreviewRow.for_date >= since,
            PreviewRow.channel.in_((TELEGRAM, NOW)),
        )
        .order_by(PreviewRow.for_date, PreviewRow.id)
    ).all()
    return [r for r in rows if isinstance((r.message_ids or {}).get("summary"), int)]


# --- what a monitoring agent may read -------------------------------------------------------


def day_start(now: datetime, module_tz: str) -> datetime:
    """Midnight of the module's day of ``now``, as naive UTC (what "today" counts from)."""
    local = now.replace(tzinfo=UTC).astimezone(ZoneInfo(module_tz))
    midnight = local.replace(hour=0, minute=0, second=0, microsecond=0)
    return midnight.astimezone(UTC).replace(tzinfo=None)


def mails_today(db: Session, now: datetime, module_tz: str, today: date) -> int:
    """Mails the bot sent today (the module's day): previews by email and code mails. The
    process cap (``HUB_FITNESS_MAIL_DAILY_CAP``) counts these."""
    previews = db.scalar(
        select(func.count())
        .select_from(PreviewRow)
        .where(
            PreviewRow.channel == EMAIL,
            PreviewRow.state == SENT,
            PreviewRow.sent_at >= day_start(now, module_tz),
        )
    )
    codes = sum(emails.code_mails(db, today).values())  # the audit rows
    return int(previews or 0) + codes


def outbound(db: Session, catalog: Catalog, module_tz: str, now: datetime) -> dict[str, Any]:
    """``GET /agent/outbound``: the bot's switches as it last wrote them
    (``fitness_bot_state["outbound"]``; null: the bot never ran with this code) and today's
    counts from the tables. Counts and states only."""
    state = group.get_state(db, "outbound")
    modes = state.value if state is not None and isinstance(state.value, dict) else {}

    def fact(part: str, name: str = "mode") -> Any:
        value = modes.get(part)
        return value.get(name) if isinstance(value, dict) else None

    start = day_start(now, module_tz)
    today = now.replace(tzinfo=UTC).astimezone(ZoneInfo(module_tz)).date()
    scheduled = PreviewRow.channel.in_((TELEGRAM, EMAIL))

    def count(*where: Any) -> int:
        return int(db.scalar(select(func.count()).select_from(PreviewRow).where(*where)) or 0)

    media = media_status.summary(db, catalog)
    return {
        "preview": {
            "mode": fact("preview"),
            "sent_today": count(scheduled, PreviewRow.state == SENT, PreviewRow.sent_at >= start),
            "failed_today": count(
                scheduled, PreviewRow.state == FAILED, PreviewRow.claimed_at >= start
            ),
        },
        "linkcheck": {
            "mode": fact("linkcheck"),
            "checked_at": media["checked_at"],
            "dead": len(media["dead"]),
        },
        "mail": {
            "mode": fact("mail"),
            "state": fact("mail", "state"),
            "sent_today": mails_today(db, now, module_tz, today),
            "bounced": emails.stopped_count(db),
        },
        # the owner's Garmin key (``key_expired`` when Garmin refused it)
        "garmin": {
            "mode": fact("garmin"),
            "state": fact("garmin", "state"),
            "last_pull_at": fact("garmin", "last_pull_at"),
        },
        # the weekly Maxima prices (``blocked``, ``few``: a bad
        # week; ``saved_on`` and ``prices`` from the table)
        "prices": {
            "mode": fact("prices"),
            "state": fact("prices", "state"),
            "last_run_on": fact("prices", "last_run_on"),
            **prices_import.last(db, prices_import.BARBORA),
        },
    }
