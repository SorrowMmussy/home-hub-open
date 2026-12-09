"""The shipped catalog passes every rule, and every rule catches a break.

The rule tests copy the catalog to a temporary folder, break one thing, and expect the
validator to name it.
"""

import json
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from homehub_fitness.__main__ import main
from homehub_fitness.catalog.loader import (
    DATA_DIR,
    CatalogError,
    default_catalog,
    load_catalog,
    parse_catalog,
)
from homehub_fitness.catalog.model import BUDGET_EUR
from homehub_fitness.catalog.validate import coverage, recipe_cost_per_serving, validate
from homehub_fitness.engine.mealplan import recipe_allowed

Raw = dict[str, Any]


def test_shipped_catalog_is_valid() -> None:
    c = parse_catalog(DATA_DIR)
    assert validate(c, DATA_DIR) == []


def test_counts_meet_the_expansion_targets() -> None:
    c = default_catalog()
    assert sum(not i.retired for i in c.ingredients.values()) >= 150
    assert sum(r.easy and not r.side and not r.retired for r in c.recipes.values()) >= 70
    assert sum(not x.retired for x in c.exercises.values()) >= 100
    assert sorted(c.shops) == ["iki", "lidl", "maxima", "norfa", "rimi"]


def test_ids_lock_lists_every_shipped_id() -> None:
    c = default_catalog()
    for kind in ("ingredients", "recipes", "exercises", "shops"):
        assert set(c.ids_lock[kind]) == set(getattr(c, kind)), kind


def test_research_corrections_are_in() -> None:
    """Corrections to the first catalog, item by item."""
    c = default_catalog()
    ing, rec, ex = c.ingredients, c.recipes, c.exercises
    # 1 structured packs everywhere
    assert all(1 <= len(i.packs) <= 3 for i in ing.values())
    assert [p.amount for p in ing["chicken-breast"].packs] != [1000] or len(
        ing["chicken-breast"].packs
    ) > 1
    # 2 bouillon split, diets derived from groups
    assert "bouillon" not in ing and "bouillon-veg" in ing and "bouillon-chicken" in ing
    assert "poultry" in ing["bouillon-chicken"].groups
    assert rec["lentil-soup"].diet == "vegetarian"
    assert "bouillon-veg" in rec["lentil-soup"].per_serving
    # 3 turkey bolognese uses turkey
    assert "minced-turkey" in rec["turkey-bolognese"].per_serving
    assert "minced-chicken" not in rec["turkey-bolognese"].per_serving
    # 4 curry powder is a staple used by the curry
    assert ing["curry-powder"].staple
    assert "curry-powder" in rec["chicken-curry-light"].per_serving
    # 5-7 times, meal types, fridge days
    assert all(r.active_min <= r.total_min for r in rec.values())
    assert any(len(r.meal_types) > 1 for r in rec.values())
    assert all(0 <= r.fridge_days <= 4 for r in rec.values())
    # 8 fresh-only seasonality, price swings
    assert len(ing["potatoes"].seasonal_months or ()) <= 5
    assert ing["cucumbers"].in_season_price_factor is not None
    # 9 Barbora is not a shop
    assert all("barbora" not in i.shops for i in ing.values())
    # no shop product data ships: estimates only, no product links
    assert all(i.price.is_estimate and not i.links for i in ing.values())
    # 11 side and not-easy kept but out of the generator pool
    assert rec["cold-cabbage-salad"].side
    assert not rec["cepelinai-not-easy"].easy
    # 12 Atwater outliers carry a reason
    assert ing["vinegar-apple"].atwater_exempt
    # 13-16 exercises: patterns, equipment lists, dips, measure and load
    assert ex["dips"].equipment == ("dip-bars",)
    assert set(ex["bench-press"].equipment) == {"barbell", "rack", "bench"}
    assert ex["plank"].measure == "seconds"
    assert ex["push-up"].load == "bodyweight"
    assert all(x.pattern for x in ex.values())


