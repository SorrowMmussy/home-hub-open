"""Profile, setup and targets."""

from datetime import date, timedelta
from typing import Any

from sqlalchemy import func, select

from homehub_fitness.engine.targets import TargetResult, compute_targets
from homehub_fitness.engine.units import iso_week
from homehub_fitness.models import Profile, Target
from homehub_fitness.schemas import ProfileIn
from homehub_fitness.services import plans, workouts
from homehub_fitness.services.common import (
    Ctx,
    current_target,
    current_weight,
    fail,
    get_profile,
    iso,
    level_word,
    require_profile,
    target_dict,
)

TARGET_INPUTS = (
    "sex",
    "birth_year",
    "height_cm",
    "weight_kg",
    "activity",
    "goal",
    "pace",
    "protein_g_per_kg",
)
PROGRAM_INPUTS = ("training_days", "training_weekdays", "session_min", "experience", "equipment")


def validate_in(ctx: Ctx, body: ProfileIn) -> None:
    c = ctx.catalog
    if not 1930 <= body.birth_year <= ctx.today.year - 16:
        fail(422, "bad_birth_year", f"Birth year must be 1930-{ctx.today.year - 16}")
    for s in body.shops:
        if s not in c.shops:
            fail(400, "unknown_shop", f"Unknown shop {s}")
    chips = c.exclusion_map()
    for g in body.exclude_groups:
        if g not in chips:
            fail(422, "bad_exclusion", f"Unknown food group {g}")
    for i in body.exclude_ingredients:
        if i not in c.ingredients:
            fail(400, "unknown_ingredient", f"Unknown ingredient {i}")


def targets_for(ctx: Ctx, body: ProfileIn | Profile, kg: float | None = None) -> TargetResult:
    return compute_targets(
        sex=body.sex,
        age=ctx.today.year - body.birth_year,
        height_cm=float(body.height_cm),
        kg=kg if kg is not None else float(body.weight_kg),
        activity=body.activity,
        goal=body.goal,
        pace=body.pace,
        protein_g_per_kg=body.protein_g_per_kg,
    )


def details(t: TargetResult, kg: float) -> dict[str, Any]:
    return {
        "lines": [line.__dict__ for line in t.explanation],
        "rails": list(t.rails),
        "bmr": round(t.bmr, 2),
        "tdee": round(t.tdee, 2),
        "rate_kg_week": round(t.rate_kg_week, 3),
        "delta": round(t.delta, 1),
        "basis_kg": round(t.basis_kg, 2),
        "weight_kg": kg,
    }


def add_target(ctx: Ctx, t: TargetResult, reason: str, kg: float, on: date) -> Target:
    row = Target(
        user_id=ctx.user_id,
        effective_from=on,
        kcal=t.kcal,
        protein_g=t.protein_g,
        fat_g=t.fat_g,
        carbs_g=t.carbs_g,
        reason=reason,
        details=details(t, kg),
        created_at=ctx.now(),
    )
    ctx.db.add(row)
    ctx.db.flush()
    return row


def profile_out(ctx: Ctx, p: Profile) -> dict[str, Any]:
    fields = {name: getattr(p, name) for name in ProfileIn.model_fields}
    fields["weight_kg"] = float(p.weight_kg)
    fields["weekly_budget_eur"] = float(p.weekly_budget_eur)
    return fields | {
        "version": p.version,
        "updated_at": iso(p.updated_at),
        "age": ctx.today.year - p.birth_year,
        "current_weight_kg": current_weight(ctx, p),
        "experience_label": level_word(p.experience),
    }


def explanation(row: Target) -> dict[str, Any]:
    d = row.details or {}
    return {"explanation": d.get("lines", []), "rails": d.get("rails", [])}


def get(ctx: Ctx) -> dict[str, Any]:
    p = get_profile(ctx)
    return {"profile": profile_out(ctx, p) if p else None}


def _apply(p: Profile, body: ProfileIn) -> None:
    for name, value in body.model_dump().items():
        setattr(p, name, value)


