"""Weights, progress, adherence, records and suggestions."""

from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select

from homehub_fitness.engine import insights as ins
from homehub_fitness.engine import progression as pg
from homehub_fitness.engine import trend as tr
from homehub_fitness.engine.targets import compute_targets, goal_rate, macros
from homehub_fitness.engine.units import iso_week, parse_week
from homehub_fitness.engine.volume import add_sets
from homehub_fitness.models import (
    MealEntry,
    MealPlan,
    Profile,
    Program,
    Suggestion,
    Target,
    Weight,
    Workout,
    WorkoutExercise,
    WorkoutSet,
)
from homehub_fitness.services import plandata as pd
from homehub_fitness.services import workouts as wk
from homehub_fitness.services.common import (
    Ctx,
    current_target,
    current_weight,
    fail,
    level_word,
    not_found,
    require_profile,
    target_dict,
    weights_series,
)

RANGES = {"4w": 28, "12w": 84, "6m": 182, "1y": 365}
SNOOZE_DAYS = 7
LEVEL_SNOOZE_DAYS = 28  # "Not now" to the level question
MIN_DAYS_SINCE_CHANGE = 28  # the 4-week rate window must lie after the change
MIN_LOGGED_SHARE = 0.7


# --- weights -----------------------------------------------------------------------------------


def _rate(ctx: Ctx, profile: Profile) -> tuple[list[tuple[date, float, float]], tr.Rate, float]:
    series = [s for s in weights_series(ctx) if s[0] <= ctx.today]
    r = tr.rate(series, ctx.today)
    kg = series[-1][2] if series else float(profile.weight_kg)
    return series, r, goal_rate(profile.goal, profile.pace, kg)


def list_weights(ctx: Ctx, start: date | None, end: date | None) -> dict[str, Any]:
    profile = require_profile(ctx)
    series, r, goal = _rate(ctx, profile)
    items = [
        {"date": d.isoformat(), "kg": round(w, 2), "trend_kg": round(t, 2)}
        for d, w, t in series
        if (start is None or d >= start) and (end is None or d <= end)
    ]
    return {
        "items": items,
        "rate_kg_week": round(r.rate, 2) if r.rate is not None else None,
        "goal_rate_kg_week": round(goal, 2),
        "status": tr.status(r.rate, goal, r.se),
    }


def put_weight(ctx: Ctx, day: date, kg: float) -> dict[str, Any]:
    profile = require_profile(ctx)
    if day > ctx.today:
        fail(400, "not_allowed", "Weigh-ins can't be in the future")
    row = ctx.db.scalar(select(Weight).where(Weight.user_id == ctx.user_id, Weight.date == day))
    if row is None:
        row = Weight(user_id=ctx.user_id, date=day, created_at=ctx.now())
        ctx.db.add(row)
    row.kg = round(kg, 2)  # type: ignore[assignment]
    row.updated_at = ctx.now()
    ctx.db.commit()
    series, r, _ = _rate(ctx, profile)
    trend = next((t for d, _, t in series if d == day), None)
    return {
        "date": day.isoformat(),
        "kg": round(kg, 2),
        "trend_kg": round(trend, 2) if trend is not None else None,
        "rate_kg_week": round(r.rate, 2) if r.rate is not None else None,
    }


def weight_on(ctx: Ctx, day: date) -> Weight | None:
    return ctx.db.scalar(select(Weight).where(Weight.user_id == ctx.user_id, Weight.date == day))


def restore_weight(ctx: Ctx, day: date, written: Decimal, before: Decimal | None) -> bool:
    """Undo of a bot weigh-in: back to ``before`` (None: no weigh-in that day), but only while
    the day still holds what the bot wrote (a later change in the Hub wins). Flushes."""
    row = weight_on(ctx, day)
    if row is None or Decimal(row.kg) != written:
        return False
    if before is None:
        ctx.db.delete(row)
    else:
        row.kg = before
        row.updated_at = ctx.now()
    ctx.db.flush()
    return True


