"""Programs, meal plans and lists as bot text: pure, escaped, the Hub's numbers."""

from datetime import date
from typing import Any

import pytest

from homehub_fitness.bot import render_plans as rp

EVIL = '<script>alert("x")</script> & <b>'


@pytest.mark.parametrize(
    ("fn", "value", "want"),
    [
        (rp.kcal, 2347, "2,350 kcal"),
        (rp.kcal, 2344.9, "2,340 kcal"),
        (rp.kcal, 1204, "1,200 kcal"),
        (rp.grams, 170.4, "170 g"),
        (rp.grams, 1234, "1,234 g"),
        (rp.money, 47.8, "€47.80"),
        (rp.money, -3.5, "−€3.50"),
        (rp.approx, 7.49, "≈ €7.49"),
        (rp.minutes, 25, "25 min"),
        (rp.minutes, 70, "1 h 10 min"),
        (rp.minutes, 120, "2 h"),
        (rp.about_minutes, 53, "about 55 min"),
        (rp.about_minutes, 52, "about 50 min"),
        (rp.rest_text, 180, "rest 3 min"),
        (rp.rest_text, 90, "rest 90 s"),
        (rp.rest_text, 150, "rest 2:30"),
        (rp.int_text, -1234, "−1,234"),
    ],
)
def test_numbers_as_the_hub_writes_them(fn: Any, value: float, want: str) -> None:
    assert fn(value) == want


def test_money_in_whole_euros_and_estimates() -> None:
    assert rp.money(52.4, cents=False) == "€52"
    assert rp.approx(12.0, estimate=False) == "€12.00"
    assert rp.num(82.50) == "82.5" and rp.num(80.0) == "80" and rp.num(-0.44) == "−0.4"


def test_reps_and_sets() -> None:
    assert rp.reps_text(3, 5, 8) == "3 × 5–8"
    assert rp.reps_text(3, 10, 10) == "3 × 10"
    assert rp.reps_text(3, 30, 45, "seconds") == "3 × 30–45 s"


def test_long_messages_are_split() -> None:
    lines = [f"line {n}: " + "x" * 90 for n in range(200)]
    text = "\n".join(lines)
    parts = rp.split(text)
    assert len(parts) > 1
    assert all(len(p) <= rp.LIMIT for p in parts)
    assert "\n".join(parts).split("\n") == lines  # nothing lost, cut at line breaks only
    one = "y" * 9000
    hard = rp.split(one)
    assert [len(p) for p in hard] == [4000, 4000, 1000] and "".join(hard) == one
    assert rp.split("short") == ["short"]
    packed = rp.join_chunks(["a" * 3000, "b" * 3000, "c" * 10])
    assert packed == ["a" * 3000, "b" * 3000 + "\n\n" + "c" * 10]


def _page(**recipe: Any) -> dict[str, Any]:
    base = {
        "id": "r1", "name_en": EVIL, "name_lt": EVIL, "short_en": "x", "active_min": 20,
        "total_min": 35, "servings": 4, "steps": [EVIL, "Serve."], "tags": ["meal-prep"],
        "fridge_days": 3, "retired": False,
    }  # fmt: skip
    return {
        "recipe": base | recipe,
        "portions": 2.0,
        "cook_note": EVIL,
        "ingredients": [
            {"id": "a", "name_lt": EVIL, "name_en": "Oats", "display": "160 g", "staple": False},
            {
                "id": "salt",
                "name_lt": "Druska",
                "name_en": "Salt",
                "display": "to taste",
                "staple": True,
            },
        ],
        "per_portion": {"kcal": 512, "protein_g": 31, "fat_g": 12, "carbs_g": 60},
        "cost_per_portion_eur": 1.234,
        "cost_is_estimate": True,
        "entry": {"date": "2026-11-30", "slot": "dinner"},
    }


def test_recipe_text_is_escaped() -> None:
    out = rp.recipe(_page())
    assert "<script>" not in out and "</script>" not in out
    assert "&lt;script&gt;" in out and "&amp;" in out
    assert out.count("<b>") == out.count("</b>")  # only the bot's own tags
    assert "Per your portion: 510 kcal · 31 g protein · 12 g fat · 60 g carbs" in out
    assert "20 min active · 15 min more to cook · keeps 3 days · good for meal prep" in out
    assert "≈ €1.23 a portion" in out
    assert "<b>From the cupboard</b>\n• Druska (Salt): to taste" in out
    assert "recipe as written (4 portions)" in out


def test_program_day_and_header() -> None:
    day = {
        "weekday": 1, "name": "Upper A", "est_min": 55,
        "slots": [
            {"exercise_id": "bench-press", "name_en": "Bench press", "sets": 3, "rep_lo": 5,
             "rep_hi": 8, "rest_s": 180},
            {"exercise_id": "plank", "name_en": EVIL, "sets": 3, "rep_lo": 30, "rep_hi": 45,
             "rest_s": 60},
        ],
    }  # fmt: skip
    out = rp.program_day(day, {"plank": "seconds"})
    assert out.split("\n") == [
        "<b>Mon · Upper A</b> · about 55 min",
        "1. Bench press: 3 × 5–8, rest 3 min",
        f"2. {rp.esc(EVIL)}: 3 × 30–45 s, rest 1 min",
    ]
    p = {"name": "Upper / lower", "days_per_week": 4, "equipment": ["gym"],
         "starts_on": "2026-12-07", "optional_cardio_weekdays": [6]}  # fmt: skip
    head = rp.program_header(p, date(2026, 11, 30), equipment={"gym": "Gym"})
    assert head.split("\n") == [
        "<b>Upper / lower</b> · 4 days a week · Gym",
        "Starts Mon 7 Dec",
        "Optional cardio on Sat: walk or cycle 30–45 min.",
    ]


