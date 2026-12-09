"""Meal-plan generator and alternatives on fixed inputs."""

from dataclasses import replace
from datetime import timedelta

import pytest

from homehub_fitness.catalog.loader import default_catalog
from homehub_fitness.catalog.model import Nutrition
from homehub_fitness.engine import mealplan as mp
from homehub_fitness.engine.nutrition import entry_vector
from tests.helpers import MONDAY, WEEK, list_total, plan_input


@pytest.fixture(scope="module")
def example() -> tuple[mp.PlanInput, mp.PlanResult]:
    inp = plan_input()
    return inp, mp.generate(inp)


def test_example_week_hits_macros_and_budget(
    example: tuple[mp.PlanInput, mp.PlanResult],
) -> None:
    inp, res = example
    assert res.key[0] == 0 and res.key[1] == 0
    assert res.warnings == []
    assert len(res.entries) == 28
    assert res.cost <= 55.0
    assert list_total(inp, res.entries) == pytest.approx(res.cost, abs=0.01)
    c = inp.catalog
    cp: dict[tuple[object, str], float] = {}
    for e in res.entries:
        if e.kind == "leftover" and e.leftover_of:
            cp[e.leftover_of] = cp.get(e.leftover_of, 0.0) + e.portion
    for d in WEEK:
        total = Nutrition()
        for e in res.entries:
            if e.day != d or e.recipe_id is None:
                continue
            own = e.leftover_of if e.kind == "leftover" else (e.day, e.slot)
            assert own is not None
            batch = next(x for x in res.entries if (x.day, x.slot) == own)
            total = total + entry_vector(c, e.recipe_id, e.portion, batch.portion + cp.get(own, 0))
        assert abs(total.kcal - 2350) / 2350 <= 0.12  # display rounding stays well under 2 %
        assert total.protein >= 0.88 * 170


def test_leftovers_follow_the_rules(example: tuple[mp.PlanInput, mp.PlanResult]) -> None:
    inp, res = example
    by_key = {(e.day, e.slot): e for e in res.entries}
    leftovers = [e for e in res.entries if e.kind == "leftover"]
    assert 1 <= len(leftovers) <= mp.MAX_LEFTOVERS
    for e in leftovers:
        assert e.slot == "lunch" and e.leftover_of is not None
        cook = by_key[e.leftover_of]
        assert cook.slot == "dinner" and cook.kind == "cook"
        assert cook.day == e.day - timedelta(days=1)
        assert cook.recipe_id == e.recipe_id
        assert inp.catalog.recipes[e.recipe_id or ""].fridge_days >= 1


def test_no_leftovers_without_meal_prep() -> None:
    res = mp.generate(plan_input(meal_prep=False, iterations=100))
    assert all(e.kind == "cook" for e in res.entries)


def test_fixed_entries_stay_and_logged_values_count() -> None:
    base = mp.generate(plan_input(iterations=100))
    keep = [e for e in base.entries if e.day == WEEK[2] and e.kind == "cook"][:2]
    fixed = {
        (e.day, e.slot): mp.FixedEntry("cook", e.recipe_id, e.portion, locked=True) for e in keep
    }
    fixed[(WEEK[3], "breakfast")] = mp.FixedEntry(
        "cook", None, 1.0, nutrition=Nutrition(800, 30, 30, 90, 5), buys=False
    )
    res = mp.generate(plan_input(iterations=100, seed=9, fixed=fixed))
    got = {(e.day, e.slot): e for e in res.entries}
    for e in keep:
        g = got[(e.day, e.slot)]
        assert (g.recipe_id, g.portion, g.locked, g.fixed) == (e.recipe_id, e.portion, True, True)
    assert got[(WEEK[3], "breakfast")].recipe_id is None


def test_current_week_plans_from_today_only() -> None:
    res = mp.generate(plan_input(plan_dates=WEEK[3:], iterations=100))
    assert {e.day for e in res.entries} == set(WEEK[3:])


def test_pool_warnings() -> None:
    inp = plan_input(
        diet="vegetarian",
        exclude_groups=frozenset({"dairy", "egg", "gluten", "soy", "nuts", "peanuts"}),
        max_cook_min=15,
        iterations=50,
    )
    res = mp.generate(inp)
    codes = {str(w["code"]) for w in res.warnings}
    assert codes & {"few_recipes", "no_recipes"}


