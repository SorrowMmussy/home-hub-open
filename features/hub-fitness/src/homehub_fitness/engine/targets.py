"""Daily targets: Mifflin-St Jeor, activity, goal pace, macros, rails."""

from dataclasses import dataclass, field

from homehub_fitness.engine.units import round_to

ACTIVITY = {"sedentary": 1.2, "light": 1.375, "moderate": 1.55, "very": 1.725, "extra": 1.9}
LOSE_PACE = {"slow": 0.0025, "steady": 0.005, "faster": 0.0075}
GAIN_PACE = {"slow": 0.0015, "steady": 0.0025, "faster": 0.0025}
PROTEIN_DEFAULT = {"lose": 2.0, "maintain": 1.8, "gain": 1.8}
KCAL_PER_KG = 7700
DEFICIT_CAP = 0.25
SURPLUS_CAP = 0.15
BMI_BASIS = 27


@dataclass(frozen=True)
class Line:
    label: str
    value: float
    unit: str
    formula: str


@dataclass(frozen=True)
class TargetResult:
    kcal: int
    protein_g: int
    fat_g: int
    carbs_g: int
    fibre_g: int
    bmr: float
    tdee: float
    rate_kg_week: float
    delta: float
    basis_kg: float
    rails: tuple[str, ...]
    explanation: tuple[Line, ...] = field(default=())


def goal_rate(goal: str, pace: str, kg: float) -> float:
    """kg a week: lose negative, gain positive, maintain 0."""
    if goal == "lose":
        return -LOSE_PACE[pace] * kg
    if goal == "gain":
        return GAIN_PACE[pace] * kg
    return 0.0


def _fmt(x: float) -> str:
    text = f"{x:,.2f}".rstrip("0").rstrip(".")
    return text.replace("-", "−")


def bmr(sex: str, kg: float, cm: float, age: int) -> float:
    return 10 * kg + 6.25 * cm - 5 * age + (5 if sex == "m" else -161)


def macros(kcal: int, protein: float, basis_kg: float) -> tuple[int, int, int]:
    """(protein, fat, carbs) g from the kcal target: fat floor, carbs the rest, low-carb guard."""
    p = round_to(protein, 5)
    fat = round_to(max(0.8 * basis_kg, 0.25 * kcal / 9), 5)
    carbs = round_to((kcal - 4 * p - 9 * fat) / 4, 5)
    if carbs < 50:
        fat = round_to(max(0.6 * basis_kg, (kcal - 4 * p - 200) / 9), 5)
        carbs = max(0.0, round_to((kcal - 4 * p - 9 * fat) / 4, 5))
    return int(p), int(fat), int(carbs)


def compute_targets(
    *,
    sex: str,
    age: int,
    height_cm: float,
    kg: float,
    activity: str,
    goal: str,
    pace: str,
    protein_g_per_kg: float | None = None,
) -> TargetResult:
    b = bmr(sex, kg, height_cm, age)
    factor = ACTIVITY[activity]
    tdee = b * factor
    rate = goal_rate(goal, pace, kg)
    raw_delta = rate * KCAL_PER_KG / 7
    delta = min(max(raw_delta, -DEFICIT_CAP * tdee), SURPLUS_CAP * tdee)
    rails: list[str] = []
    if delta > raw_delta:
        rails.append("deficit_cap")
    elif delta < raw_delta:
        rails.append("surplus_cap")
    kcal_raw = tdee + delta
    floor = 1500 if sex == "m" else 1200
    if kcal_raw < floor:
        kcal_raw = floor
        rails.append("floor")
    kcal = int(round_to(kcal_raw, 10))
    basis = min(kg, BMI_BASIS * (height_cm / 100) ** 2)
    g_per_kg = protein_g_per_kg or PROTEIN_DEFAULT[goal]
    protein, fat, carbs = macros(kcal, g_per_kg * basis, basis)
    fibre = int(round_to(max(25, 14 * kcal / 1000), 1))
    sign = "+" if sex == "m" else "−"
    # The "why" lines must add up when a rail moved the numbers.
    delta_how = f"{_fmt(round(rate, 2))} × 7,700 / 7"
    if "deficit_cap" in rails:
        delta_how += f" = {_fmt(round(raw_delta))}, capped at {DEFICIT_CAP * 100:g}% of TDEE"
    elif "surplus_cap" in rails:
        delta_how += f" = {_fmt(round(raw_delta))}, capped at {SURPLUS_CAP * 100:g}% of TDEE"
    target_how = f"{_fmt(round(tdee, 1))} {'−' if delta < 0 else '+'} {_fmt(abs(round(delta)))}" + (
        f" = {_fmt(round(tdee + delta))}, raised to the {floor:,} kcal floor"
        if "floor" in rails
        else ", rounded to 10"
    )
    fat_std = round_to(max(0.8 * basis, 0.25 * kcal / 9), 5)
    fat_how = f"max(0.8 × {_fmt(round(basis, 1))} kg, 25% of kcal / 9)"
    if fat != fat_std:
        fat_how = (
            f"low-carb guard: max(0.6 × {_fmt(round(basis, 1))} kg,"
            f" ({kcal} − 4·{protein} − 200) / 9)"
        )
    lines = [
        Line(
            "BMR (Mifflin–St Jeor)",
            round(b, 1),
            "kcal",
            f"10·{_fmt(kg)} + 6.25·{_fmt(height_cm)} − 5·{age} {sign} {5 if sex == 'm' else 161}",
        ),
        Line(f"× activity ({activity})", round(tdee, 1), "kcal", f"{_fmt(b)} × {factor}"),
        Line(
            "Goal pace",
            round(rate, 2),
            "kg/week",
            f"{goal} {pace}" if goal != "maintain" else "maintain",
        ),
        Line(
            "Daily deficit" if delta < 0 else "Daily surplus",
            round(delta),
            "kcal",
            delta_how,
        ),
        Line(
            "Daily target",
            kcal,
            "kcal",
            target_how,
        ),
        Line("Protein", protein, "g", f"{_fmt(g_per_kg)} g/kg × {_fmt(round(basis, 1))} kg"),
        Line("Fat", fat, "g", fat_how),
        Line("Carbs", carbs, "g", f"({kcal} − 4·{protein} − 9·{fat}) / 4"),
        Line("Fibre (goal)", fibre, "g", "max(25, 14 g per 1,000 kcal)"),
    ]
    return TargetResult(
        kcal=kcal,
        protein_g=protein,
        fat_g=fat,
        carbs_g=carbs,
        fibre_g=fibre,
        bmr=b,
        tdee=tdee,
        rate_kg_week=rate,
        delta=delta,
        basis_kg=basis,
        rails=tuple(rails),
        explanation=tuple(lines),
    )


def fibre_goal(kcal: int) -> int:
    return int(round_to(max(25, 14 * kcal / 1000), 1))
