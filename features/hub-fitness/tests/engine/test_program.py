"""Program generator: templates, equipment, trimming, A/B, weekdays."""

from datetime import date, timedelta

import pytest

from homehub_fitness.catalog.loader import default_catalog
from homehub_fitness.engine.program import (
    available_equipment,
    est_minutes,
    exercise_alternatives,
    generate_program,
    round_minutes,
    scheduled_day_index,
    trim_to_session,
)


def test_upper_lower_for_four_gym_days_ac37() -> None:
    c = default_catalog()
    p = generate_program(c, 4, [1, 3, 5, 6], ["gym"], "some", 60)
    assert p.template == "upper_lower"
    assert [d.name for d in p.days] == ["Upper A", "Lower A", "Upper B", "Lower B"]
    assert [d.weekday for d in p.days] == [1, 3, 5, 6]
    assert p.warnings == ()


def test_bodyweight_full_body_has_no_equipment_ac37() -> None:
    c = default_catalog()
    p = generate_program(c, 3, [1, 3, 5], ["bodyweight"], "new", 60)
    assert p.template == "full_body"
    for d in p.days:
        for s in d.slots:
            assert c.exercises[s.exercise_id].equipment == ("none",)
    assert [w.code for w in p.warnings] == ["substitute"]  # vertical pull -> a row


@pytest.mark.parametrize("days", [2, 3, 4, 5, 6])
@pytest.mark.parametrize("exp", ["new", "some", "experienced"])
def test_templates_by_days(days: int, exp: str) -> None:
    c = default_catalog()
    wds = list(range(1, days + 1))
    p = generate_program(c, days, wds, ["gym"], exp, 240)
    lift = min(days, 4) if exp == "new" else days
    expected = {2: "full_body", 3: "full_body", 4: "upper_lower", 5: "ppl_ul", 6: "ppl"}[lift]
    assert p.template == expected
    assert len(p.optional_cardio_weekdays) == days - lift
    sets = c.programs.sets[exp]
    for d in p.days:
        for s in d.slots:
            assert s.sets == sets[s.priority]


def test_a_and_b_days_differ() -> None:
    c = default_catalog()
    p = generate_program(c, 4, [1, 2, 4, 5], ["gym"], "some", 240)
    upper_a, upper_b = p.days[0], p.days[2]
    assert {s.exercise_id for s in upper_a.slots}.isdisjoint({s.exercise_id for s in upper_b.slots})


def test_session_length_example_and_trimming() -> None:
    # Lower A for "some": 3/3/2/2/2/2 sets at 180/150/120/75/60/60 s rest = 49.5 min
    assert est_minutes([(3, 180), (3, 150), (2, 120), (2, 75), (2, 60), (2, 60)]) == 49.5
    assert round_minutes(49.5) == 50
    c = default_catalog()
    full = generate_program(c, 4, [1, 2, 4, 5], ["gym"], "experienced", 240)
    short = generate_program(c, 4, [1, 2, 4, 5], ["gym"], "experienced", 45)
    for d_full, d_short in zip(full.days, short.days, strict=True):
        assert est_minutes([(s.sets, s.rest_s) for s in d_short.slots]) <= 45 or all(
            s.sets == 2 for s in d_short.slots if s.priority < 3
        )
        assert len(d_short.slots) <= len(d_full.slots)
        assert [s.order for s in d_short.slots] == list(range(len(d_short.slots)))


def test_trim_order_p3_first_then_p2_then_p1() -> None:
    c = default_catalog()
    p = generate_program(c, 4, [1, 2, 4, 5], ["gym"], "experienced", 240)
    slots = list(p.days[1].slots)
    trimmed = trim_to_session(slots, 30)
    assert all(s.priority < 3 for s in trimmed)
    assert min(s.sets for s in trimmed) >= 2


def test_weekday_mapping_and_three_day_rotation() -> None:
    monday_odd = date(2026, 11, 23)  # ISO week 48 (even)
    monday_even = monday_odd + timedelta(weeks=1)  # week 49 (odd)
    wds = [1, 3, 5]
    odd = [scheduled_day_index(2, wds, monday_even + timedelta(days=i)) for i in (0, 2, 4)]
    even = [scheduled_day_index(2, wds, monday_odd + timedelta(days=i)) for i in (0, 2, 4)]
    assert odd == [0, 1, 0]
    assert even == [1, 0, 1]
    assert scheduled_day_index(2, wds, monday_odd + timedelta(days=1)) is None
    assert scheduled_day_index(4, [1, 3, 5, 6], date(2026, 12, 5)) == 3


def test_equipment_chips() -> None:
    assert available_equipment(["bodyweight"]) == {"none"}
    assert available_equipment(["dumbbells", "bench"]) == {"none", "dumbbell", "bench"}
    assert "rack" in available_equipment(["gym"])


def test_exercise_alternatives_fit_and_own_list_first() -> None:
    c = default_catalog()
    alts = exercise_alternatives(c, "leg-press", ["gym"], "some", {"back-squat"})
    ids = [a.id for a in alts]
    assert "back-squat" not in ids and "leg-press" not in ids
    own = [a for a in c.exercises["leg-press"].alternatives if a in ids]
    assert ids[: len(own)] == own
    for a in alts:
        assert a.pattern in ("squat", c.programs.substitutes.get("squat", "squat"))
    home = exercise_alternatives(c, "push-up", ["bodyweight"], "new", set())
    assert all(a.equipment == ("none",) for a in home)