def delete_weight(ctx: Ctx, day: date) -> None:
    require_profile(ctx)
    row = ctx.db.scalar(select(Weight).where(Weight.user_id == ctx.user_id, Weight.date == day))
    if row is None:
        not_found("weigh-in")
    ctx.db.delete(row)
    ctx.db.commit()


# --- adherence ---------------------------------------------------------------------------------


def planned_slots(ctx: Ctx, start: date, end: date) -> list[tuple[date, str]]:
    """Slots of the current plans between two dates (the plans the user followed)."""
    rows = ctx.db.execute(
        select(MealEntry.date, MealEntry.slot)
        .join(MealPlan, MealPlan.id == MealEntry.plan_id)
        .where(
            MealPlan.user_id == ctx.user_id,
            MealPlan.is_current,
            MealEntry.date >= start,
            MealEntry.date <= end,
        )
    ).all()
    return [(d, s) for d, s in rows]


def logged_share(ctx: Ctx, days: int = 14) -> tuple[float, int, int]:
    end = ctx.today - timedelta(days=1)
    start = ctx.today - timedelta(days=days)
    slots = planned_slots(ctx, start, end)
    logs = pd.slot_logs(pd.logs_between(ctx, start, end))
    done = sum(1 for k in slots if k in logs and logs[k].status in ("eaten", "other"))
    return (done / len(slots) if slots else 0.0), done, len(slots)


def adherence(ctx: Ctx, profile: Profile, end: date) -> dict[str, Any]:
    start = end - timedelta(days=6)
    slots = planned_slots(ctx, start, end)
    all_logs = pd.logs_between(ctx, start, end)
    logs = pd.slot_logs(all_logs)
    eaten = sum(1 for k in slots if k in logs and logs[k].status == "eaten")
    target = current_target(ctx)
    per_day: dict[date, list[float]] = {}
    for lg in all_logs:
        if lg.status == "skipped":
            per_day.setdefault(lg.date, [0.0, 0.0])
            continue
        v = per_day.setdefault(lg.date, [0.0, 0.0])
        v[0] += lg.kcal
        v[1] += lg.protein_g
    protein_days = (
        sum(1 for v in per_day.values() if v[1] >= 0.9 * target.protein_g) if target else 0
    )
    program = wk.active_program(ctx)
    planned_workouts = 0
    done_workouts = 0
    if program is not None:
        for i in range(7):
            d = start + timedelta(days=i)
            if wk.scheduled_day(ctx, program, d) is not None:
                planned_workouts += 1
    done_workouts = len(
        ctx.db.scalars(
            select(Workout.id).where(
                Workout.user_id == ctx.user_id,
                Workout.status == "finished",
                Workout.kind == "strength",
                Workout.date >= start,
                Workout.date <= end,
            )
        ).all()
    )
    logged_days = [v[0] for v in per_day.values()]
    return {
        "meals_eaten": eaten,
        "meals_planned": len(slots),
        "protein_days": protein_days,
        "days": 7,
        "workouts_done": done_workouts,
        "workouts_planned": planned_workouts,
        "avg_kcal": round(sum(logged_days) / len(logged_days)) if logged_days else None,
    }


# --- volume ------------------------------------------------------------------------------------


def volume(ctx: Ctx, profile: Profile) -> dict[str, Any]:
    week = iso_week(ctx.today)
    monday = parse_week(week)
    sunday = monday + timedelta(days=6)
    done: dict[str, float] = {}
    rows = ctx.db.execute(
        select(WorkoutExercise.exercise_id, WorkoutSet.id)
        .join(Workout, Workout.id == WorkoutExercise.workout_id)
        .join(WorkoutSet, WorkoutSet.workout_exercise_id == WorkoutExercise.id)
        .where(
            Workout.user_id == ctx.user_id,
            Workout.date >= monday,
            Workout.date <= sunday,
            WorkoutSet.done,
            WorkoutSet.is_warmup.is_(False),
        )
    ).all()
    for ex_id, _ in rows:
        ex = ctx.catalog.exercises.get(ex_id)
        if ex is not None:
            add_sets(done, ex, 1)
    planned: dict[str, float] = {}
    program = wk.active_program(ctx)
    if program is not None:
        for i in range(7):
            d = monday + timedelta(days=i)
            if d < ctx.today:
                continue
            day = wk.scheduled_day(ctx, program, d)
            if day is None or wk.workout_on(ctx, d) is not None:
                continue
            for s in wk.day_slots(ctx, day):
                ex = ctx.catalog.exercises.get(s.exercise_id)
                if ex is not None:
                    add_sets(planned, ex, s.sets)
    lo, hi = ctx.catalog.muscles.bands[profile.experience]
    from homehub_fitness.catalog.model import TRACKED_GROUPS

    return {
        "week": week,
        "groups": [
            {
                "id": g,
                "done": round(done.get(g, 0.0), 1),
                "planned_rest": round(planned.get(g, 0.0), 1),
                "band": [lo, hi],
            }
            for g in TRACKED_GROUPS
        ],
    }