def test_food_calls_of_the_review_food01_to_food04() -> None:
    """Catalog 2026.12.1: four food corrections."""
    c = default_catalog()
    ing, rec = c.ingredients, c.recipes
    # stock cubes may contain gluten and dairy: excluding either hides their 9 recipes
    cubes = {"bouillon-veg", "bouillon-chicken"}
    assert all({"gluten", "dairy"} <= ing[i].groups for i in cubes)
    users = [r for r in rec.values() if cubes & set(r.per_serving)]
    assert len(users) == 9
    for chip in ("gluten", "dairy"):
        groups = frozenset(c.exclusion_map()[chip])
        assert not any(recipe_allowed(r, "omnivore", groups, frozenset()) for r in users), chip
    assert rec["lentil-soup"].diet == "vegetarian"  # dairy is not meat: still vegetarian
    # ready-cooked beets are their own shelf item; raw beets stay for later recipes
    cooked, raw = ing["beetroot-cooked"], ing["beetroot"]
    assert [p.amount for p in cooked.packs] == [500] and not cooked.sold_loose
    assert [p.amount for p in raw.packs] == [1000] and raw.sold_loose and not raw.retired
    assert "virti" in cooked.name_lt.lower() and "virti" not in raw.name_lt.lower()
    with_beets = {r.id for r in rec.values() if "beetroot-cooked" in r.per_serving}
    assert with_beets == {"saltibarsciai", "beet-salad", "herring-beet-salad"}
    assert not any("beetroot" in r.per_serving for r in rec.values())
    # the budget tag means at most BUDGET_EUR a serving (the validator enforces it)
    tagged = [r for r in rec.values() if "budget" in r.tags]
    assert len(tagged) == 35
    assert all(recipe_cost_per_serving(c, r) <= BUDGET_EUR for r in tagged)
    # 200 g of mince a serving is a choice (40+ g protein), not a slip
    for rid in (
        "turkey-bolognese",
        "turkey-buckwheat-skillet",
        "chicken-patties-mash",
        "lazy-cabbage-rolls",
        "chicken-meatballs-tomato",
    ):
        r = rec[rid]
        mince = sum(i.amount for i in r.ingredients if i.id.startswith("minced-"))
        assert (r.servings, mince) == (4, 800) and r.nutrition.protein >= 40, rid


def test_vegetarian_coverage_after_expansion() -> None:
    c = default_catalog()
    veg = coverage(c, "vegetarian")
    assert veg["main"] >= 14 and veg["main_protein"] >= 6 and veg["breakfast"] >= 6


def test_recipes_have_a_positive_cost() -> None:
    c = default_catalog()
    assert all(recipe_cost_per_serving(c, r) > 0 for r in c.recipes.values())


def test_load_catalog_raises_on_errors(tmp_path: Path) -> None:
    folder = _copy(tmp_path)
    _edit(folder, "shops", lambda shops: shops[0].update(price_factor=2.0))
    with pytest.raises(CatalogError) as err:
        load_catalog(folder)
    assert any("price_factor" in e for e in err.value.errors)


