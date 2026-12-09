"""Today, meal logs and the JSON export."""

from datetime import date
from typing import Any

from sqlalchemy import select

from homehub_fitness.catalog.model import Nutrition
from homehub_fitness.engine.nutrition import rounded
from homehub_fitness.engine.units import iso_week
from homehub_fitness.models import MealLog
from homehub_fitness.schemas import ExtraIn, LogIn
from homehub_fitness.services import devices
from homehub_fitness.services import plandata as pd
from homehub_fitness.services import progress as pr
from homehub_fitness.services import workouts as wk
from homehub_fitness.services.common import (
    WEEKDAY_SHORT,
    Ctx,
    current_target,
    fail,
    get_profile,
    iso,
    not_found,
    num,
    require_profile,
    slot_label,
    slots_for,
)


def log_out(ctx: Ctx, lg: MealLog, slots: list[str]) -> dict[str, Any]:
    return {
        "id": lg.id,
        "date": lg.date.isoformat(),
        "slot": lg.slot,
        "slot_label": slot_label(ctx.catalog, lg.slot, slots) if lg.slot else "Extra",
        "status": lg.status,
        "recipe_id": lg.recipe_id,
        "portion": num(lg.portion),
        "kcal": lg.kcal,
        "protein_g": lg.protein_g,
        "fat_g": lg.fat_g,
        "carbs_g": lg.carbs_g,
        "label": lg.label,
        "logged_at": iso(lg.logged_at),
    }


def _entry_view(ctx: Ctx, day: date, slot: str) -> pd.EntryView | None:
    plan = pd.current_plan(ctx, iso_week(day))
    if plan is None:
        return None
    for v in pd.views(pd.entries(ctx, plan)):
        if v.key == (day, slot):
            return v
    return None


def put_log(ctx: Ctx, day: date, slot: str, body: LogIn) -> dict[str, Any]:
    profile = require_profile(ctx)
    slots = slots_for(profile.meals_per_day)
    if slot not in slots:
        fail(422, "bad_slot", f"{slot} is not one of your meals")
    row = ctx.db.scalar(
        select(MealLog).where(
            MealLog.user_id == ctx.user_id, MealLog.date == day, MealLog.slot == slot
        )
    )
    if row is not None and body.client_ts < row.client_ts:
        return log_out(ctx, row, slots)  # an older replay: keep the stored state
    v = _entry_view(ctx, day, slot)
    recipe_id: str | None = None
    portion: float | None = None
    fat: int | None
    carbs: int | None
    if body.status == "eaten":
        if v is None:
            not_found("plan entry")
        n = rounded(pd.entry_nutrition(ctx, v))
        kcal, protein = n["kcal"], n["protein_g"]
        fat, carbs = n["fat_g"], n["carbs_g"]
        recipe_id, portion = v.row.recipe_id, v.portion
    elif body.status == "other":
        kcal, protein = body.kcal or 0, body.protein_g or 0
        fat, carbs = None, None
    else:
        kcal, protein, fat, carbs = 0, 0, 0, 0
        if v is not None:
            recipe_id, portion = v.row.recipe_id, v.portion
    if row is None:
        taken = ctx.db.scalar(
            select(MealLog.id).where(
                MealLog.user_id == ctx.user_id, MealLog.client_id == body.client_id
            )
        )
        if taken is not None:
            fail(409, "conflict", "client_id already used by another log")
        row = MealLog(user_id=ctx.user_id, date=day, slot=slot, client_id=body.client_id)
        ctx.db.add(row)
    row.status = body.status
    row.recipe_id = recipe_id
    row.portion = portion  # type: ignore[assignment]
    row.kcal, row.protein_g, row.fat_g, row.carbs_g = kcal, protein, fat, carbs
    row.label = body.label if body.status == "other" else None
    row.client_ts = body.client_ts
    row.logged_at = ctx.now()
    ctx.db.commit()
    return log_out(ctx, row, slots)


def delete_log(ctx: Ctx, day: date, slot: str) -> None:
    require_profile(ctx)
    row = ctx.db.scalar(
        select(MealLog).where(
            MealLog.user_id == ctx.user_id, MealLog.date == day, MealLog.slot == slot
        )
    )
    if row is None:
        not_found("log")
    ctx.db.delete(row)
    ctx.db.commit()


def add_extra(ctx: Ctx, day: date, body: ExtraIn) -> dict[str, Any]:
    profile = require_profile(ctx)
    slots = slots_for(profile.meals_per_day)
    row = ctx.db.scalar(
        select(MealLog).where(MealLog.user_id == ctx.user_id, MealLog.client_id == body.client_id)
    )
    if row is not None:
        return log_out(ctx, row, slots)
    row = MealLog(
        user_id=ctx.user_id,
        date=day,
        slot=None,
        status="extra",
        kcal=body.kcal,
        protein_g=body.protein_g or 0,
        label=body.label,
        client_id=body.client_id,
        client_ts=body.client_ts,
        logged_at=ctx.now(),
    )
    ctx.db.add(row)
    ctx.db.commit()
    return log_out(ctx, row, slots)


