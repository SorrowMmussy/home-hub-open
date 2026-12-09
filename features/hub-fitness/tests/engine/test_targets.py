"""Targets, table-driven."""

import pytest

from homehub_fitness.engine.targets import compute_targets, macros


def example(**kw: object) -> dict[str, object]:
    base: dict[str, object] = {
        "sex": "m",
        "age": 36,
        "height_cm": 182,
        "kg": 86,
        "activity": "moderate",
        "goal": "lose",
        "pace": "steady",
    }
    return base | kw


def test_worked_example_and_explanation() -> None:
    t = compute_targets(**example())  # type: ignore[arg-type]
    assert (t.kcal, t.protein_g, t.fat_g, t.carbs_g) == (2350, 170, 70, 260)
    assert round(t.bmr, 1) == 1822.5
    assert round(t.tdee, 1) == 2824.9
    assert round(t.rate_kg_week, 2) == -0.43
    assert round(t.delta) == -473
    assert t.rails == ()
    lines = {line.label: line for line in t.explanation}
    assert lines["BMR (Mifflin–St Jeor)"].value == 1822.5
    assert lines["BMR (Mifflin–St Jeor)"].formula == "10·86 + 6.25·182 − 5·36 + 5"
    assert lines["× activity (moderate)"].value == 2824.9
    assert lines["Daily deficit"].value == -473
    assert lines["Daily target"].value == 2350


def test_female_floor_and_deficit_cap_ac11() -> None:
    t = compute_targets(
        sex="f", age=60, height_cm=160, kg=50, activity="sedentary", goal="lose", pace="faster"
    )
    assert t.kcal == 1200
    assert t.rails == ("deficit_cap", "floor")


def test_deficit_cap_alone() -> None:
    t = compute_targets(**example(activity="sedentary", pace="faster", kg=120))  # type: ignore[arg-type]
    assert "deficit_cap" in t.rails
    assert "floor" not in t.rails
    assert t.delta == pytest.approx(-0.25 * t.tdee)


def test_male_floor() -> None:
    t = compute_targets(
        sex="m", age=70, height_cm=150, kg=45, activity="sedentary", goal="lose", pace="faster"
    )
    assert t.kcal == 1500
    assert "floor" in t.rails


def test_protein_basis_is_capped_above_bmi_27() -> None:
    t = compute_targets(**example(kg=130))  # type: ignore[arg-type]
    basis = 27 * 1.82**2
    assert t.basis_kg == pytest.approx(basis)
    assert t.protein_g == 5 * int(2.0 * basis / 5 + 0.5)


def test_maintain_and_gain() -> None:
    m = compute_targets(**example(goal="maintain"))  # type: ignore[arg-type]
    assert m.delta == 0 and m.kcal == 2820
    g = compute_targets(**example(goal="gain", pace="slow"))  # type: ignore[arg-type]
    assert g.rate_kg_week == pytest.approx(0.0015 * 86)
    assert g.kcal > m.kcal


def test_protein_override() -> None:
    t = compute_targets(**example(protein_g_per_kg=1.6))  # type: ignore[arg-type]
    assert t.protein_g == 140  # 1.6 x 86 = 137.6 -> 140


def test_low_carb_fallback() -> None:
    # fat floor 0.8 x 80 = 64 -> 65 leaves 30 g carbs; fallback: fat = max(48, 55.6) -> 55
    assert macros(1500, 200, 80) == (200, 55, 50)
    # no room at all: carbs never go negative
    assert macros(1200, 220, 110)[2] == 0


def test_explanation_shows_the_cap_and_the_floor() -> None:
    """The 'Why' lines must add up: a capped deficit and the floor say so."""
    t = compute_targets(
        sex="f", age=60, height_cm=160, kg=50, activity="sedentary", goal="lose", pace="faster"
    )
    lines = {line.label: line for line in t.explanation}
    deficit = lines["Daily deficit"]
    # Design v2: no space before "%" in text the screens show.
    assert "capped at 25% of" in deficit.formula
    target = lines["Daily target"]
    assert target.value == 1200 and "raised to the 1,200 kcal floor" in target.formula
    low = compute_targets(
        sex="f", age=40, height_cm=165, kg=65, activity="sedentary", goal="lose", pace="faster",
        protein_g_per_kg=2.2,
    )  # fmt: skip
    fat = {line.label: line for line in low.explanation}["Fat"]
    assert low.fat_g == 45 and "low-carb guard" in fat.formula
