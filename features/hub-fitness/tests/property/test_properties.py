"""Property tests, Hypothesis with ``derandomize=True`` and 200 examples.

Profiles: diet x any subset of exclusion groups x budget EUR 20-150 x meals 2-5 x cook time
15-45 x shop x month x first planned day, plus random locked and logged entries.
"""

import itertools
import math
import random
from datetime import date
from typing import Any

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from homehub_fitness.catalog.loader import default_catalog
from homehub_fitness.catalog.model import DIETS, Ingredient, Nutrition, Pack
from homehub_fitness.catalog.validate import EQUIPMENT_PROFILES, diet_allows
from homehub_fitness.engine import mealplan as mp
from homehub_fitness.engine.packs import buy
from homehub_fitness.engine.program import available_equipment, generate_program
from homehub_fitness.engine.shopping import PriceBook, build
from tests.helpers import MONDAY, WEEK, cook_needs, plan_input

CATALOG = default_catalog()
CHIPS = sorted(CATALOG.exclusion_map())
SHOPS = sorted(CATALOG.shops)
PROPS = settings(
    max_examples=200,
    derandomize=True,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large],
)
ITERATIONS = 60  # a fixed count keeps the properties exact and the suite quick


@st.composite
def profiles(draw: st.DrawFn) -> dict[str, Any]:
    meals = draw(st.integers(2, 5))
    slots = [s for s, _ in mp.SLOTS_BY_MEALS[meals]]
    start = draw(st.integers(0, 6))
    locks = draw(
        st.lists(
            st.tuples(
                st.integers(start, 6), st.sampled_from(slots), st.sampled_from(["lock", "log"])
            ),
            max_size=3,
            unique_by=lambda x: (x[0], x[1]),
        )
    )
    return {
        "diet": draw(st.sampled_from(DIETS)),
        "exclude": frozenset(draw(st.sets(st.sampled_from(CHIPS), max_size=len(CHIPS)))),
        "budget": float(draw(st.integers(20, 150))),
        "meals": meals,
        "cook": draw(st.sampled_from([15, 20, 30, 45])),
        "shop": draw(st.sampled_from(SHOPS)),
        "month": draw(st.integers(1, 12)),
        "start": start,
        "seed": draw(st.integers(0, 2**40)),
        "locks": locks,
        "meal_prep": draw(st.booleans()),
    }


def make_input(p: dict[str, Any]) -> mp.PlanInput:
    groups = frozenset(g for chip in p["exclude"] for g in CATALOG.exclusion_map()[chip])
    fixed: dict[tuple[date, str], mp.FixedEntry] = {}
    rng = random.Random(p["seed"])
    recipes = sorted(CATALOG.recipes)
    for day_i, slot, kind in p["locks"]:
        key = (WEEK[day_i], slot)
        if kind == "lock":
            fixed[key] = mp.FixedEntry("cook", rng.choice(recipes), 1.0, locked=True)
        else:
            fixed[key] = mp.FixedEntry(
                "cook",
                None,
                1.0,
                nutrition=Nutrition(rng.randint(0, 900), 30, 20, 50, 3),
                buys=False,
            )
    return plan_input(
        diet=p["diet"],
        exclude_groups=groups,
        weekly_budget=p["budget"],
        meals_per_day=p["meals"],
        max_cook_min=p["cook"],
        shop=p["shop"],
        month=p["month"],
        plan_dates=WEEK[p["start"] :],
        seed=p["seed"],
        fixed=fixed,
        meal_prep=p["meal_prep"],
        iterations=ITERATIONS,
    )


