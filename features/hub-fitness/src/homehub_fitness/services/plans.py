"""Meal plans: generate, regenerate, undo, edit entries, alternatives, ``PlanOut``."""

from dataclasses import replace
from datetime import date, timedelta
from typing import Any

from sqlalchemy import func, select

from homehub_fitness.catalog.model import Nutrition
from homehub_fitness.engine import mealplan as mp
from homehub_fitness.engine.rng import default_seed
from homehub_fitness.engine.units import iso_week, parse_week
from homehub_fitness.models import MealEntry, MealLog, MealPlan, Profile, Target
from homehub_fitness.schemas import EntryPatchIn
from homehub_fitness.services import plandata as pd
from homehub_fitness.services.common import (
    Ctx,
    current_target,
    fail,
    iso,
    money,
    not_found,
    require_target,
    slot_label,
    slots_for,
)
from homehub_fitness.services.shopping import week_cost

WEEKS_AHEAD = 4
MASK63 = (1 << 63) - 1


def first_plan_week(ctx: Ctx) -> str | None:
    return ctx.db.scalar(select(func.min(MealPlan.week)).where(MealPlan.user_id == ctx.user_id))


def week_bounds(ctx: Ctx) -> tuple[date, date]:
    """Mondays of the first and last week that can be planned (the WeekBar range)."""
    this_monday = parse_week(pd.this_week(ctx))
    first = first_plan_week(ctx)
    earliest = min(parse_week(first), this_monday) if first else this_monday
    return earliest, this_monday + timedelta(weeks=WEEKS_AHEAD)


def week_range(ctx: Ctx) -> dict[str, str]:
    first, last = week_bounds(ctx)
    return {"first": iso_week(first), "last": iso_week(last)}


def check_week_range(ctx: Ctx, week: str) -> None:
    monday = parse_week(week)
    earliest, latest = week_bounds(ctx)
    if monday < earliest or monday > latest:
        fail(400, "week_out_of_range", "Weeks run from the first plan week to 4 weeks ahead")


def plan_dates(ctx: Ctx, week: str) -> list[date]:
    return [d for d in pd.week_dates(week) if d >= ctx.today]


def exclusion_groups(ctx: Ctx, profile: Profile) -> frozenset[str]:
    chips = ctx.catalog.exclusion_map()
    out: set[str] = set()
    for g in profile.exclude_groups:
        out.update(chips.get(g, (g,)))
    return frozenset(out)


def _fixed(
    ctx: Ctx, vs: list[pd.EntryView], logs: dict[tuple[date, str], MealLog], slots: list[str]
) -> dict[tuple[date, str], mp.FixedEntry]:
    """Past days, locked and logged entries; leftover links pull their partner in."""
    keep = {v.key for v in vs if v.row.date < ctx.today or v.row.locked or v.key in logs}
    changed = True
    while changed:
        changed = False
        for v in vs:
            partner = v.leftover_of or v.feeds
            if partner is None:
                continue
            if (v.key in keep) != (partner in keep):
                keep |= {v.key, partner}
                changed = True
    out: dict[tuple[date, str], mp.FixedEntry] = {}
    for v in vs:
        if v.key not in keep:
            continue
        lg = logs.get(v.key)
        nut = pd.log_nutrition(lg, pd.entry_nutrition(ctx, v)) if lg is not None else None
        out[v.key] = mp.FixedEntry(
            kind=v.row.kind,
            recipe_id=v.row.recipe_id if v.row.recipe_id in ctx.catalog.recipes else None,
            portion=v.portion,
            leftover_of=mp.slot_key(*v.leftover_of) if v.leftover_of else None,
            locked=v.row.locked,
            nutrition=nut,
            buys=not (lg is not None and lg.status in ("skipped", "other")),
        )
    for key, lg in logs.items():
        if key not in out and key[1] in slots:
            out[key] = mp.FixedEntry(
                kind="cook",
                recipe_id=None,
                portion=1.0,
                nutrition=pd.log_nutrition(lg),
                buys=False,
            )
    return out