# --- records -----------------------------------------------------------------------------------


def recent_records(ctx: Ctx, limit: int = 5) -> list[dict[str, Any]]:
    rows = ctx.db.execute(
        select(Workout, WorkoutExercise)
        .join(WorkoutExercise, WorkoutExercise.workout_id == Workout.id)
        .where(Workout.user_id == ctx.user_id, Workout.status == "finished")
        .order_by(Workout.date, Workout.id)
    ).all()
    seen: dict[str, list[pg.SessionRec]] = {}
    out: list[dict[str, Any]] = []
    for w, we in rows:
        sets = tuple(wk.set_rec(s) for s in wk.exercise_sets(ctx, we.id))
        earlier = seen.setdefault(we.exercise_id, [])
        if not w.is_deload:
            best: tuple[float, pg.SetRec, str] | None = None
            for s in sets:
                cat = ctx.catalog.exercises.get(we.exercise_id)
                kinds = pg.set_prs(earlier, s, cat.load if cat else "external")
                if "e1rm" in kinds or "weight" in kinds:
                    value = pg.e1rm(s.weight_kg, s.reps) or float(s.weight_kg or 0)
                    kind = "e1rm" if "e1rm" in kinds else "weight"
                    if best is None or value > best[0]:
                        best = (value, s, kind)
            if best is not None:  # one record per exercise and session: its best set
                ex = ctx.catalog.exercises.get(we.exercise_id)
                out.append(
                    {
                        "date": w.date.isoformat(),
                        "exercise_id": we.exercise_id,
                        "name_en": ex.name_en if ex else we.exercise_id,
                        "kind": best[2],
                        "set": {"weight_kg": best[1].weight_kg, "reps": best[1].reps},
                        "e1rm": round(pg.e1rm(best[1].weight_kg, best[1].reps) or 0, 2),
                    }
                )
        earlier.append(pg.SessionRec(w.date, w.id, w.is_deload, sets))
    out.reverse()
    return out[:limit]


# --- progress ----------------------------------------------------------------------------------


def progress(ctx: Ctx, range_: str) -> dict[str, Any]:
    profile = require_profile(ctx)
    days = RANGES.get(range_, 84)
    series, r, goal = _rate(ctx, profile)
    start = ctx.today - timedelta(days=days)
    items = [
        {"date": d.isoformat(), "kg": round(w, 2), "trend_kg": round(t, 2)}
        for d, w, t in series
        if d >= start
    ]
    last_week = adherence(ctx, profile, ctx.today - timedelta(days=8))
    now = adherence(ctx, profile, ctx.today - timedelta(days=1))
    now["vs_last_week"] = now["meals_eaten"] - last_week["meals_eaten"]
    return {
        "range": range_,
        "weight": {
            "items": items,
            "trend": round(series[-1][2], 2) if series else None,
            "last_kg": round(series[-1][1], 2) if series else None,
            "rate_kg_week": round(r.rate, 2) if r.rate is not None else None,
            "goal_rate_kg_week": round(goal, 2),
            "status": tr.status(r.rate, goal, r.se),
            "enough_data": r.enough,
            "weighins_in_window": r.count,
            "weighins_missing": r.missing,
            "days_missing": r.days_missing,
        },
        "volume": volume(ctx, profile),
        "adherence": now,
        "records": recent_records(ctx),
    }


