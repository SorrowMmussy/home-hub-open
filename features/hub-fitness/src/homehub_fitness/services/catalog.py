"""Catalog reads: meta, ingredient search, recipe browser and page, exercises, and each
exercise's picture, steps and video link."""

from datetime import date
from typing import Any, NamedTuple

from homehub_fitness.catalog.model import BUDGET_EUR, Catalog, Recipe
from homehub_fitness.engine import program as prog
from homehub_fitness.engine.mealplan import SLOTS_BY_MEALS, recipe_allowed
from homehub_fitness.engine.nutrition import batch_amounts, entry_vector, rounded
from homehub_fitness.engine.shopping import PriceBook
from homehub_fitness.engine.units import fold, format_amount, iso_week
from homehub_fitness.models import Profile
from homehub_fitness.services import media_status
from homehub_fitness.services import plandata as pd
from homehub_fitness.services.common import (
    WEEKDAY_SHORT,
    Ctx,
    current_target,
    fail,
    get_profile,
    not_found,
)
from homehub_fitness.services.plans import exclusion_groups
from homehub_fitness.services.workouts import prefs_of, prefs_out

FILTERS = ("high-protein", "budget", "leftovers", "no-cook", "season", "lt-classic")
SORTS = ("fit", "protein", "cost", "time")
SEARCH_LIMIT = 30
HIGH_PROTEIN_G = 30
SEASON_SHARE = 0.5
MEDIA_URL = "/api/fitness/media/exercises/"  # api/media.py; the file name is the catalog's


def meta(ctx: Ctx) -> dict[str, Any]:
    c = ctx.catalog
    return {
        "catalog_version": c.meta.catalog_version,
        "prices_as_of": c.meta.prices_as_of.isoformat(),
        "price_source": c.meta.price_source,
        "shops": [
            {
                "id": s.id,
                "name": s.name,
                "leaflet_url": s.leaflet_url,
                "factor_is_estimate": s.factor_is_estimate,
            }
            for s in c.shops.values()
        ],
        "sections": [{"id": s.id, "name": s.name} for s in c.meta.sections],
        "exclusion_groups": [{"id": g.id, "name": g.name} for g in c.meta.exclusion_groups],
        "slot_labels": c.meta.slot_labels,
    }


def _matches(q: str, *names: str) -> bool:
    """Prefix of the name or of any word in it, accent-insensitive."""
    needle = fold(q.strip())
    for name in names:
        hay = fold(name)
        if hay.startswith(needle) or any(w.startswith(needle) for w in hay.split()):
            return True
    return False


def ingredients(ctx: Ctx, q: str | None) -> dict[str, Any]:
    items = []
    for ing in sorted(ctx.catalog.ingredients.values(), key=lambda i: i.id):
        if ing.retired or (q and not _matches(q, ing.name_lt, ing.name_en)):
            continue
        items.append(
            {
                "id": ing.id,
                "name_lt": ing.name_lt,
                "name_en": ing.name_en,
                "unit": ing.unit,
                "groups": sorted(ing.groups),
                "staple": ing.staple,
                "packs": [{"amount": p.amount, "label": p.label} for p in ing.packs],
            }
        )
        if len(items) >= SEARCH_LIMIT:
            break
    return {"items": items}


def _book(ctx: Ctx, week: str | None) -> PriceBook:
    day = pd.price_day(ctx, week) if week else ctx.today
    return pd.price_book(ctx, day)


def _shop(ctx: Ctx, profile: Profile | None, week: str | None) -> str:
    if profile is None:
        return "maxima" if "maxima" in ctx.catalog.shops else next(iter(ctx.catalog.shops))
    return pd.week_shop(ctx, profile, week or iso_week(ctx.today))


class Cost(NamedTuple):
    per_portion: float
    estimate: bool  # any ingredient priced by the catalog's estimate
    checked_on: date | None  # the oldest fetched shop price among them (None: none fetched)