def plan_input(
    ctx: Ctx,
    profile: Profile,
    target: Target,
    week: str,
    plan: MealPlan | None,
    seed: int,
    allow_repeats: bool = False,
) -> tuple[mp.PlanInput, list[pd.EntryView]]:
    dates = pd.week_dates(week)
    vs = pd.views(pd.entries(ctx, plan)) if plan is not None else []
    all_logs = pd.logs_between(ctx, dates[0], dates[-1])
    logs = pd.slot_logs(all_logs)
    slots = slots_for(profile.meals_per_day)
    planned = plan_dates(ctx, week)
    extras: dict[date, Nutrition] = {}
    for lg in all_logs:
        if lg.slot is None:
            extras[lg.date] = extras.get(lg.date, Nutrition()) + pd.log_nutrition(lg)
    shop = pd.week_shop(ctx, profile, week)  # the week's shop now, not the last plan's
    book = pd.price_book(ctx, pd.price_day(ctx, week))
    prices = {i: book.table(ing, shop) for i, ing in ctx.catalog.ingredients.items()}
    at_home = frozenset(k for k, s in pd.shopping_states(ctx, week).items() if s.at_home)
    month = (planned[0] if planned else dates[0]).month
    inp = mp.PlanInput(
        catalog=ctx.catalog,
        kcal=target.kcal,
        protein=target.protein_g,
        fat=target.fat_g,
        meals_per_day=profile.meals_per_day,
        week_dates=dates,
        plan_dates=planned,
        diet=profile.diet,
        weekly_budget=float(profile.weekly_budget_eur),
        prices=prices,
        month=month,
        seed=seed,
        fixed=_fixed(ctx, vs, logs, slots),
        extras=extras,
        exclude_groups=exclusion_groups(ctx, profile),
        exclude_ingredients=frozenset(profile.exclude_ingredients),
        max_cook_min=profile.max_cook_min,
        meal_prep=profile.meal_prep,
        allow_repeats=allow_repeats,
        at_home=at_home,
        iterations=ctx.config.plan_iterations,
    )
    return inp, vs


def generate(
    ctx: Ctx,
    profile: Profile,
    week: str,
    seed: int | None = None,
    allow_repeats: bool = False,
    commit: bool = True,
) -> MealPlan:
    pd.valid_week(week)
    check_week_range(ctx, week)
    if not plan_dates(ctx, week):
        fail(400, "week_out_of_range", "This week is over")
    target = require_target(ctx)
    current = pd.current_plan(ctx, week)
    version = (
        ctx.db.scalar(
            select(func.max(MealPlan.version)).where(
                MealPlan.user_id == ctx.user_id, MealPlan.week == week
            )
        )
        or 0
    ) + 1
    if seed is None:
        seed = (
            (current.seed + 1) & MASK63
            if current is not None
            else default_seed(ctx.user_id, week, version)
        )
    inp, _ = plan_input(ctx, profile, target, week, current, seed, allow_repeats)
    result = mp.generate(inp)
    if current is not None:
        current.is_current = False
    plan = MealPlan(
        user_id=ctx.user_id,
        week=week,
        version=version,
        parent_version=current.version if current is not None else None,
        is_current=True,
        seed=seed,
        profile_version=profile.version,
        target_id=target.id,
        shop_id=pd.week_shop(ctx, profile, week),
        score={
            "key": list(result.key),
            "cost": result.cost,
            "waste": result.waste,
            "baseline": result.used_baseline,
        },
        warnings=result.warnings,
        generator_version=result.generator_version,
        created_at=ctx.now(),
    )
    ctx.db.add(plan)
    ctx.db.flush()
    _store_entries(ctx, plan, result.entries, profile)
    _prune(ctx, week)
    if commit:
        ctx.db.commit()
    return plan


def _store_entries(ctx: Ctx, plan: MealPlan, rows: list[mp.PlanEntry], profile: Profile) -> None:
    slots = slots_for(profile.meals_per_day)
    ids: dict[tuple[date, str], int] = {}
    for e in sorted(rows, key=lambda x: 1 if x.kind == "leftover" else 0):
        if e.recipe_id is None:
            continue
        cook_id = ids.get(e.leftover_of) if e.leftover_of else None
        row = MealEntry(
            plan_id=plan.id,
            date=e.day,
            slot=e.slot,
            slot_order=slots.index(e.slot) if e.slot in slots else 9,
            kind=e.kind if cook_id is not None or e.kind == "cook" else "cook",
            recipe_id=e.recipe_id,
            portion=e.portion,
            cook_entry_id=cook_id,
            locked=e.locked,
        )
        ctx.db.add(row)
        ctx.db.flush()
        ids[(e.day, e.slot)] = row.id


def _prune(ctx: Ctx, week: str) -> None:
    plans = ctx.db.scalars(
        select(MealPlan)
        .where(MealPlan.user_id == ctx.user_id, MealPlan.week == week)
        .order_by(MealPlan.version.desc())
    ).all()
    for old in plans[ctx.config.plan_versions_kept :]:
        if old.is_current:
            continue
        for e in pd.entries(ctx, old):
            ctx.db.delete(e)
        ctx.db.delete(old)


def get_plan(ctx: Ctx, profile: Profile, week: str) -> dict[str, Any]:
    pd.valid_week(week)
    plan = pd.current_plan(ctx, week)
    if plan is None:
        dates = pd.week_dates(week)
        start = max(ctx.today, dates[0]) if dates[-1] >= ctx.today else dates[0]
        return {
            "week": week,
            "plan": None,
            "plan_from": start.isoformat(),
            "weeks": week_range(ctx),
        }
    return plan_out(ctx, profile, plan)


