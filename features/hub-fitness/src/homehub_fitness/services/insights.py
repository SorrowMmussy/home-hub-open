"""Analysis people read. No network, nothing sent here.

:func:`insights` (``GET /progress/insights``, the bot's ``/progress``) is built from **seven
statements whatever the history**: the member's programs, their day counts, the active
program's slots, then the sessions, their exercises and their sets, and the matched watch
activities. It never calls ``workouts.history`` per exercise. The pure parts are in
``engine/insights.py``.

:func:`recap` is one member's week (Monday to Sunday) as the Monday recap shows it, or None
when that week had no session and no weigh-in. :func:`session_minutes` is how long a session
took, for effort: the watch, else the Hub logger's own times, else the plan's estimate.

The bot's two jobs read who is due here (:func:`recap_due`, :func:`effort_due`); what was sent
or asked is a ``fitness_previews`` row (channels ``recap``, keyed by the recapped Monday, and
``effort``, keyed by the session's date), claimed and committed before any send, as the
evening preview does (``services/preview.claim`` and ``mark``).
"""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from homehub_fitness.catalog.model import TRACKED_GROUPS
from homehub_fitness.engine import insights as ins
from homehub_fitness.engine import program as prog
from homehub_fitness.engine import progression as pg
from homehub_fitness.engine import trend as tr
from homehub_fitness.engine.units import iso_week
from homehub_fitness.engine.volume import add_sets
from homehub_fitness.models import (
    DeviceActivity,
    Member,
    Notify,
    PreviewRow,
    Profile,
    Program,
    ProgramDay,
    ProgramSlot,
    Suggestion,
    Weight,
    Workout,
    WorkoutExercise,
    WorkoutSet,
)
from homehub_fitness.services import devices, notify, workouts
from homehub_fitness.services import preview as pv
from homehub_fitness.services.common import Ctx, level_word, num

WEEKS = (8, 12)  # what ``GET /progress/insights?weeks=`` takes
RECAP, EFFORT = "recap", "effort"  # fitness_previews channels (String(8))
RECAP_TIME = "08:00"  # Monday, the member's own clock
EFFORT_AFTER = timedelta(minutes=45)  # after the last log of the day
EFFORT_WITHIN = timedelta(hours=6)  # a later scan does not ask about an old session
LOGGER_MIN_S, LOGGER_MAX_S = 10 * 60, 180 * 60  # a Hub logger session's own times, if sane
WEIGHT_WORDS = {
    "on_pace": "on pace",
    "unsure": "too early to call",
    "slower": "slower than planned",
    "faster": "faster than planned",
    "gaining": "going up",
    "losing": "going down",
    "unknown": "not enough weigh-ins for a pace yet",
}


# --- loading -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Sess:
    """One session as the insights read it (columns only, no ORM object)."""

    id: int
    day: date
    kind: str
    status: str
    is_deload: bool
    started_at: datetime
    finished_at: datetime | None
    client_id: str
    rpe: int | None

    @property
    def finished_strength(self) -> bool:
        return self.kind == "strength" and self.status == "finished"


@dataclass(frozen=True)
class Data:
    sessions: list[Sess]
    exercises: list[tuple[int, int, str, int, int]]  # (we id, workout id, exercise id, sets, rest)
    sets: dict[int, list[pg.SetRec]]  # by we id, in set order
    watch_s: dict[int, int]  # workout id → the matched activity's duration
    spans: list[ins.Span]
    active: Program | None
    mains: list[str]