# --- suggestions -------------------------------------------------------------------------------


def _pending(ctx: Ctx, kind: str | None = None) -> list[Suggestion]:
    q = select(Suggestion).where(Suggestion.user_id == ctx.user_id, Suggestion.status == "pending")
    if kind is not None:
        q = q.where(Suggestion.kind == kind)
    return list(ctx.db.scalars(q.order_by(Suggestion.id)).all())


def _snoozed(ctx: Ctx, kind: str) -> bool:
    row = ctx.db.scalar(
        select(Suggestion).where(
            Suggestion.user_id == ctx.user_id,
            Suggestion.kind == kind,
            Suggestion.snooze_until.is_not(None),
            Suggestion.snooze_until > ctx.today,
        )
    )
    return row is not None


def _create(ctx: Ctx, kind: str, key: str, payload: dict[str, Any]) -> None:
    exists = ctx.db.scalar(
        select(Suggestion).where(Suggestion.user_id == ctx.user_id, Suggestion.key == key)
    )
    if exists is not None:
        return
    ctx.db.add(
        Suggestion(
            user_id=ctx.user_id,
            kind=kind,
            status="pending",
            key=key,
            payload=payload,
            created_at=ctx.now(),
        )
    )


def kcal_check(ctx: Ctx, profile: Profile) -> dict[str, Any] | None:
    """The payload of a kcal suggestion when every rule in 3.11 holds, else None."""
    target = current_target(ctx)
    if target is None or _pending(ctx, "kcal") or _snoozed(ctx, "kcal"):
        return None
    last_change = ctx.db.scalar(
        select(Target.effective_from)
        .where(Target.user_id == ctx.user_id)
        .order_by(Target.effective_from.desc())
        .limit(1)
    )
    if last_change is not None and (ctx.today - last_change).days < MIN_DAYS_SINCE_CHANGE:
        return None
    series, r, goal = _rate(ctx, profile)
    if r.rate is None or tr.status(r.rate, goal, r.se) not in tr.VERDICTS:
        return None  # not enough data, on pace, or too noisy to call
    share, done, planned = logged_share(ctx)
    if share < MIN_LOGGED_SHARE:
        return None
    kg = series[-1][2]
    formula = compute_targets(
        sex=profile.sex,
        age=ctx.today.year - profile.birth_year,
        height_cm=profile.height_cm,
        kg=kg,
        activity=profile.activity,
        goal=profile.goal,
        pace=profile.pace,
        protein_g_per_kg=profile.protein_g_per_kg,
    )
    change = tr.kcal_change(r.rate, goal, target.kcal, formula.tdee, profile.sex)
    if change.delta == 0:
        return None
    _, fat, carbs = macros(change.new_kcal, target.protein_g, formula.basis_kg)
    return {
        "from_kg": round(r.start_kg if r.start_kg is not None else kg, 2),
        "to_kg": round(r.end_kg if r.end_kg is not None else kg, 2),
        "span_days": r.span_days,
        "rate_kg_week": round(r.rate, 2),
        "goal_rate_kg_week": round(goal, 2),
        "logged_share": round(share, 2),
        "logged": done,
        "planned": planned,
        "current_kcal": target.kcal,
        "new_kcal": change.new_kcal,
        "delta": change.delta,
        "protein_g": target.protein_g,
        "fat_g": fat,
        "carbs_g": carbs,
        "rail": change.rail,
        "tdee": round(formula.tdee, 1),
    }


def deload_check(ctx: Ctx, program: Program) -> dict[str, Any] | None:
    if _pending(ctx, "deload") or _snoozed(ctx, "deload") or wk.is_deload(program, ctx.today):
        return None
    stalled = []
    since = program.last_deload_on  # a deload answers the stalls before it
    for day in wk.program_days(ctx, program):
        for s in wk.day_slots(ctx, day):
            ex = ctx.catalog.exercises.get(s.exercise_id)
            # loaded lifts only: a bodyweight move held at the top of its range is ready for
            # a harder variation (the variation suggestion), not a lighter week
            if s.priority != 1 or ex is None or ex.id in stalled or ex.load != "external":
                continue
            hist = [h for h in wk.history(ctx, ex.id) if since is None or h.day >= since]
            if pg.is_stalled(ex, hist):
                stalled.append(ex.id)
    weeks = wk.training_weeks(ctx, program, program.last_deload_on or program.starts_on)
    if len(stalled) < 2 and weeks < 6:
        return None
    return {
        "stalled": stalled,
        "names": [ctx.catalog.exercises[x].name_en for x in stalled],
        "training_weeks": weeks,
        "reason": "stalled" if len(stalled) >= 2 else "weeks",
        "deload_days": wk.DELOAD_DAYS,
    }