def plan_out(ctx: Ctx, profile: Profile, plan: MealPlan) -> dict[str, Any]:
    c = ctx.catalog
    dates = pd.week_dates(plan.week)
    vs = pd.views(pd.entries(ctx, plan))
    all_logs = pd.logs_between(ctx, dates[0], dates[-1])
    logs = pd.slot_logs(all_logs)
    target = ctx.db.get(Target, plan.target_id) or require_target(ctx)
    now_target = current_target(ctx)
    slots = slots_for(profile.meals_per_day)
    days = []
    sums: list[Nutrition] = []
    for d in dates:
        total = Nutrition()
        rows = []
        for v in (v for v in vs if v.row.date == d):
            r = v.row
            recipe = c.recipes.get(r.recipe_id)
            nut = pd.entry_nutrition(ctx, v)
            lg = logs.get(v.key)
            total = total + (pd.log_nutrition(lg, nut) if lg is not None else nut)
            rows.append(
                {
                    "slot": r.slot,
                    "slot_label": slot_label(c, r.slot, slots),
                    "kind": r.kind,
                    "recipe_id": r.recipe_id,
                    "short_en": recipe.short_en if recipe else r.recipe_id,
                    "portion": v.portion,
                    "cook_portions": v.cook_portions,
                    "feeds": _ref(v.feeds),
                    "leftover_of": _ref(v.leftover_of),
                    "locked": r.locked,
                    "kcal": round(nut.kcal),
                    "protein_g": round(nut.protein),
                    "log": (
                        {"status": lg.status, "kcal": lg.kcal, "protein_g": lg.protein_g}
                        if lg is not None
                        else None
                    ),
                    "retired": recipe is None or recipe.retired,
                }
            )
        for lg in all_logs:
            if lg.slot is None and lg.date == d:
                total = total + pd.log_nutrition(lg)
        sums.append(total)
        flags = []
        if rows:
            ek = (total.kcal - target.kcal) / target.kcal
            if ek < -0.10:
                flags.append("under")
            elif ek > 0.10:
                flags.append("over")
            if total.protein < 0.9 * target.protein_g:
                flags.append("protein_short")
        days.append(
            {
                "date": d.isoformat(),
                "kcal": round(total.kcal),
                "protein_g": round(total.protein),
                "fat_g": round(total.fat),
                "carbs_g": round(total.carbs),
                "fibre_g": round(total.fibre),
                "flags": flags,
                "gap": {
                    "kcal": round(total.kcal - target.kcal),
                    "protein_g": round(total.protein - target.protein_g),
                },
                "entries": rows,
            }
        )
    filled = [s for s, d in zip(sums, days, strict=True) if d["entries"]]
    # Priced at the week's shop as it is now (Shopping can change it), so it equals the list.
    shop = pd.week_shop(ctx, profile, plan.week)
    cost, items, mix = week_cost(ctx, profile, plan.week, shop)
    budget = float(profile.weekly_budget_eur)
    parent = (
        pd.plan_version(ctx, plan.week, plan.parent_version)
        if plan.parent_version is not None
        else None
    )
    changed = (
        now_target.effective_from.isoformat()
        if now_target is not None and now_target.id != plan.target_id
        else None
    )
    return {
        "week": plan.week,
        "version": plan.version,
        "seed": plan.seed,
        "created_at": iso(plan.created_at),
        "shop_id": shop,
        "generator_version": plan.generator_version,
        "targets": {"kcal": target.kcal, "protein_g": target.protein_g},
        "targets_changed_since": changed,
        "days": days,
        "summary": {
            "cost_eur": money(cost),
            "budget_eur": money(budget),
            "over_budget_eur": money(max(0.0, cost - budget)),
            "avg_kcal": round(sum(s.kcal for s in filled) / len(filled)) if filled else 0,
            "avg_protein_g": round(sum(s.protein for s in filled) / len(filled)) if filled else 0,
            "items_to_buy": items,
            "locked": sum(v.row.locked for v in vs),
            "leftovers": sum(v.row.kind == "leftover" for v in vs),
            "estimate": mix["estimate"],
            "own_prices": mix["own_prices"],
            "observed_prices": mix["observed_prices"],
            "observed_on": mix["observed_on"],
        },
        "warnings": plan.warnings,
        "can_undo": parent is not None,
        "weeks": week_range(ctx),
    }


def _ref(ref: tuple[date, str] | None) -> dict[str, str] | None:
    return {"date": ref[0].isoformat(), "slot": ref[1]} if ref else None


def require_current(ctx: Ctx, week: str, plan_version: int) -> MealPlan:
    pd.valid_week(week)
    plan = pd.current_plan(ctx, week)
    if plan is None:
        not_found("plan")
    if plan.version != plan_version:
        fail(409, "plan_changed", "The plan changed; reload it")
    return plan