def _programs(ctx: Ctx) -> tuple[list[ins.Span], Program | None, list[str]]:
    """Three statements: the programs, their day counts, the active one's slots."""
    programs = list(
        ctx.db.scalars(
            select(Program).where(Program.user_id == ctx.user_id).order_by(Program.id)
        ).all()
    )
    if not programs:
        return [], None, []
    counts = dict(
        ctx.db.execute(
            select(ProgramDay.program_id, func.count(ProgramDay.id))
            .where(ProgramDay.program_id.in_([p.id for p in programs]))
            .group_by(ProgramDay.program_id)
        ).all()
    )
    actives = [p for p in programs if p.is_active]
    active = actives[-1] if actives else None  # as workouts.active_program: the newest
    spans = [
        ins.Span(
            id=p.id,
            starts_on=p.starts_on,
            ended_on=p.ended_on,
            days=int(counts.get(p.id, 0)),
            lifting_weekdays=tuple(workouts.lifting_weekdays(ctx, p)),
            active=p is active,
        )
        for p in programs
    ]
    mains: list[str] = []
    if active is not None:
        rows = ctx.db.execute(
            select(ProgramSlot.exercise_id, ProgramSlot.priority)
            .join(ProgramDay, ProgramDay.id == ProgramSlot.program_day_id)
            .where(ProgramDay.program_id == active.id)
            .order_by(ProgramDay.day_index, ProgramSlot.order)
        ).all()
        for exercise_id, priority in rows:
            if priority == 1 and exercise_id in ctx.catalog.exercises and exercise_id not in mains:
                mains.append(exercise_id)
    return spans, active, mains[: ins.MAIN_LIFTS]


def _load(ctx: Ctx, since: date) -> Data:
    """Seven statements in all, whatever the number of sessions: the sessions of every date
    (dates and answers only), and the exercises and sets of the range plus the main lifts'
    whole history (the trend word reads all of it, as the exercise page does)."""
    spans, active, mains = _programs(ctx)
    rows = ctx.db.execute(
        select(
            Workout.id, Workout.date, Workout.kind, Workout.status, Workout.is_deload,
            Workout.started_at, Workout.finished_at, Workout.client_id, Workout.rpe,
        )
        .where(Workout.user_id == ctx.user_id)
        .order_by(Workout.date, Workout.id)
    ).all()  # fmt: skip
    sessions = [Sess(*r) for r in rows]
    wanted = or_(Workout.date >= since, WorkoutExercise.exercise_id.in_(mains))
    exercises = [
        (int(a), int(b), str(c), int(d), int(e))
        for a, b, c, d, e in ctx.db.execute(
            select(
                WorkoutExercise.id, WorkoutExercise.workout_id, WorkoutExercise.exercise_id,
                WorkoutExercise.sets_planned, WorkoutExercise.rest_s,
            )
            .join(Workout, Workout.id == WorkoutExercise.workout_id)
            .where(Workout.user_id == ctx.user_id, wanted)
            .order_by(WorkoutExercise.id)
        ).all()
    ]  # fmt: skip
    sets: dict[int, list[pg.SetRec]] = defaultdict(list)
    for we_id, weight, reps, seconds, done, warmup in ctx.db.execute(
        select(
            WorkoutSet.workout_exercise_id, WorkoutSet.weight_kg, WorkoutSet.reps,
            WorkoutSet.seconds, WorkoutSet.done, WorkoutSet.is_warmup,
        )
        .join(WorkoutExercise, WorkoutExercise.id == WorkoutSet.workout_exercise_id)
        .join(Workout, Workout.id == WorkoutExercise.workout_id)
        .where(Workout.user_id == ctx.user_id, wanted)
        .order_by(WorkoutSet.workout_exercise_id, WorkoutSet.set_index, WorkoutSet.id)
    ).all():  # fmt: skip
        sets[int(we_id)].append(pg.SetRec(num(weight), reps, seconds, bool(done), bool(warmup)))
    watch: dict[int, int] = {}
    for workout_id, duration in ctx.db.execute(
        select(DeviceActivity.workout_id, DeviceActivity.duration_s)
        .where(DeviceActivity.user_id == ctx.user_id, DeviceActivity.workout_id.is_not(None))
        .order_by(DeviceActivity.id)
    ).all():
        if workout_id is not None:  # as devices.for_workout: the first one
            watch.setdefault(int(workout_id), int(duration))
    return Data(sessions, exercises, dict(sets), watch, spans, active, mains)


# --- minutes -----------------------------------------------------------------------------------


def minutes_of(
    s: Sess, member_id: int, watch_s: int | None, planned: Sequence[tuple[int, int]]
) -> tuple[int, str]:
    """(minutes, where from): ``watch`` (the matched activity's duration), else ``logger``
    (finished minus started, when that is 10 to 180 minutes and the session is not the bot's:
    a Telegram session starts at the first message, not at the gym), else ``estimate``
    (``program.est_minutes`` of its exercises, rounded to 5 as the plan shows it)."""
    if watch_s:
        return max(1, round(watch_s / 60)), "watch"
    if s.finished_at is not None and s.client_id != workouts.bot_session_id(member_id, s.day):
        span = (s.finished_at - s.started_at).total_seconds()
        if LOGGER_MIN_S <= span <= LOGGER_MAX_S:
            return round(span / 60), "logger"
    return prog.round_minutes(prog.est_minutes(list(planned))), "estimate"


