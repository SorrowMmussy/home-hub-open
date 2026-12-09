"""Synthetic demo data for UI work and screenshots (``python -m homehub_fitness seed-demo``).

Everything here is made up: an invented example user (born 1990, 182 cm, 86 kg, losing
0.5 % a week), 35 days of weigh-ins drifting down 0.2 kg a week (so the kcal suggestion is
due), four weeks of sessions in which back squat and bench press stall (so the deload
suggestion is due), meal plans for the past weeks with most meals logged, and this week's
plan with today's breakfast eaten.
"""

from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

from homehub_fitness.catalog.model import Catalog
from homehub_fitness.config import FitnessConfig
from homehub_fitness.engine.units import iso_week
from homehub_fitness.schemas import LogIn, ProfileIn, SetIn, WorkoutIn
from homehub_fitness.services import plans, today, workouts
from homehub_fitness.services import profile as profile_svc
from homehub_fitness.services.common import Ctx, FitnessError, get_profile
from homehub_fitness.services.progress import put_weight

EXAMPLE_PROFILE: dict[str, Any] = {
    "sex": "m",
    "birth_year": 1990,
    "height_cm": 182,
    "weight_kg": 86,
    "activity": "moderate",
    "goal": "lose",
    "pace": "steady",
    "training_days": 4,
    "training_weekdays": [1, 3, 5, 6],
    "session_min": 60,
    "experience": "some",
    "equipment": ["gym"],
    "diet": "omnivore",
    "exclude_groups": [],
    "exclude_ingredients": [],
    "max_cook_min": 30,
    "meals_per_day": 4,
    "weekly_budget_eur": 55,
    "shops": ["lidl", "maxima", "rimi"],
}
STALLED = {"back-squat": 80.0, "bench-press": 70.0}
WEEKS_BACK = 4


def _ctx(db: Session, user_id: int, catalog: Catalog, day: date, hour: int = 18) -> Ctx:
    moment = datetime(day.year, day.month, day.day, hour)
    return Ctx(db, user_id, catalog, day, FitnessConfig.from_env(), lambda: moment)


def seed_demo(
    db: Session, user_id: int, catalog: Catalog, today_: date, log: Callable[[str], None] = print
) -> dict[str, int]:
    """Fill one user's fitness data. Refuses when the user already has a profile."""
    start = today_ - timedelta(days=today_.weekday()) - timedelta(weeks=WEEKS_BACK)
    if get_profile(_ctx(db, user_id, catalog, start)) is not None:
        raise ValueError("this user already has a fitness profile; seed-demo needs a fresh one")
    profile_svc.setup(_ctx(db, user_id, catalog, start, 7), ProfileIn(**EXAMPLE_PROFILE))
    log(f"profile and program from {start}")
    counts = {"plans": 1, "logs": 0, "weights": 0, "sessions": 0}
    for i in range(35):
        d = today_ - timedelta(days=35 - i)
        put_weight(_ctx(db, user_id, catalog, d, 7), d, round(87.0 - 0.2 / 7 * i, 1))
        counts["weights"] += 1
    day = start
    while day <= today_:
        ctx = _ctx(db, user_id, catalog, day, 7)
        if day.weekday() == 0 and day != start:
            profile = get_profile(ctx)
            if profile is not None:
                plans.generate(ctx, profile, iso_week(day))
                counts["plans"] += 1
        if day < today_:
            counts["logs"] += _log_day(ctx, day, eat_all=(day.day % 5 != 0))
            counts["sessions"] += _train(db, user_id, catalog, day)
        day += timedelta(days=1)
    today_ctx = _ctx(db, user_id, catalog, today_, 7)
    today.put_log(today_ctx, today_, "breakfast", LogIn(status="eaten", client_id="demo-today",
                                                         client_ts=1))  # fmt: skip
    counts["logs"] += 1
    log(" · ".join(f"{k} {v}" for k, v in counts.items()))
    return counts


def _log_day(ctx: Ctx, day: date, eat_all: bool) -> int:
    n = 0
    for slot in ("breakfast", "lunch", "snack", "dinner"):
        status = "eaten" if eat_all or slot != "snack" else "skipped"
        body = LogIn(status=status, client_id=f"demo-{day}-{slot}", client_ts=1)
        try:
            today.put_log(ctx, day, slot, body)
            n += 1
        except FitnessError:  # a slot without a plan entry is simply not logged
            ctx.db.rollback()
    return n


def _train(db: Session, user_id: int, catalog: Catalog, day: date) -> int:
    ctx = _ctx(db, user_id, catalog, day, 18)
    program = workouts.active_program(ctx)
    if program is None or workouts.scheduled_day(ctx, program, day) is None:
        return 0
    profile = get_profile(ctx)
    if profile is None:
        return 0
    w, _ = workouts.create_workout(ctx, profile, WorkoutIn(date=day, client_id=f"demo-w-{day}"))
    for we in workouts.workout_exercises(ctx, w):
        ex = catalog.exercises[we.exercise_id]
        for i in range(we.sets_planned):
            weight: float | None
            if ex.load != "external" or ex.measure == "seconds":
                weight = None
            elif ex.id in STALLED:
                weight = STALLED[ex.id]
            else:
                weight = float(we.target_weight_kg or 20.0)
            reps = None if ex.measure == "seconds" else (6 if ex.id in STALLED else we.rep_hi)
            seconds = 45 if ex.measure == "seconds" else None
            body = SetIn(
                workout_exercise_id=we.id, set_index=i, weight_kg=weight, reps=reps,
                seconds=seconds, done=True, client_ts=1,
            )  # fmt: skip
            workouts.put_set(ctx, w.id, f"demo-{w.id}-{we.id}-{i}", body, edit=False)
    later = _ctx(db, user_id, catalog, day, 19)
    workouts.finish(later, w.id, None)
    return 1