def _entry(slot: str, name: str, kcal: int, protein: int, **extra: Any) -> dict[str, Any]:
    return {"slot": slot, "slot_label": slot.title(), "short_en": name, "recipe_id": "r",
            "kind": "cook", "portion": 1.0, "kcal": kcal, "protein_g": protein,
            "log": None} | extra  # fmt: skip


def test_plan_week_and_day() -> None:
    plan: dict[str, Any] = {
        "week": "2026-W49",
        "targets": {"kcal": 2350, "protein_g": 170},
        "targets_changed_since": None,
        "days": [
            {"date": "2026-11-30", "kcal": 2347, "protein_g": 168, "flags": [],
             "gap": {"kcal": -3, "protein_g": -2},
             "entries": [_entry("breakfast", EVIL, 512, 30),
                         _entry("dinner", "Curry", 700, 45, kind="leftover",
                                log={"status": "eaten"})]},
            {"date": "2026-12-01", "kcal": 0, "protein_g": 0, "flags": [], "gap": {},
             "entries": []},
        ],
        "summary": {"cost_eur": 47.8, "budget_eur": 45, "over_budget_eur": 2.8,
                    "estimate": True},
    }  # fmt: skip
    out = rp.plan_week(plan)
    assert out.startswith("<b>Meals · week 49</b> · 30 Nov – 30 Nov")
    assert "<b>Mon 30 Nov</b> · 2,350 kcal · 168 g protein" in out
    assert "Tue 1 Dec" not in out  # a day with nothing planned is left out
    assert f"• Breakfast: {rp.esc(EVIL)}" in out
    assert "• ✓ Dinner: Curry (leftovers)" in out
    assert "Week ≈ €47.80 · budget €45 · over by €2.80" in out
    day = rp.plan_day(plan["days"][0] | {"flags": ["under", "protein_short"],
                                         "gap": {"kcal": -250, "protein_g": -20}})  # fmt: skip
    assert "Breakfast" in day and "512" not in day and "510 kcal" in day
    assert "250 kcal under your target." in day and "20 g protein short." in day


def test_shopping_lithuanian_first_in_shop_order() -> None:
    item = {"ingredient_id": "oats", "name_lt": "Avižiniai dribsniai", "name_en": "Oats",
            "need": 500.0, "unit": "g", "piece_g": None, "bought": 500.0, "price_eur": 1.29,
            "price_source": "estimate", "packs": [{"amount": 500.0, "count": 1, "label": "500 g"}],
            "checked": False, "at_home": False, "no_longer_needed": False}  # fmt: skip
    banana = item | {"ingredient_id": "banana", "name_lt": "Bananai", "name_en": "Bananas",
                     "unit": "pcs", "packs": [], "bought": 6.0, "price_eur": 1.1,
                     "price_source": "owner"}  # fmt: skip
    egg = item | {"ingredient_id": "egg", "name_lt": "Ąžuolas <i>", "name_en": "Test",
                  "checked": True}  # fmt: skip
    potato = item | {"ingredient_id": "potato", "name_lt": "Bulvės", "name_en": "Potatoes"}
    out = {
        "week": "2026-W49",
        "shop_id": "lidl",
        "shops": [{"shop_id": "lidl", "name": "Lidl"}],
        "totals": {"to_buy_eur": 47.8, "items": 3, "checked": 1},
        "sections": [
            {"id": "produce", "name": "Fruit & veg", "items": [banana]},
            {"id": "dry", "name": "Dry goods", "items": [potato, item, egg]},
            {"id": "frozen", "name": "Frozen", "items": [item | {"need": 0.0}]},
        ],
        "cupboard": [{"name_en": "Salt", "buy_staple": False}],
        "at_home": [],
    }
    text = "\n\n".join(rp.shopping(out))
    assert "At Lidl (estimate): ≈ €47.80" in text
    assert text.index("Fruit &amp; veg") < text.index("Dry goods")
    assert "Frozen" not in text  # nothing to buy there
    assert "• Bananai · Bananas: 6 pcs, €1.10" in text  # an owner price has no ≈
    assert "• Avižiniai dribsniai · Oats: 1 × 500 g, ≈ €1.29" in text
    # Lithuanian order: a, ą, b (by code points "Bulvės" would come before "Ąžuolas")
    assert text.index("Avižiniai") < text.index("Ąžuolas") < text.index("Bulvės")
    assert "✓ Ąžuolas &lt;i&gt;" in text
    assert "From the cupboard: Salt." in text


def test_today_and_targets() -> None:
    today = {
        "date": "2026-11-30",
        "targets": {"kcal": 2350, "protein_g": 170},
        "eaten": {"kcal": 512, "protein_g": 30},
        "meals": [_entry("breakfast", "Oats", 512, 30, status="eaten")],
        "extras": [],
        "workout": {"state": "planned", "name": "Upper A", "exercises": 5, "est_min": 55},
        "has_plan": True,
    }
    out = rp.today(today)
    assert "Eaten 510 of 2,350 kcal · 30 of 170 g protein" in out
    assert "• ✓ Breakfast: Oats · 510 kcal · 30 g protein" in out
    assert "Workout: Upper A · 5 exercises · about 55 min" in out
    t = {"current": {"kcal": 1200, "protein_g": 90, "fat_g": 40, "carbs_g": 120},
         "explanation": [{"label": EVIL, "value": 1046.5, "unit": "kcal", "formula": "10 × kg"}],
         "rails": ["deficit_cap", "floor"]}  # fmt: skip
    text = rp.targets(t)
    assert "the safe minimum without a doctor" in text
    assert f"• {rp.esc(EVIL)}: 1,047 kcal · 10 × kg" in text  # half up, as Math.round
    assert "<script>" not in text