def session_minutes(ctx: Ctx, w: Workout) -> tuple[int, str]:
    """:func:`minutes_of` for one session (three small statements)."""
    watch = ctx.db.scalar(
        select(DeviceActivity.duration_s)
        .where(DeviceActivity.user_id == ctx.user_id, DeviceActivity.workout_id == w.id)
        .order_by(DeviceActivity.id)
        .limit(1)
    )
    planned = [(we.sets_planned, we.rest_s) for we in workouts.workout_exercises(ctx, w)]
    s = Sess(
        w.id, w.date, w.kind, w.status, w.is_deload, w.started_at, w.finished_at, w.client_id,
        w.rpe,
    )  # fmt: skip
    return minutes_of(s, ctx.user_id, watch, planned)


# --- the numbers -------------------------------------------------------------------------------


def _monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _r(x: float | None, digits: int = 1) -> float | None:
    return round(x, digits) if x is not None else None


def _strength_out(ctx: Ctx, row: ins.Strength) -> dict[str, Any]:
    digits = 2 if row.unit == "kg" else 0
    c4, p4 = row.change(row.then_4w)
    c12, p12 = row.change(row.then_12w)
    return {
        "exercise_id": row.exercise_id,
        "name_en": ctx.catalog.exercises[row.exercise_id].name_en,
        "unit": row.unit,
        "now": _r(row.now, digits),
        "then_4w": _r(row.then_4w, digits),
        "then_12w": _r(row.then_12w, digits),
        "change_4w": _r(c4),
        "change_4w_pct": _r(p4),
        "change_12w": _r(c12),
        "change_12w_pct": _r(p12),
        "trend": row.trend,
        "sessions": row.sessions,
    }


