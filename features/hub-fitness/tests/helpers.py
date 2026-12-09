"""Shared helpers for engine tests: plan inputs for the example user (synthetic)."""

from dataclasses import replace
from datetime import date, timedelta
from functools import cache
from typing import Any

from homehub_fitness.catalog.loader import default_catalog
from homehub_fitness.catalog.model import Catalog, Link
from homehub_fitness.engine import mealplan as mp
from homehub_fitness.engine.shopping import CookNeed, PriceBook, build

MONDAY = date(2026, 11, 30)
WEEK = [MONDAY + timedelta(days=i) for i in range(7)]

LINKED = 132  # ingredients with made-up shop pages in linked_catalog
UNPINNED = {"broccoli", "buttermilk", "cauliflower", "celery", "kefir"}  # only in another unit


@cache
def linked_catalog() -> Catalog:
    """The shipped catalog (it has no shop links) with made-up Maxima pages for the price import:
    each linked ingredient has a page in another unit first, then two in its price unit at the
    catalog midpoint; the ``UNPINNED`` ones have only the first."""
    c = default_catalog()
    ingredients = dict(c.ingredients)
    for ing_id in sorted(ingredients)[:LINKED]:
        ing = ingredients[ing_id]
        per, price = ing.price.per, round(ing.price.mid, 2)
        other = "kg" if per != "kg" else "pc"
        url = f"https://barbora.lt/p/test-{ing_id}"
        links = [Link("maxima", "Test product", f"{url}-other-unit", price, price, other)]
        if ing_id not in UNPINNED:
            links.append(Link("maxima", "Test product", url, price, price, per))
            links.append(Link("maxima", "Test product", f"{url}-2", 2 * price, price, per))
        ingredients[ing_id] = replace(ing, links=tuple(links))
    return replace(c, ingredients=ingredients, cache={})


def plan_input(**kw: Any) -> mp.PlanInput:
    c = default_catalog()
    shop = kw.pop("shop", "lidl")
    book = PriceBook(c, MONDAY, {})
    at_home = kw.get("at_home", frozenset())
    _ = at_home
    values: dict[str, Any] = {
        "catalog": c,
        "kcal": 2350,
        "protein": 170,
        "fat": 70,
        "meals_per_day": 4,
        "week_dates": WEEK,
        "plan_dates": WEEK,
        "diet": "omnivore",
        "weekly_budget": 55.0,
        "prices": {i: book.table(ing, shop) for i, ing in c.ingredients.items()},
        "month": 12,
        "seed": 1,
        "max_cook_min": 30,
    }
    return mp.PlanInput(**(values | kw))


def cook_needs(entries: list[mp.PlanEntry], days: set[date] | None = None) -> list[CookNeed]:
    lo: dict[tuple[date, str], float] = {}
    for e in entries:
        if e.kind == "leftover" and e.leftover_of:
            lo[e.leftover_of] = lo.get(e.leftover_of, 0.0) + e.portion
    return [
        CookNeed(e.recipe_id, e.portion + lo.get((e.day, e.slot), 0.0), e.day)
        for e in entries
        if e.kind == "cook" and e.recipe_id and (days is None or e.day in days)
    ]


def list_total(inp: mp.PlanInput, entries: list[mp.PlanEntry], shop: str = "lidl") -> float:
    c = inp.catalog
    days = set(inp.plan_dates)
    states = {i: _home() for i in inp.at_home}
    sl = build(c, cook_needs(entries, days), states, shop, [shop], PriceBook(c, MONDAY, {}), {})
    return sl.total


def _home() -> Any:
    from homehub_fitness.engine.shopping import ItemState

    return ItemState(at_home=True)