def cost_per_portion(ctx: Ctx, recipe: Recipe, portions: float, book: PriceBook, shop: str) -> Cost:
    """Rounded amounts for ``portions`` (as the page shows them) priced per unit, / portions."""
    total = 0.0
    estimate = False
    checked: list[date] = []
    for ing_id, amount in batch_amounts(ctx.catalog, recipe, portions):
        ing = ctx.catalog.ingredients[ing_id]
        if ing.staple:
            continue
        r = book.resolved(ing, shop)
        estimate = estimate or r.source == "estimate"
        if r.source == "observed":
            checked.append(r.as_of)
        total += amount / ing.price_divisor * r.unit_price
    return Cost(total / portions, estimate, min(checked, default=None))


def _slot_share(profile: Profile | None, meal_type: str) -> float:
    slots = dict(SLOTS_BY_MEALS[profile.meals_per_day if profile else 4])
    if meal_type == "breakfast":
        return slots.get("breakfast", 0.25)
    if meal_type == "snack":
        return slots.get("snack", 0.15)
    return slots.get(meal_type, 0.30)


def recipes(
    ctx: Ctx,
    q: str | None,
    types: str | None,
    filters: str | None,
    max_min: int | None,
    sort: str,
    slot: str | None,
    week: str | None,
) -> dict[str, Any]:
    c = ctx.catalog
    profile = get_profile(ctx)
    type_list = [t for t in (types or "").split(",") if t]
    if slot:
        type_list = ["snack" if slot.startswith("snack") else slot]
    flt = [f for f in (filters or "").split(",") if f]
    for f in flt:
        if f not in FILTERS:
            fail(422, "bad_filter", f"Unknown filter {f}")
    if sort not in SORTS:
        fail(422, "bad_sort", f"Unknown sort {sort}")
    if week:
        pd.valid_week(week)
    diet = profile.diet if profile else "omnivore"
    groups = exclusion_groups(ctx, profile) if profile else frozenset()
    skip = frozenset(profile.exclude_ingredients) if profile else frozenset()
    book = _book(ctx, week)
    shop = _shop(ctx, profile, week)
    month = (pd.price_day(ctx, week) if week else ctx.today).month
    target = current_target(ctx) if profile else None
    rows: list[tuple[float, dict[str, Any]]] = []
    for r in sorted(c.recipes.values(), key=lambda x: x.id):
        if r.retired or not recipe_allowed(r, diet, groups, skip):
            continue
        if type_list and not set(type_list) & set(r.meal_types):
            continue
        if max_min is not None and r.active_min > max_min:
            continue
        if q and not (_matches(q, r.name_en, r.name_lt, r.short_en) or fold(q) in fold(r.name_en)):
            continue
        n = entry_vector(c, r.id, 1.0, 1.0)
        cost, est, checked_on = cost_per_portion(ctx, r, 1.0, book, shop)
        in_season = r.season_share[month - 1] >= SEASON_SHARE
        checks = {
            "high-protein": n.protein >= HIGH_PROTEIN_G,
            "budget": cost <= BUDGET_EUR,
            "leftovers": r.fridge_days >= 1,
            "no-cook": "no-cook" in r.tags,
            "season": in_season,
            "lt-classic": "lt-classic" in r.tags,
        }
        if not all(checks[f] for f in flt):
            continue
        fit = 0.0
        if target is not None:
            share = _slot_share(profile, type_list[0] if type_list else r.meal_types[0])
            k, p = target.kcal * share, target.protein_g * share
            fit = abs(n.kcal - k) / k + 2 * max(0.0, (p - n.protein) / p)
        rows.append(
            (
                fit,
                {
                    "id": r.id,
                    "short_en": r.short_en,
                    "name_en": r.name_en,
                    "name_lt": r.name_lt,
                    "meal_types": list(r.meal_types),
                    "active_min": r.active_min,
                    "total_min": r.total_min,
                    "kcal": round(n.kcal),
                    "protein_g": round(n.protein),
                    "cost_eur": round(cost, 2),
                    "cost_is_estimate": est,
                    "cost_checked_on": checked_on.isoformat() if checked_on else None,
                    "tags": list(r.tags),
                    "diet": r.diet,
                    "in_season": in_season,
                    "easy": r.easy,
                    "side": r.side,
                    "fridge_days": r.fridge_days,
                },
            )
        )

    def sort_key(x: tuple[float, dict[str, Any]]) -> tuple[float, str]:
        row = x[1]
        value = {
            "fit": round(x[0], 9),
            "protein": -float(row["protein_g"]),
            "cost": float(row["cost_eur"]),
            "time": float(row["active_min"]),
        }[sort]
        return (value, str(row["id"]))

    rows.sort(key=sort_key)
    return {
        "items": [row for _, row in rows],
        "applied": {
            "diet": diet,
            "exclude_groups": list(profile.exclude_groups) if profile else [],
            "exclude_ingredients": list(skip),
        },
        "as_of": c.meta.prices_as_of.isoformat(),
        "shop_id": shop,
    }