def insights(ctx: Ctx, profile: Profile, weeks: int = 8) -> dict[str, Any]:
    """The four insight views (records stay in ``GET /progress``): the main
    lifts' strength, sets per muscle for the last ``weeks`` ISO weeks (the current one last),
    weeks as planned (the last 12), effort per week. Seven statements (``_load``)."""
    weeks = weeks if weeks in WEEKS else WEEKS[0]
    today = ctx.today
    this_monday = _monday(today)
    mondays = [this_monday - timedelta(weeks=weeks - 1 - i) for i in range(weeks)]
    data = _load(ctx, mondays[0])
    c = ctx.catalog
    by_id = {s.id: s for s in data.sessions}

    # strength: each main lift's history as workouts.history builds it
    hist: dict[str, list[pg.SessionRec]] = {x: [] for x in data.mains}
    for we_id, workout_id, exercise_id, _, _ in data.exercises:
        s = by_id[workout_id]
        if exercise_id in hist and s.status == "finished":
            sets = tuple(data.sets.get(we_id, ()))
            hist[exercise_id].append(pg.SessionRec(s.day, s.id, s.is_deload, sets))
    for rows in hist.values():
        rows.sort(key=lambda h: (h.day, h.workout_id))  # stable: a session's rows keep order
    strength = [
        _strength_out(ctx, ins.strength_trend(c.exercises[x], hist[x], today)) for x in data.mains
    ]

    # sets per muscle: done working sets of every session of the week (as GET /progress)
    week_of = {m: i for i, m in enumerate(mondays)}
    done: list[dict[str, float]] = [{} for _ in mondays]
    deload = [False] * weeks
    planned_by_workout: dict[int, list[tuple[int, int]]] = defaultdict(list)
    for we_id, workout_id, exercise_id, sets_planned, rest_s in data.exercises:
        s = by_id[workout_id]
        planned_by_workout[workout_id].append((sets_planned, rest_s))
        i = week_of.get(_monday(s.day))
        ex = c.exercises.get(exercise_id)
        if i is None or ex is None:
            continue
        n = sum(1 for x in data.sets.get(we_id, ()) if x.done and not x.is_warmup)
        if n:
            add_sets(done[i], ex, n)
    for s in data.sessions:
        i = week_of.get(_monday(s.day))
        if i is not None and s.is_deload:
            deload[i] = True
    usable = [ins.week_has_program(data.spans, m) and not deload[i] for i, m in enumerate(mondays)]
    band = c.muscles.bands[profile.experience]
    volume = ins.volume_weeks(done, TRACKED_GROUPS, band, usable)

    # weeks as planned
    finished = [s for s in data.sessions if s.finished_strength]
    planned_weeks = ins.weeks_as_planned(data.spans, [s.day for s in finished], today)

    # effort: RPE × minutes of the finished strength sessions, per week
    per_week: list[list[Sess]] = [[] for _ in mondays]
    for s in finished:
        i = week_of.get(_monday(s.day))
        if i is not None:
            per_week[i].append(s)
    loads: list[float | None] = []
    effort_rows = []
    for i, m in enumerate(mondays):
        rated = []
        for s in per_week[i]:
            if s.rpe is not None:
                minutes, _ = minutes_of(
                    s, ctx.user_id, data.watch_s.get(s.id), planned_by_workout.get(s.id, [])
                )
                rated.append((s.rpe, float(minutes)))
        load = ins.effort_load(rated, len(per_week[i]))
        loads.append(load)
        effort_rows.append(
            {
                "week": iso_week(m),
                "sessions": len(per_week[i]),
                "rated": len(rated),
                "load": round(load) if load is not None else None,
            }
        )
    last = weeks - 2  # the last full week
    word = ins.effort_word(loads[last], loads[:last])
    return {
        "weeks": weeks,
        "week": iso_week(today),
        "strength": strength,
        "volume": {
            "weeks": [iso_week(m) for m in mondays],
            "band": list(band),
            "groups": [
                {"id": v.group, "sets": list(v.sets), "avg_4w": v.avg, "word": v.word}
                for v in volume
            ],
        },
        "as_planned": {
            "weeks": len(planned_weeks),
            "as_planned": sum(1 for w in planned_weeks if w.as_planned),
            "items": [
                {"week": iso_week(w.monday), "planned": w.planned, "done": w.done}
                for w in planned_weeks
            ],
        },
        "effort": {
            "weeks": effort_rows,
            "last_week": (
                {
                    "week": iso_week(mondays[last]),
                    "word": word.word,
                    "text": word.text,
                    "ratio": word.ratio,
                }
                if word is not None
                else None
            ),
        },
    }


# --- the recap ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class Recap:
    """One member's week for the Monday recap (rendered by ``bot/render_insights.recap``).

    ``sessions``: finished or logged strength sessions of the week; ``planned``: what the
    program planned that week (None: no program); ``strength``, ``below``: rows of
    :func:`insights` (``below``: the groups whose 4-week average is under the band);
    ``as_planned``: (weeks as planned, weeks counted); ``effort``: that week's words;
    ``weight``: ``{trend_kg, status, text}`` when the member weighed in within 4 weeks;
    ``rest``: (average real rest, planned rest) in seconds from the week's matched watch
    activities; ``next``: the next session from the recap's day; ``level``: the level question
    (``{id, to, label, weeks}``) when a level suggestion waits and no recap asked it yet."""

    monday: date
    sessions: int
    planned: int | None
    records: int
    weighins: int
    strength: tuple[dict[str, Any], ...]
    below: tuple[dict[str, Any], ...]
    band: tuple[int, int]
    as_planned: tuple[int, int] | None
    effort: dict[str, Any] | None
    weight: dict[str, Any] | None
    rest: tuple[int, int] | None
    next: tuple[date, str] | None
    level: dict[str, Any] | None


def _week_sessions(ctx: Ctx, monday: date) -> list[Workout]:
    """The strength sessions of the week that are finished or have a done set."""
    sunday = monday + timedelta(days=6)
    rows = ctx.db.scalars(
        select(Workout)
        .where(
            Workout.user_id == ctx.user_id,
            Workout.kind == "strength",
            Workout.date >= monday,
            Workout.date <= sunday,
        )
        .order_by(Workout.date, Workout.id)
    ).all()
    logged = set(
        ctx.db.scalars(
            select(WorkoutExercise.workout_id)
            .join(WorkoutSet, WorkoutSet.workout_exercise_id == WorkoutExercise.id)
            .where(WorkoutExercise.workout_id.in_([w.id for w in rows]), WorkoutSet.done)
        ).all()
    )
    return [w for w in rows if w.status == "finished" or w.id in logged]