def test_cli_validate_catalog(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    assert main(["validate-catalog"]) == 0
    assert capsys.readouterr().out.strip().endswith("OK")
    folder = _copy(tmp_path)
    _edit(folder, "shops", lambda shops: shops[0].update(leaflet_url="http://x.lt"))
    assert main(["validate-catalog", "--dir", str(folder)]) == 1
    assert "leaflet_url" in capsys.readouterr().out


# --- every rule catches its break --------------------------------------------------------------


def _copy(tmp_path: Path) -> Path:
    folder = tmp_path / "catalog"
    shutil.copytree(DATA_DIR, folder)
    return folder


def _edit(folder: Path, name: str, change: Callable[[Any], object]) -> None:
    path = folder / f"{name}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    change(data)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def _by_id(items: list[Raw], item_id: str) -> Raw:
    return next(x for x in items if x["id"] == item_id)


def _ing(item_id: str, **fields: Any) -> tuple[str, Callable[[Any], object]]:
    return "ingredients", lambda d: _by_id(d, item_id).update(fields)


def _rec(item_id: str, **fields: Any) -> tuple[str, Callable[[Any], object]]:
    return "recipes", lambda d: _by_id(d, item_id).update(fields)


def _ex(item_id: str, **fields: Any) -> tuple[str, Callable[[Any], object]]:
    return "exercises", lambda d: _by_id(d, item_id).update(fields)


def _many_staples(d: list[Raw]) -> None:
    r = _by_id(d, "chili-con-carne")
    extra = ["onions", "carrots", "garlic", "potatoes", "rice", "oats", "eggs", "milk", "apples"]
    have = {i["id"] for i in r["ingredients"]}
    r["ingredients"] += [{"id": i, "amount": 10} for i in extra if i not in have]


def _no_vegetarian_breakfasts(d: list[Raw]) -> None:
    for r in d:
        if "breakfast" in r["meal_types"] and r["meal_types"] != ["breakfast"]:
            r["meal_types"] = [m for m in r["meal_types"] if m != "breakfast"]
        elif r["meal_types"] == ["breakfast"]:
            r["retired"] = True


def _drop_locked(d: list[Raw]) -> None:
    d[:] = [x for x in d if x["id"] != "chicken-breast"]


def _retire_core_brace(d: list[Raw]) -> None:
    for x in d:
        if x["pattern"] == "core-brace":
            x["retired"] = True
    for x in d:
        x["alternatives"] = [
            a for a in x["alternatives"] if _by_id(d, a)["pattern"] != "core-brace"
        ]
        for k in ("next", "prev"):
            if x.get(k) and _by_id(d, x[k])["retired"] and not x["retired"]:
                x[k] = None


def _same_rank(d: list[Raw]) -> None:
    _by_id(d, "goblet-squat")["rank"] = _by_id(d, "back-squat")["rank"]


RULES: list[tuple[str, tuple[str, Callable[[Any], object]]]] = [
    ("duplicate id", ("shops", lambda d: d.append(dict(d[0])))),
    ("not kebab-case", _ing("salt", id="Salt_1")),
    ("locked id chicken-breast disappeared", ("ingredients", _drop_locked)),
    ("empty name", _ing("salt", name_en=" ")),
    ("name_lt equals name_en", _ing("salt", name_lt="Salt", name_en="Salt")),
    ("name_lt longer than 34", _ing("salt", name_lt="Druska " * 6)),
    ("unknown unit", _ing("salt", unit="kg")),
    ("pcs needs piece_g", _ing("eggs", piece_g=None)),
    ("needs 1-3 packs", _ing("salt", packs=[])),
    ("pack amount must be > 0", _ing("salt", packs=[{"amount": 0}])),
    ("sold_loose needs loose_step", _ing("potatoes", sold_loose=True, loose_step=None)),
    (
        "price max > 3 x min",
        _ing(
            "salt",
            price={
                "per": "kg",
                "min": 1,
                "max": 9,
                "is_estimate": True,
                "checked_at": "2026-11-01",
                "note": "",
            },
        ),
    ),
    (
        "price needs 0 < min <= max",
        _ing(
            "salt",
            price={
                "per": "kg",
                "min": 2,
                "max": 1,
                "is_estimate": True,
                "checked_at": "2026-11-01",
                "note": "x",
            },
        ),
    ),
    (
        "negative per100",
        _ing("salt", per100={"kcal": 0, "protein": -1, "fat": 0, "carbs": 0, "fiber": 0}),
    ),
    (
        "macros exceed 100",
        _ing("rice-white", per100={"kcal": 400, "protein": 50, "fat": 0, "carbs": 60, "fiber": 0}),
    ),
    (
        "Atwater",
        _ing("rice-white", per100={"kcal": 900, "protein": 7, "fat": 1, "carbs": 77, "fiber": 1}),
    ),
    ("unknown section", _ing("salt", section="garden")),
    ("unknown group", _ing("salt", groups=["vegan"])),
    ("pork/beef/offal items also need the meat group", _ing("chicken-breast", groups=["pork"])),
    ("unknown shop", _ing("salt", shops=["aibe"])),
    ("staple needs keeps_days >= 30", _ing("salt", keeps_days=5)),
    ("seasonal months", _ing("potatoes", seasonal_months=[7, 7, 13])),
    (
        "link host not allowed",
        _ing(
            "chicken-breast",
            links=[{"shop": "maxima", "title": "x", "url": "https://example.com/p"}],
        ),
    ),
    (
        "unknown ingredient",
        _rec("chili-con-carne", ingredients=[{"id": "unobtainium", "amount": 1}]),
    ),
    (
        "amount for",
        _rec(
            "lentil-soup",
            ingredients=[{"id": "lentils-red", "amount": 0}, {"id": "onions", "amount": 100}],
        ),
    ),
    ("non-staple ingredients", ("recipes", _many_staples)),
    ("servings must be 1-6", _rec("lentil-soup", servings=8)),
    ("meal_types", _rec("lentil-soup", meal_types=[])),
    ("active_min <= total_min", _rec("lentil-soup", active_min=50, total_min=40)),
    ("easy recipes need active_min <= 30", _rec("lentil-soup", active_min=40, total_min=60)),
    ("short_en must be", _rec("lentil-soup", short_en="A very long short name for a grid")),
    ("name_lt and name_en required", _rec("lentil-soup", name_lt="")),
    ("needs 2-8 steps", _rec("lentil-soup", steps=["Cook."])),
    ("fridge_days must be 0-4", _rec("lentil-soup", fridge_days=6)),
    ("fish/shellfish recipes keep at most 1 day", _rec("pollock-potato-bake", fridge_days=3)),
    (
        "kcal per serving",
        _rec("lentil-soup", servings=1, ingredients=[{"id": "onions", "amount": 50}]),
    ),
    (
        "needs >= 10 g protein",
        _rec(
            "lentil-soup",
            ingredients=[{"id": "potatoes", "amount": 900}, {"id": "onions", "amount": 200}],
        ),
    ),
    ("diet tags are derived", _rec("lentil-soup", tags=["vegetarian"])),
    ("budget tag needs <= 1.50 EUR a serving", _rec("tuna-pasta", tags=["budget"])),
    ("coverage vegetarian: breakfast", ("recipes", _no_vegetarian_breakfasts)),
    ("unknown pattern", _ex("plank", pattern="twist")),
    ("equipment must be", _ex("plank", equipment=["sofa"])),
    ("'none' cannot be combined", _ex("plank", equipment=["none", "band"])),
    ("not in muscles.json", _ex("plank", primary_muscles=["spleen"])),
    ("used 2 times in pattern squat", ("exercises", _same_rank)),
    ("alternative to itself", _ex("plank", alternatives=["plank"])),
    ("shares neither pattern nor primary group", _ex("plank", alternatives=["calf-raise"])),
    ("has another pattern", _ex("push-up", next="plank")),
    ("external load needs step_kg", _ex("bench-press", step_kg=None)),
    ("slot dropped", ("exercises", _retire_core_brace)),
    ("price_factor outside", ("shops", lambda d: d[0].update(price_factor=1.5))),
    ("leaflet_url must be https", ("shops", lambda d: d[1].update(leaflet_url="http://a.lt"))),
    ("sections must be", ("meta", lambda d: d["sections"].reverse())),
]


@pytest.mark.parametrize(("expected", "mutation"), RULES, ids=[r[0] for r in RULES])
def test_each_rule_catches_its_break(
    tmp_path: Path, expected: str, mutation: tuple[str, Callable[[Any], object]]
) -> None:
    folder = _copy(tmp_path)
    _edit(folder, *mutation)
    try:
        errors = validate(parse_catalog(folder), folder)
    except CatalogError as exc:  # a structural break fails at parse time, which is also fine
        errors = exc.errors
    assert any(expected in e for e in errors), errors[:5]