def _entry_ref(text: str) -> tuple[date, str]:
    try:
        d, slot = text.split(".", 1)
        return date.fromisoformat(d), slot
    except ValueError:
        fail(422, "bad_entry", "entry must look like 2026-11-26.dinner")


def cook_note(ctx: Ctx, v: pd.EntryView) -> str | None:
    if v.feeds is None:
        return None
    r = v.row
    if r.date == ctx.today:
        when = "tonight" if r.slot == "dinner" else "today"
    else:
        when = f"{WEEKDAY_SHORT[r.date.weekday()]} {r.slot}"
    fd, fs = v.feeds
    return f"{when} and {WEEKDAY_SHORT[fd.weekday()]} {fs}"


def recipe_page(
    ctx: Ctx, recipe_id: str, portions_q: float | None, entry: str | None
) -> dict[str, Any]:
    c = ctx.catalog
    r = c.recipes.get(recipe_id)
    if r is None:
        not_found("recipe")
    profile = get_profile(ctx)
    entry_out = None
    note = None
    portions = portions_q
    week = iso_week(ctx.today)
    if entry:
        day, slot = _entry_ref(entry)
        week = iso_week(day)  # an entry is priced like its week's plan and list
        plan = pd.current_plan(ctx, iso_week(day))
        v = None
        if plan is not None:
            v = next((x for x in pd.views(pd.entries(ctx, plan)) if x.key == (day, slot)), None)
        if v is None:
            not_found("plan entry")
        logs = pd.slot_logs(pd.logs_between(ctx, day, day))
        lg = logs.get((day, slot))
        entry_out = {
            "date": day.isoformat(),
            "slot": slot,
            "kind": v.row.kind,
            "portion": v.portion,
            "cook_portions": v.cook_portions,
            "status": lg.status if lg else "planned",
        }
        note = cook_note(ctx, v) if v.row.kind == "cook" else None
        if portions is None:
            portions = v.cook_portions if v.row.kind == "cook" else v.portion
    portions = portions or 1.0
    if not 0.5 <= portions <= 8:
        fail(422, "bad_portions", "portions must be 0.5-8")
    book = _book(ctx, week)
    shop = _shop(ctx, profile, week)
    cost, est, checked_on = cost_per_portion(ctx, r, portions, book, shop)
    rows = []
    for ing_id, amount in batch_amounts(c, r, portions):
        ing = c.ingredients[ing_id]
        rows.append(
            {
                "id": ing.id,
                "name_lt": ing.name_lt,
                "name_en": ing.name_en,
                "amount": amount,
                "unit": ing.unit,
                "display": format_amount(amount, ing.unit, ing.id),
                "pieces": round(amount / ing.piece_g, 1)
                if ing.piece_g and ing.unit != "pcs"
                else None,
                "staple": ing.staple,
            }
        )
    rows.sort(key=lambda x: bool(x["staple"]))  # staples last ("From the cupboard"), stable order
    per = rounded(entry_vector(c, r.id, 1.0, portions))
    return {
        "recipe": {
            "id": r.id,
            "name_en": r.name_en,
            "name_lt": r.name_lt,
            "short_en": r.short_en,
            "meal_types": list(r.meal_types),
            "active_min": r.active_min,
            "total_min": r.total_min,
            "servings": r.servings,
            "steps": list(r.steps),
            "tags": list(r.tags),
            "fridge_days": r.fridge_days,
            "diet": r.diet,
            "easy": r.easy,
            "retired": r.retired,
        },
        "portions": portions,
        "cook_note": note,
        "ingredients": rows,
        "per_portion": per,
        "cost_per_portion_eur": round(cost, 2),
        "cost_is_estimate": est,
        "cost_checked_on": checked_on.isoformat() if checked_on else None,
        "as_of": c.meta.prices_as_of.isoformat(),
        "shop_id": shop,
        "entry": entry_out,
    }