def _records(ctx: Ctx, w: Workout) -> int:
    """Records of one session as Progress lists them: one per exercise that set a best e1RM
    or a heaviest set (``progress.recent_records``), not one per kind."""
    prs = workouts.summary(ctx, w)["prs"]
    return len({p["exercise_id"] for p in prs if p["kind"] in ("e1rm", "weight")})


def _level_question(ctx: Ctx) -> dict[str, Any] | None:
    row = ctx.db.scalar(
        select(Suggestion)
        .where(
            Suggestion.user_id == ctx.user_id,
            Suggestion.kind == "level",
            Suggestion.status == "pending",
        )
        .order_by(Suggestion.id)
        .limit(1)
    )
    if row is None or (row.payload or {}).get("asked_on"):
        return None
    to = str(row.payload.get("to"))
    weeks = int(row.payload.get("training_weeks") or 0)
    return {"id": row.id, "to": to, "label": level_word(to), "weeks": weeks}


def recap(ctx: Ctx, profile: Profile, monday: date) -> Recap | None:
    """The week from ``monday`` (``ctx.today`` is the day the recap is made, normally the next
    Monday). None: no session and no weigh-in that week (the recap is silent). May commit (it
    closes a session left open for 12 hours and makes due suggestions), so the caller writes
    nothing before it."""
    from homehub_fitness.services import progress  # progress reads workouts; no cycle

    workouts.auto_close(ctx)
    sunday = monday + timedelta(days=6)
    week = _week_sessions(ctx, monday)
    weighins = int(
        ctx.db.scalar(
            select(func.count())
            .select_from(Weight)
            .where(Weight.user_id == ctx.user_id, Weight.date >= monday, Weight.date <= sunday)
        )
        or 0
    )
    if not week and not weighins:
        return None
    progress.refresh(ctx, profile)  # the level suggestion, when due, is made now
    data = insights(ctx, profile, 8)
    that = next((w for w in data["as_planned"]["items"] if w["week"] == iso_week(monday)), None)
    planned = int(that["planned"]) if that is not None else None
    records = sum(_records(ctx, w) for w in week if not w.is_deload)
    below = tuple(
        {"id": g["id"], "avg": g["avg_4w"]}
        for g in data["volume"]["groups"]
        if g["word"] == "below"
    )
    counted = data["as_planned"]["weeks"]
    effort = data["effort"]["last_week"]
    if effort is not None and effort["week"] != iso_week(monday):
        effort = None
    series, r, goal = progress._rate(ctx, profile)
    weight = None
    if r.count:
        status = tr.status(r.rate, goal, r.se)
        weight = {
            "trend_kg": round(series[-1][2], 1),
            "status": status,
            "text": WEIGHT_WORDS.get(status, status),
        }
    rests = []
    for w in week:
        act = devices.for_workout(ctx, w)
        if act and act.get("avg_rest_s") and act.get("planned_rest_s"):
            rests.append((int(act["avg_rest_s"]), int(act["planned_rest_s"])))
    rest = None
    if rests:
        rest = (
            round(sum(a for a, _ in rests) / len(rests)),
            round(sum(b for _, b in rests) / len(rests)),
        )
    program = workouts.active_program(ctx)
    found = workouts.next_session(ctx, program, ctx.today - timedelta(days=1)) if program else None
    return Recap(
        monday=monday,
        sessions=len(week),
        planned=planned,
        records=records,
        weighins=weighins,
        strength=tuple(data["strength"]),
        below=below,
        band=(int(data["volume"]["band"][0]), int(data["volume"]["band"][1])),
        as_planned=(int(data["as_planned"]["as_planned"]), counted) if counted else None,
        effort=effort,
        weight=weight,
        rest=rest,
        next=(found[0], found[1].name) if found else None,
        level=_level_question(ctx),
    )