def variation_checks(ctx: Ctx, program: Program) -> list[tuple[str, dict[str, Any]]]:
    out = []
    for day in wk.program_days(ctx, program):
        for s in wk.day_slots(ctx, day):
            ex = ctx.catalog.exercises.get(s.exercise_id)
            if ex is None or ex.load != "bodyweight" or not ex.next:
                continue
            _, t = wk.slot_targets(
                ctx, ex, s.sets, s.rep_lo, s.rep_hi, program.equipment, ctx.today, False
            )
            if t.suggestion == "variation":
                nxt = ctx.catalog.exercises[ex.next]
                out.append(
                    (
                        f"variation:{s.id}:{nxt.id}",
                        {"slot_id": s.id, "from": ex.id, "to": nxt.id, "text": t.text},
                    )
                )
    return out


def level_check(ctx: Ctx, profile: Profile) -> dict[str, Any] | None:
    """The payload of a level suggestion: a Beginner with 12
    training weeks (ISO weeks with a finished session) and 24 finished sessions, else None.
    One query, and only for a Beginner."""
    if profile.experience not in ins.NEXT_LEVEL:
        return None
    days = ctx.db.scalars(
        select(Workout.date).where(
            Workout.user_id == ctx.user_id,
            Workout.status == "finished",
            Workout.kind == "strength",
        )
    ).all()
    weeks = len({iso_week(d) for d in days})
    nxt = ins.level_up_due(profile.experience, weeks, len(days))
    if nxt is None:
        return None
    return {
        "from": profile.experience,
        "to": nxt,
        "from_label": level_word(profile.experience),
        "label": level_word(nxt),
        "training_weeks": weeks,
        "sessions": len(days),
    }


def refresh(ctx: Ctx, profile: Profile) -> None:
    """Create pending suggestions whose rules hold (idempotent; computed on read). The level
    suggestion's key is ``level:<from>``: it is made once, whatever is answered."""
    week = iso_week(ctx.today)
    kcal = kcal_check(ctx, profile)
    if kcal is not None:
        _create(ctx, "kcal", f"kcal:{week}", kcal)
    level = level_check(ctx, profile)
    if level is not None:
        _create(ctx, "level", f"level:{level['from']}", level)
    program = wk.active_program(ctx)
    if program is not None:
        deload = deload_check(ctx, program)
        if deload is not None:
            _create(ctx, "deload", f"deload:{week}", deload)
        for key, payload in variation_checks(ctx, program):
            _create(ctx, "variation", key, payload)
    ctx.db.commit()


def badges(ctx: Ctx) -> dict[str, int]:
    """Tab badges: Progress counts the kcal suggestion; Workouts the deload, variation and level
    ones (its attention row shows them)."""
    pending = _pending(ctx)
    return {
        "progress": sum(s.kind == "kcal" for s in pending),
        "workouts": sum(s.kind in ("deload", "variation", "level") for s in pending),
    }


def list_suggestions(ctx: Ctx) -> dict[str, Any]:
    profile = require_profile(ctx)
    refresh(ctx, profile)
    return {
        "items": [
            {
                "id": s.id,
                "kind": s.kind,
                "key": s.key,
                "payload": s.payload,
                "created_at": s.created_at.isoformat(),
            }
            for s in _pending(ctx)
        ]
    }


def _suggestion(ctx: Ctx, sid: int) -> Suggestion:
    s = ctx.db.get(Suggestion, sid)
    if s is None or s.user_id != ctx.user_id:
        not_found("suggestion")
    return s