def exercises(ctx: Ctx, pattern: str | None, equipment: str | None) -> dict[str, Any]:
    have = prog.available_equipment(equipment.split(",")) if equipment else None
    items = []
    for x in sorted(ctx.catalog.exercises.values(), key=lambda e: (e.pattern, e.rank, e.id)):
        if x.retired or (pattern and x.pattern != pattern):
            continue
        if have is not None and not set(x.equipment) <= have:
            continue
        items.append(
            {
                "id": x.id,
                "name_en": x.name_en,
                "name_lt": x.name_lt,
                "pattern": x.pattern,
                "equipment": list(x.equipment),
                "level": x.level,
                "measure": x.measure,
                "load": x.load,
            }
        )
    return {"items": items}


def exercise(ctx: Ctx, exercise_id: str) -> dict[str, Any]:
    x = ctx.catalog.exercises.get(exercise_id)
    if x is None:
        not_found("exercise")
    return {
        "exercise": {
            "id": x.id,
            "name_en": x.name_en,
            "name_lt": x.name_lt,
            "pattern": x.pattern,
            "equipment": list(x.equipment),
            "level": x.level,
            "measure": x.measure,
            "load": x.load,
            "unilateral": x.unilateral,
            "step_kg": x.step_kg,
            "primary_muscles": list(x.primary_muscles),
            "secondary_muscles": list(x.secondary_muscles),
            "cues": list(x.cues),
            "alternatives": list(x.alternatives),
            "next": x.next,
            "prev": x.prev,
            "retired": x.retired,
        },
        "prefs": prefs_out(prefs_of(ctx, exercise_id)),
        "media": exercise_media(ctx, exercise_id),
    }


def exercise_media(ctx: Ctx, exercise_id: str) -> dict[str, Any] | None:
    """The picture (own, or borrowed from the same movement: ``of`` names it), the steps and
    the video link of one exercise. A video the link check found dead is left out. None: the
    exercise has no media entry."""
    item = ctx.catalog.media.items.get(exercise_id)
    if item is None:
        return None
    dead = item.video is not None and media_status.is_dead(ctx.db, ctx.catalog, exercise_id)
    return media_of(ctx.catalog, exercise_id, dead)


def media_of(c: Catalog, exercise_id: str, video_dead: bool = False) -> dict[str, Any] | None:
    """:func:`exercise_media` without the database: the caller says whether the link check
    found the video dead (one ``media_status.dead_ids`` for a whole session)."""
    item = c.media.items.get(exercise_id)
    if item is None:
        return None
    image = None
    found = c.media.picture(exercise_id)
    if found is not None:
        pic, of = found
        other = c.exercises.get(of) if of is not None else None
        image = {
            "url": MEDIA_URL + pic.file,
            "w": pic.w,
            "h": pic.h,
            "alt": pic.alt,
            "shows": pic.shows,
            "of": {"id": other.id, "name_en": other.name_en} if other is not None else None,
        }
    video = None
    if item.video is not None and not video_dead:
        v = item.video
        channel = c.media.channels[v.channel]
        video = {
            "url": v.url,
            "title": v.title,
            "channel": channel.name,
            "channel_url": channel.url,
            "seconds": v.seconds,
        }
    return {
        "image": image,
        "steps": list(item.steps),
        "steps_review": item.steps_review,
        "video": video,
    }


def credits(ctx: Ctx) -> dict[str, Any]:
    """Who made each picture, where it came from, its licence and what we changed."""
    m = ctx.catalog.media
    return {
        "items": [
            {
                "file": r.file,
                "url": MEDIA_URL + r.file,
                "exercise_id": r.exercise_id,
                "title": r.title,
                "author": r.author,
                "source_url": r.source_url,
                "after_url": r.after_url,
                "licence": r.licence,
                "licence_url": r.licence_url,
                "changes": r.changes,
                "fetched_on": r.fetched_on.isoformat(),
            }
            for r in m.credits
        ],
        "licence_url": m.licence_url,
    }