def asked_level(db: Session, suggestion_id: int, monday: date) -> None:
    """The recap that carried the level question went out: no later recap asks it again.
    Flushes; the caller commits."""
    row = db.get(Suggestion, suggestion_id)
    if row is not None and row.status == "pending":
        row.payload = dict(row.payload or {}) | {"asked_on": monday.isoformat()}
        db.flush()


# --- who is due (the bot's jobs) ---------------------------------------------------------------


@dataclass(frozen=True)
class RecapDue:
    member_id: int
    monday: date  # the recapped week's Monday
    local_date: date  # the member's local today (a Monday)


@dataclass(frozen=True)
class EffortDue:
    member_id: int
    workout_id: int
    day: date  # the session's date: the key of the ``effort`` row


def _rows_of(db: Session, channel: str, keys: Sequence[tuple[int, date]]) -> dict[Any, Any]:
    if not keys:
        return {}
    return {
        (r.user_id, r.for_date): r
        for r in db.scalars(
            select(PreviewRow).where(
                PreviewRow.channel == channel,
                PreviewRow.user_id.in_(sorted({k[0] for k in keys})),
                PreviewRow.for_date.in_(sorted({k[1] for k in keys})),
            )
        )
    }


def _members(db: Session, switch: Any) -> list[tuple[int, Notify]]:
    rows = db.execute(
        select(Member.id, Notify)
        .join(Notify, Notify.user_id == Member.id)
        .where(
            Member.status == "active",
            Member.tg_user_id.is_not(None),
            Member.can_dm.is_(True),
            switch.is_(True),
        )
        .order_by(Member.id)
    ).all()
    return [(int(m), n) for m, n in rows]


def recap_due(db: Session, now: datetime, module_tz: str) -> list[RecapDue]:
    """Members whose recap of last week is due at ``now`` (naive UTC): the recap switched on,
    Monday from 08:00 to 23:30 on their own clock, no row yet for that week (or one to try
    again: a failure, or a claim over 10 minutes old; 3 attempts). Two queries."""
    timely = []
    for member_id, n in _members(db, Notify.recap):
        local = notify.local_now(n, now, module_tz)
        if local.isoweekday() == 1 and RECAP_TIME <= local.strftime("%H:%M") < notify.LAST_SEND:
            today = local.date()
            timely.append(RecapDue(member_id, today - timedelta(days=7), today))
    have = _rows_of(db, RECAP, [(d.member_id, d.monday) for d in timely])
    return [d for d in timely if pv._open(have.get((d.member_id, d.monday)), now)]


def effort_due(db: Session, now: datetime, module_tz: str) -> list[EffortDue]:
    """Members to ask "how hard was it?" now: the question switched on, a strength session
    with no answer whose last done set is 45 minutes to 6 hours old, before 23:30 on their own
    clock, not asked yet that day (once per training day). Three queries."""
    members = {
        member_id: n
        for member_id, n in _members(db, Notify.ask_effort)
        if notify.local_now(n, now, module_tz).strftime("%H:%M") < notify.LAST_SEND
    }
    if not members:
        return []
    rows = db.execute(
        select(Workout.user_id, Workout.id, Workout.date, func.max(WorkoutSet.done_at))
        .join(WorkoutExercise, WorkoutExercise.workout_id == Workout.id)
        .join(WorkoutSet, WorkoutSet.workout_exercise_id == WorkoutExercise.id)
        .where(
            Workout.user_id.in_(sorted(members)),
            Workout.kind == "strength",
            Workout.rpe.is_(None),
            Workout.date >= (now - EFFORT_WITHIN - timedelta(days=1)).date(),
            WorkoutSet.done.is_(True),
            WorkoutSet.done_at.is_not(None),
        )
        .group_by(Workout.id)
        .order_by(Workout.user_id, Workout.date, Workout.id)
    ).all()
    found: dict[tuple[int, date], EffortDue] = {}
    for member_id, workout_id, day, last in rows:
        if last is not None and now - EFFORT_WITHIN <= last <= now - EFFORT_AFTER:
            found.setdefault((member_id, day), EffortDue(member_id, workout_id, day))
    have = _rows_of(db, EFFORT, list(found))
    return [d for k, d in found.items() if pv._open(have.get(k), now)]