def delete_extra(ctx: Ctx, day: date, log_id: int) -> None:
    require_profile(ctx)
    row = ctx.db.get(MealLog, log_id)
    if row is None or row.user_id != ctx.user_id or row.slot is not None or row.date != day:
        not_found("extra")
    ctx.db.delete(row)
    ctx.db.commit()


def today(ctx: Ctx, day_q: date | None) -> dict[str, Any]:
    day = min(day_q or ctx.today, ctx.today)
    profile = get_profile(ctx)
    if profile is None:
        return {"date": day.isoformat(), "profile": None}
    pr.refresh(ctx, profile)
    slots = slots_for(profile.meals_per_day)
    target = current_target(ctx, day)
    week = iso_week(day)
    plan = pd.current_plan(ctx, week)
    vs = [v for v in pd.views(pd.entries(ctx, plan)) if v.row.date == day] if plan else []
    all_logs = pd.logs_between(ctx, day, day)
    logs = pd.slot_logs(all_logs)
    eaten = Nutrition()
    meals = []
    for v in vs:
        r = v.row
        recipe = ctx.catalog.recipes.get(r.recipe_id)
        n = pd.entry_nutrition(ctx, v)
        lg = logs.get(v.key)
        if lg is not None:
            eaten = eaten + pd.log_nutrition(lg, n)
        lo = v.leftover_of
        meals.append(
            {
                "slot": r.slot,
                "slot_label": slot_label(ctx.catalog, r.slot, slots),
                "recipe_id": r.recipe_id,
                "short_en": recipe.short_en if recipe else r.recipe_id,
                "kind": r.kind,
                "portion": v.portion,
                "kcal": round(n.kcal),
                "protein_g": round(n.protein),
                "leftover_from": lo[0].isoformat() if lo else None,
                "leftover_from_day": WEEKDAY_SHORT[lo[0].weekday()] if lo else None,
                "status": lg.status if lg is not None else "planned",
                "log": (
                    {"kcal": lg.kcal, "protein_g": lg.protein_g, "label": lg.label}
                    if lg is not None
                    else None
                ),
            }
        )
    for key, lg in logs.items():
        if key not in {v.key for v in vs}:
            eaten = eaten + pd.log_nutrition(lg)
    extras = [lg for lg in all_logs if lg.slot is None]
    for lg in extras:
        eaten = eaten + pd.log_nutrition(lg)
    return {
        "date": day.isoformat(),
        "profile": True,
        "targets": (
            {
                "kcal": target.kcal,
                "protein_g": target.protein_g,
                "fat_g": target.fat_g,
                "carbs_g": target.carbs_g,
            }
            if target
            else None
        ),
        "eaten": {
            "kcal": round(eaten.kcal),
            "protein_g": round(eaten.protein),
            "fat_g": round(eaten.fat),
            "carbs_g": round(eaten.carbs),
        },
        "meals": meals,
        "extras": [log_out(ctx, lg, slots) for lg in extras],
        "workout": workout_block(ctx, profile, day),
        "weight": {
            k: v for k, v in pr.weight_brief(ctx, profile, day).items() if k != "current_weight_kg"
        },
        "badges": pr.badges(ctx),
        "plan_week": week,
        "has_plan": plan is not None,
        # one sentence from the owner's own nights (Garmin key), else null
        "recovery": devices.recovery(ctx, day),
    }


def workout_block(ctx: Ctx, profile: Any, day: date) -> dict[str, Any]:
    plan = wk.plan_for_date(ctx, profile, day)
    state = plan["state"]
    if state == "none":
        return {"state": "none"}
    if state in ("rest", "cardio"):
        return {"state": "rest" if state == "rest" else "cardio", "next": plan["next"],
                "name": plan["day"]["name"] if plan.get("day") else None}  # fmt: skip
    if state == "planned":
        exercises = plan["day"]["exercises"]
        return {
            "state": "planned",
            "name": plan["day"]["name"],
            "exercises": len(exercises),
            "est_min": plan["day"]["est_min"],
            "workout_id": None,
            "program_day_id": plan["program_day_id"],
            "names": [e["name_en"] for e in exercises],
            "is_deload": plan["is_deload"],
        }
    w = wk.get_workout(ctx, plan["workout_id"])
    s = wk.summary(ctx, w)
    out = wk.workout_out(ctx, w)
    if state == "in_progress":
        done = sum(
            1 for e in out["exercises"] if sum(x["done"] for x in e["sets"]) >= e["sets_planned"]
        )
        elapsed = max(0, round((ctx.now() - w.started_at).total_seconds() / 60))
        return {
            "state": "in_progress",
            "name": w.name,
            "workout_id": w.id,
            "exercises": len(out["exercises"]),
            "done_exercises": done,
            "elapsed_min": elapsed,
        }
    return {
        "state": "done",
        "name": w.name,
        "workout_id": w.id,
        "sets": s["sets"],
        "duration_min": s["duration_min"],
        "prs": s["prs"],
    }