def undo(ctx: Ctx, profile: Profile, week: str, plan_version: int) -> dict[str, Any]:
    plan = require_current(ctx, week, plan_version)
    if plan.parent_version is None:
        not_found("previous plan version")
    parent = pd.plan_version(ctx, week, plan.parent_version)
    if parent is None:
        not_found("previous plan version")
    plan.is_current = False
    parent.is_current = True
    ctx.db.commit()
    return plan_out(ctx, profile, parent)


def _entry(ctx: Ctx, plan: MealPlan, day: date, slot: str) -> MealEntry:
    row = ctx.db.scalar(
        select(MealEntry).where(
            MealEntry.plan_id == plan.id, MealEntry.date == day, MealEntry.slot == slot
        )
    )
    if row is None:
        not_found("plan entry")
    return row


def _leftover_of(ctx: Ctx, plan: MealPlan, cook: MealEntry) -> MealEntry | None:
    return ctx.db.scalar(
        select(MealEntry).where(MealEntry.plan_id == plan.id, MealEntry.cook_entry_id == cook.id)
    )


def check_recipe(ctx: Ctx, profile: Profile, recipe_id: str) -> None:
    r = ctx.catalog.recipes.get(recipe_id)
    if r is None or r.retired:
        fail(400, "unknown_recipe", f"Unknown recipe {recipe_id}")
    if not mp.recipe_allowed(
        r, profile.diet, exclusion_groups(ctx, profile), frozenset(profile.exclude_ingredients)
    ):
        fail(400, "not_allowed", "This recipe does not fit your diet or foods to skip")


def patch_entry(
    ctx: Ctx, profile: Profile, week: str, day: date, slot: str, body: EntryPatchIn
) -> dict[str, Any]:
    plan = require_current(ctx, week, body.plan_version)
    row = _entry(ctx, plan, day, slot)
    if body.recipe_id is not None and body.recipe_id != row.recipe_id:
        check_recipe(ctx, profile, body.recipe_id)
        new = ctx.catalog.recipes[body.recipe_id]
        if row.kind == "cook":
            lo = _leftover_of(ctx, plan, row)
            if lo is not None:
                if new.fridge_days >= 1:
                    lo.recipe_id = new.id
                else:  # the old meal is cooked fresh for that lunch instead
                    lo.kind, lo.cook_entry_id = "cook", None
        else:
            row.kind, row.cook_entry_id = "cook", None
        row.recipe_id = new.id
    if body.cook_fresh and row.kind == "leftover":
        row.kind, row.cook_entry_id = "cook", None
    if body.portion is not None:
        row.portion = body.portion  # type: ignore[assignment]
    if body.locked is not None:
        row.locked = body.locked
    ctx.db.commit()
    return plan_out(ctx, profile, plan)


def alternatives(
    ctx: Ctx, profile: Profile, week: str, day: date, slot: str, limit: int
) -> dict[str, Any]:
    pd.valid_week(week)
    plan = pd.current_plan(ctx, week)
    if plan is None:
        not_found("plan")
    _entry(ctx, plan, day, slot)
    target = ctx.db.get(Target, plan.target_id) or require_target(ctx)
    inp, vs = plan_input(ctx, profile, target, week, plan, plan.seed)
    # Only this slot moves. It leaves the fixed set unless a fixed leftover link ties it there.
    fe = inp.fixed.get((day, slot))
    linked = any((v.key == (day, slot) and (v.leftover_of or v.feeds) in inp.fixed) for v in vs)
    if fe is not None and not linked:
        inp = replace(inp, fixed={k: v for k, v in inp.fixed.items() if k != (day, slot)})
    entries = [
        mp.PlanEntry(
            v.row.date,
            v.row.slot,
            v.row.kind,
            v.row.recipe_id,
            v.portion,
            v.leftover_of,
            v.row.locked,
            False,
        )
        for v in vs
        if v.row.recipe_id in ctx.catalog.recipes
    ]
    if day not in inp.week_dates:
        not_found("plan entry")
    if day not in inp.plan_dates:
        inp = replace(inp, plan_dates=sorted({*inp.plan_dates, day}))
    alts = mp.alternatives(inp, entries, day, slot, limit)
    c = ctx.catalog
    return {
        "items": [
            {
                "recipe_id": a.recipe_id,
                "short_en": c.recipes[a.recipe_id].short_en,
                "portion": a.portion,
                "kcal": round(a.kcal),
                "protein_g": round(a.protein),
                "active_min": a.active_min,
                "delta_cost_eur": a.delta_cost,
                "reason_code": a.reason_code,
                "reason": a.reason,
            }
            for a in alts
        ]
    }