def apply(ctx: Ctx, sid: int) -> dict[str, Any]:
    profile = require_profile(ctx)
    s = _suggestion(ctx, sid)
    if s.status != "pending":
        fail(409, "conflict", "This suggestion is no longer pending")
    out: dict[str, Any]
    if s.kind == "kcal":
        p = s.payload
        row = Target(
            user_id=ctx.user_id,
            effective_from=ctx.today,
            kcal=int(p["new_kcal"]),
            protein_g=int(p["protein_g"]),
            fat_g=int(p["fat_g"]),
            carbs_g=int(p["carbs_g"]),
            reason="trend",
            details={"suggestion": p, "lines": [], "rails": [p["rail"]] if p.get("rail") else []},
            created_at=ctx.now(),
        )
        ctx.db.add(row)
        ctx.db.flush()
        out = {"targets": target_dict(row)}
    elif s.kind == "level":
        out = apply_level(ctx, profile, s)
    elif s.kind == "deload":
        program = wk.active_program(ctx)
        if program is None:
            fail(409, "conflict", "No active program")
        program.last_deload_on = ctx.today
        out = {
            "deload_from": ctx.today.isoformat(),
            "deload_until": (ctx.today + timedelta(days=wk.DELOAD_DAYS - 1)).isoformat(),
        }
    else:
        program = wk.active_program(ctx)
        from homehub_fitness.models import ProgramDay, ProgramSlot

        slot = ctx.db.get(ProgramSlot, int(s.payload["slot_id"]))
        day = ctx.db.get(ProgramDay, slot.program_day_id) if slot is not None else None
        if program is None or slot is None or day is None or day.program_id != program.id:
            fail(409, "conflict", "The program changed")  # a slot of an old program
        slot.exercise_id = str(s.payload["to"])
        ctx.db.flush()
        out = {"program": wk.program_out(ctx, program)["program"]}
    s.status = "applied"
    s.resolved_at = ctx.now()
    ctx.db.commit()
    _ = profile
    return out


def apply_level(ctx: Ctx, profile: Profile, s: Suggestion) -> dict[str, Any]:
    """The level suggestion applied: ``profile.update`` with the next level and every other
    answer as it is, so only the level changes (no new targets, no new program: the member
    asks for one; swaps survive it). 409 ``conflict`` when the level changed since."""
    from homehub_fitness.schemas import ProfileIn
    from homehub_fitness.services import profile as profile_svc  # profile reads workouts

    if profile.experience != s.payload.get("from"):
        fail(409, "conflict", "Your level changed since")
    current = profile_svc.profile_out(ctx, profile)
    fields = {name: current[name] for name in ProfileIn.model_fields}
    result = profile_svc.update(ctx, ProfileIn(**fields | {"experience": s.payload["to"]}))
    return {"profile": result["profile"], "program_outdated": result["program_outdated"]}


def dismiss(ctx: Ctx, sid: int) -> None:
    """Not now: snoozed 7 days (the level question 28; being made once, it is not asked
    again)."""
    require_profile(ctx)
    s = _suggestion(ctx, sid)
    if s.status != "pending":
        fail(409, "conflict", "This suggestion is no longer pending")
    s.status = "dismissed"
    days = LEVEL_SNOOZE_DAYS if s.kind == "level" else SNOOZE_DAYS
    s.snooze_until = ctx.today + timedelta(days=days)
    s.resolved_at = ctx.now()
    ctx.db.commit()


def weight_brief(ctx: Ctx, profile: Profile, day: date) -> dict[str, Any]:
    series, r, _ = _rate(ctx, profile)
    today = next(((w, t) for d, w, t in series if d == day), None)
    before = [s for s in series if s[0] < day]
    last = before[-1] if before else None
    return {
        "today_kg": round(today[0], 2) if today else None,
        "last_kg": round(last[1], 2) if last else None,
        "last_date": last[0].isoformat() if last else None,
        "trend_kg": round(series[-1][2], 2) if series else None,
        "rate_kg_week": round(r.rate, 2) if r.rate is not None else None,
        "current_weight_kg": current_weight(ctx, profile),
    }