def setup(ctx: Ctx, body: ProfileIn) -> dict[str, Any]:
    """One transaction: profile, target, program, this week's plan (and next week's on
    Saturday and Sunday). Any failure rolls everything back."""
    if get_profile(ctx) is not None:
        fail(409, "profile_exists", "A profile exists; save changes with PUT /profile")
    validate_in(ctx, body)
    try:
        p = Profile(user_id=ctx.user_id, version=1, created_at=ctx.now(), updated_at=ctx.now())
        _apply(p, body)
        ctx.db.add(p)
        ctx.db.flush()
        t = targets_for(ctx, body)
        target = add_target(ctx, t, "setup", body.weight_kg, ctx.today)
        program = workouts.create_program(ctx, p, ctx.today)
        weeks = [iso_week(ctx.today)]
        if ctx.today.isoweekday() >= 6:
            weeks.append(iso_week(ctx.today + timedelta(days=7)))
        made = [plans.generate(ctx, p, w, commit=False) for w in weeks]
        ctx.db.commit()
    except Exception:
        ctx.db.rollback()
        raise
    return {
        "profile": profile_out(ctx, p),
        "targets": target_dict(target),
        "program": workouts.program_out(ctx, program)["program"],
        "plans": [plans.plan_out(ctx, p, m) for m in made],
    }


def update(ctx: Ctx, body: ProfileIn) -> dict[str, Any]:
    p = require_profile(ctx)
    validate_in(ctx, body)
    before = {name: getattr(p, name) for name in ProfileIn.model_fields}
    after = body.model_dump()
    changed = {k for k, v in after.items() if _norm(before[k]) != _norm(v)}
    target_changed = False
    if changed:
        _apply(p, body)
        p.version += 1
        p.updated_at = ctx.now()
        if changed & set(TARGET_INPUTS):
            kg = current_weight(ctx, p) if "weight_kg" not in changed else body.weight_kg
            t = targets_for(ctx, p, kg)
            cur = current_target(ctx)
            if cur is None or (cur.kcal, cur.protein_g, cur.fat_g, cur.carbs_g) != (
                t.kcal, t.protein_g, t.fat_g, t.carbs_g,
            ):  # fmt: skip
                add_target(ctx, t, "profile", kg, ctx.today)
                target_changed = True
    ctx.db.commit()
    target = current_target(ctx)
    return {
        "profile": profile_out(ctx, p),
        "targets": target_dict(target) if target else None,
        "target_changed": target_changed,
        "program_outdated": bool(changed & set(PROGRAM_INPUTS)),
    }


def _norm(v: Any) -> Any:
    if isinstance(v, list):
        return sorted(v) if all(isinstance(x, int) for x in v) else list(v)
    try:
        return float(v) if not isinstance(v, bool | str) and v is not None else v
    except (TypeError, ValueError):
        return v


def preview(ctx: Ctx, body: ProfileIn) -> dict[str, Any]:
    validate_in(ctx, body)
    p = get_profile(ctx)
    kg = body.weight_kg
    if p is not None and float(p.weight_kg) == body.weight_kg:
        kg = current_weight(ctx, p)
    t = targets_for(ctx, body, kg)
    return {
        "targets": {
            "kcal": t.kcal,
            "protein_g": t.protein_g,
            "fat_g": t.fat_g,
            "carbs_g": t.carbs_g,
            "fibre_g": t.fibre_g,
            "effective_from": ctx.today.isoformat(),
        },
        "explanation": [line.__dict__ for line in t.explanation],
        "rails": list(t.rails),
    }


def targets(ctx: Ctx) -> dict[str, Any]:
    require_profile(ctx)
    row = current_target(ctx)
    if row is None:
        fail(409, "no_profile", "Set up Fitness first")
    count = ctx.db.scalar(select(func.count()).where(Target.user_id == ctx.user_id)) or 0
    return {"current": target_dict(row), **explanation(row), "history_count": count}


def target_history(ctx: Ctx) -> dict[str, Any]:
    require_profile(ctx)
    rows = ctx.db.scalars(
        select(Target)
        .where(Target.user_id == ctx.user_id)
        .order_by(Target.effective_from.desc(), Target.id.desc())
    ).all()
    return {
        "items": [
            {
                "effective_from": r.effective_from.isoformat(),
                "kcal": r.kcal,
                "protein_g": r.protein_g,
                "fat_g": r.fat_g,
                "carbs_g": r.carbs_g,
                "reason": r.reason,
            }
            for r in rows
        ]
    }