def check_plan(inp: mp.PlanInput, res: mp.PlanResult) -> None:
    """Properties 1 and 5: hard constraints, slot types, portions, leftover links."""
    c = inp.catalog
    planned = set(inp.plan_dates)
    by_key = {(e.day, e.slot): e for e in res.entries}
    few = {str(w["slot"]) for w in res.warnings if w["code"] == "few_recipes"}
    for key, fe in inp.fixed.items():
        got = by_key.get(key)
        assert got is not None and got.fixed
        assert (got.recipe_id, got.portion) == (fe.recipe_id, fe.portion)
    leftovers = 0
    cooks: dict[str | None, list[bool]] = {}
    for e in res.entries:
        assert e.day in planned or e.fixed
        if e.fixed:
            continue
        assert e.portion in mp.PORTIONS
        r = c.recipes[e.recipe_id or ""]
        assert not r.retired and r.easy and not r.side
        assert diet_allows(inp.diet, r.diet)
        assert not r.groups & inp.exclude_groups
        assert r.active_min <= inp.max_cook_min
        pool = mp.SLOT_POOL[e.slot]
        if pool == "main":
            assert r.is_main
        else:
            assert pool in r.meal_types
        if e.kind == "leftover":
            leftovers += 1
            assert inp.meal_prep and e.slot == "lunch" and e.leftover_of is not None
            cook = by_key[e.leftover_of]
            assert cook.kind == "cook" and cook.slot == "dinner"
            assert (e.day - cook.day).days == 1 and cook.recipe_id == e.recipe_id
            assert r.fridge_days >= 1
        else:
            cooks.setdefault(e.recipe_id, []).append(pool != "main")
    assert leftovers <= mp.MAX_LEFTOVERS
    if not few:
        locked = {fe.recipe_id for fe in inp.fixed.values()}
        for rid, bs in cooks.items():  # 3 cooks only when all are breakfast/snack
            if rid not in locked:
                assert len(bs) <= (3 if all(bs) else 2), (rid, bs)


@PROPS
@given(profiles())
def test_generator_properties(p: dict[str, Any]) -> None:
    inp = make_input(p)
    res = mp.generate(inp)
    check_plan(inp, res)  # 1, 5
    again = mp.generate(make_input(p))  # 2: same inputs and seed -> identical plan
    assert again.entries == res.entries and again.key == res.key
    assert res.baseline_key is not None
    if res.baseline_key[:2] == (0, 0):  # 4: the cheap baseline is feasible -> so is the result
        assert res.key[:2] == (0, 0)
    # 6: shopping consistency (bought >= need; generator cost == list total for the same days)
    sl = build(
        CATALOG,
        cook_needs(res.entries, set(inp.plan_dates)),
        {},
        p["shop"],
        [p["shop"]],
        PriceBook(CATALOG, MONDAY, {}),
        {},
    )
    assert all(i.buy.bought >= i.need - 1e-9 for i in sl.items)
    assert math.isclose(sl.total, res.cost, abs_tol=0.011)


def test_different_seeds_stay_valid_and_usually_differ() -> None:
    """3: a new seed gives a valid plan, and >= 1 entry differs in >= 90 % of profiles.

    Drawn from weeks a user would regenerate (3-5 meals, EUR 45-150, cook time >= 30 min).
    Where the budget or macros cannot be met the lexicographic objective has a single best
    answer (the cheapest plan, often the noise-free baseline), so no seed can change it.
    """
    rng = random.Random(42)
    differ = 0
    n = 40
    for _ in range(n):
        p: dict[str, Any] = {
            "diet": rng.choice(DIETS),
            "exclude": frozenset(rng.sample(CHIPS, rng.randint(0, 2))),
            "budget": float(rng.randint(45, 150)),
            "meals": rng.randint(3, 5),
            "cook": rng.choice([30, 45]),
            "shop": rng.choice(SHOPS),
            "month": rng.randint(1, 12),
            "start": rng.randint(0, 3),
            "seed": rng.randint(0, 2**40),
            "locks": [],
            "meal_prep": True,
        }
        a = mp.generate(make_input(p))
        b_inp = make_input(p | {"seed": p["seed"] + 1})
        b = mp.generate(b_inp)
        check_plan(b_inp, b)
        differ += a.entries != b.entries
    assert differ >= 0.9 * n


@PROPS
@given(
    sizes=st.lists(st.integers(1, 20).map(lambda x: x * 50), min_size=1, max_size=3, unique=True),
    prices=st.lists(st.integers(10, 900), min_size=3, max_size=3),
    need=st.integers(1, 3000),
    loose=st.booleans(),
)
def test_packs_are_optimal(sizes: list[int], prices: list[int], need: int, loose: bool) -> None:
    """7: buy() cost equals brute force for needs <= 3 kg."""
    base = CATALOG.ingredients["chicken-breast"]
    from dataclasses import replace

    ing: Ingredient = replace(
        base,
        packs=tuple(Pack(float(s)) for s in sizes),
        sold_loose=loose,
        loose_step=100.0 if loose else None,
    )
    table = {float(s): p / 100 for s, p in zip(sizes, prices, strict=False)}
    b = buy(ing, float(need), 5.0, table)
    assert b.bought >= need
    if loose:
        assert b.bought == math.ceil(need / 100) * 100
        return
    ranges = [range(0, math.ceil(need / s) + 1) for s in sizes]
    best = min(
        sum(n * table[float(s)] for n, s in zip(counts, sizes, strict=True))
        for counts in itertools.product(*ranges)
        if sum(n * s for n, s in zip(counts, sizes, strict=True)) >= need
    )
    assert math.isclose(b.cost, best, abs_tol=1e-6)