def test_repeat_caps() -> None:
    res = mp.generate(plan_input(iterations=100))
    cooks: dict[str | None, list[bool]] = {}
    for e in res.entries:
        if e.kind == "cook":
            cooks.setdefault(e.recipe_id, []).append(e.slot in ("breakfast", "snack", "snack1"))
    for rid, bs in cooks.items():  # 3 only when all of them are breakfast/snack
        assert len(bs) <= (3 if all(bs) else 2), rid


def test_seed_changes_the_plan_and_is_deterministic() -> None:
    a = mp.generate(plan_input(seed=5, iterations=100))
    b = mp.generate(plan_input(seed=5, iterations=100))
    c = mp.generate(plan_input(seed=6, iterations=100))
    assert a.entries == b.entries and a.key == b.key
    assert a.entries != c.entries


def test_alternatives_rank_and_explain(example: tuple[mp.PlanInput, mp.PlanResult]) -> None:
    inp, res = example
    dinner = next(e for e in res.entries if e.day == WEEK[2] and e.slot == "dinner")
    alts = mp.alternatives(inp, res.entries, WEEK[2], "dinner", 8)
    assert 1 <= len(alts) <= 8
    assert dinner.recipe_id not in [a.recipe_id for a in alts]
    codes = {"uses", "cheaper", "protein", "season", "leftover", "fit"}
    assert all(a.reason_code in codes and a.reason for a in alts)
    deltas = [(a.key[0], a.key[1], a.key[2]) for a in alts]
    assert deltas == sorted(deltas)
    assert all(inp.catalog.recipes[a.recipe_id].is_main for a in alts)


def test_vegetarian_alternatives_stay_vegetarian() -> None:
    inp = plan_input(diet="vegetarian", iterations=60)
    res = mp.generate(inp)
    for a in mp.alternatives(inp, res.entries, WEEK[1], "dinner", 30):
        assert inp.catalog.recipes[a.recipe_id].diet == "vegetarian"


def test_budget_pressure_moves_cost_down() -> None:
    tight = mp.generate(plan_input(weekly_budget=30.0, iterations=100))
    loose = mp.generate(plan_input(weekly_budget=150.0, iterations=100))
    assert tight.cost <= loose.cost + 1e-9
    assert any(w["code"] == "over_budget_eur" for w in tight.warnings) == (tight.key[1] > 0)


def test_at_home_items_are_not_priced() -> None:
    inp = plan_input(iterations=100)
    res = mp.generate(inp)
    used = {
        i for e in res.entries if e.recipe_id for i in inp.catalog.recipes[e.recipe_id].per_serving
    }
    home = frozenset(sorted(used)[:5])
    res2 = mp.generate(replace(inp, at_home=home))
    assert list_total(replace(inp, at_home=home), res2.entries) == pytest.approx(
        res2.cost, abs=0.01
    )
    _ = MONDAY


def test_three_cooks_only_when_all_are_breakfast_or_snack() -> None:
    """A narrow pool once put one recipe at Thu dinner, Fri breakfast and Fri dinner."""
    c = default_catalog()
    groups = frozenset(g for chip in ("dairy", "nuts", "fish") for g in c.exclusion_map()[chip])
    inp = plan_input(
        diet="vegetarian", exclude_groups=groups, exclude_ingredients=frozenset({"milk"}),
        meals_per_day=3, max_cook_min=20, kcal=1500, protein=220, fat=40, weekly_budget=105.0,
        plan_dates=WEEK[1:], month=10, seed=910827745104, meal_prep=False, iterations=200,
        at_home=frozenset({"zucchini"}),
    )  # fmt: skip
    res = mp.generate(inp)
    cooks: dict[str | None, list[bool]] = {}
    for e in res.entries:
        if e.kind == "cook":
            cooks.setdefault(e.recipe_id, []).append(e.slot in ("breakfast", "snack", "snack1"))
    for rid, bs in cooks.items():
        assert len(bs) <= (3 if all(bs) else 2), (rid, bs)