CHIP_SETS = ["gym", "dumbbells", "bench", "pullup-bar", "bands", "bodyweight"]


@PROPS
@given(
    equipment=st.lists(st.sampled_from(CHIP_SETS), min_size=1, max_size=6, unique=True),
    exp=st.sampled_from(["new", "some", "experienced"]),
    days=st.integers(2, 6),
    session=st.sampled_from([30, 45, 60, 75, 90]),
)
def test_program_safety(equipment: list[str], exp: str, days: int, session: int) -> None:
    """8: no exercise outside the equipment; every P1 slot filled; nothing dropped."""
    have = available_equipment(equipment)
    p = generate_program(CATALOG, days, list(range(1, days + 1)), equipment, exp, session)
    assert not [w for w in p.warnings if w.code == "dropped"]
    template = CATALOG.programs.templates[p.template]
    for d, t in zip(p.days, template.days, strict=True):
        for s in d.slots:
            assert set(CATALOG.exercises[s.exercise_id].equipment) <= have
        p1 = [s for s in t.slots if s.priority == 1]
        assert len([s for s in d.slots if s.priority == 1]) == len(p1)


def test_program_coverage_profiles_fill_every_p1_slot() -> None:
    for profile in EQUIPMENT_PROFILES:
        for exp in ("new", "some", "experienced"):
            for days in range(2, 7):
                p = generate_program(CATALOG, days, list(range(1, days + 1)), profile, exp, 240)
                assert all(w.code != "dropped" for w in p.warnings)


EXERCISE_IDS = sorted(CATALOG.exercises)
SWAP_TARGETS = [*EXERCISE_IDS, "no-such-exercise"]


@PROPS
@given(
    equipment=st.lists(st.sampled_from(CHIP_SETS), min_size=1, max_size=6, unique=True),
    exp=st.sampled_from(["new", "some", "experienced"]),
    days=st.integers(2, 6),
    session=st.sampled_from([30, 45, 60, 75, 90]),
    swaps=st.dictionaries(
        st.sampled_from(EXERCISE_IDS), st.sampled_from(SWAP_TARGETS), max_size=40
    ),
    data=st.data(),
)
def test_program_with_swaps_stays_safe(
    equipment: list[str],
    exp: str,
    days: int,
    session: int,
    swaps: dict[str, str],
    data: st.DataObject,
) -> None:
    """Remembered swaps, any at all: chains, cycles, dead ends, exercises
    for other equipment. The program never holds an exercise outside the equipment or twice in
    a day, and a swapped-away exercise is there only together with ``swap_ignored``."""
    have = available_equipment(equipment)
    wds = list(range(1, days + 1))
    plain = generate_program(CATALOG, days, wds, equipment, exp, session)
    # Half of the time, aim the swaps at what the program would really pick.
    picked = sorted({s.exercise_id for d in plain.days for s in d.slots})
    aimed = data.draw(st.dictionaries(st.sampled_from(picked), st.sampled_from(SWAP_TARGETS)))
    swaps = swaps | aimed
    p = generate_program(CATALOG, days, wds, equipment, exp, session, swaps=swaps)
    assert (p.template, p.lifting_weekdays, len(p.days)) == (
        plain.template, plain.lifting_weekdays, len(plain.days),
    )  # fmt: skip
    for d in p.days:
        ids = [s.exercise_id for s in d.slots]
        assert len(ids) == len(set(ids))
        for s in d.slots:
            ex = CATALOG.exercises[s.exercise_id]
            assert set(ex.equipment) <= have and not ex.retired
            assert s.rep_lo <= s.rep_hi
        ignored = sum(w.code == "swap_ignored" and w.day_index == d.day_index for w in p.warnings)
        back = [x for x in ids if x in swaps]
        assert len(back) <= ignored, (d.name, back)
    if not swaps:
        assert p == plain
