"""Swap options, the generator with remembered swaps, the break rule."""

from datetime import date, timedelta
from itertools import pairwise

import pytest

from homehub_fitness.catalog.loader import default_catalog
from homehub_fitness.catalog.model import LEVELS, Exercise
from homehub_fitness.engine import progression as pg
from homehub_fitness.engine.program import (
    LEVEL_OF,
    MUSCLE_MAX,
    SAME_MAX,
    ProgramPlan,
    apply_swaps,
    available_equipment,
    eligible,
    exercise_alternatives,
    generate_program,
    main_group,
    swap_end,
    swap_options,
)

GYM = ["gym"]
D0 = date(2026, 11, 2)


def ids(options: list[tuple[Exercise, str]], tier: str | None = None) -> list[str]:
    return [x.id for x, t in options if tier is None or t == tier]


def exercises_of(plan: ProgramPlan) -> list[list[str]]:
    return [[s.exercise_id for s in d.slots] for d in plan.days]


# --- options ----------------------------------------------------------------------------------


def test_options_same_movement_first_then_same_muscle() -> None:
    c = default_catalog()
    options = swap_options(c, "back-squat", GYM, "experienced", set())
    tiers = [t for _, t in options]
    assert tiers == sorted(tiers, key=["same", "muscle"].index)  # every "same" before "muscle"
    same, muscle = ids(options, "same"), ids(options, "muscle")
    assert 0 < len(same) <= SAME_MAX and 0 < len(muscle) <= MUSCLE_MAX
    # Tier "same" is today's list: the exercise's own alternatives first, then by rank.
    assert (
        same
        == [x.id for x in exercise_alternatives(c, "back-squat", GYM, "experienced", set())][
            :SAME_MAX
        ]
    )
    assert same[:3] == list(c.exercises["back-squat"].alternatives)
    squat = c.exercises["back-squat"]
    movement = {squat.pattern, c.programs.substitutes.get(squat.pattern, squat.pattern)}
    for xid in muscle:  # another movement, the same main muscle group, the same type
        x = c.exercises[xid]
        assert x.pattern not in movement
        assert main_group(c, x) == main_group(c, squat) == "quads"
        assert x.type == squat.type
    ranks = [(c.exercises[x].rank, x) for x in muscle]
    assert ranks == sorted(ranks)
    assert "back-squat" not in same + muscle and len(set(same + muscle)) == len(same + muscle)


def test_an_exercise_without_a_tracked_muscle_has_the_same_tier_only() -> None:
    c = default_catalog()
    loose = [x for x in c.exercises.values() if main_group(c, x) is None]
    assert loose  # cardio and mobility
    for x in loose:
        assert all(t == "same" for _, t in swap_options(c, x.id, GYM, "experienced", set()))


@pytest.mark.parametrize("equipment", [["gym"], ["dumbbells", "bench"], ["bodyweight"], ["bands"]])
@pytest.mark.parametrize("level", ["new", "some", "experienced"])
def test_options_fit_equipment_and_level(equipment: list[str], level: str) -> None:
    c = default_catalog()
    have = available_equipment(equipment)
    seen = 0
    for ex in c.exercises.values():
        for x, _ in swap_options(c, ex.id, equipment, level, set(), None, None, None):
            assert set(x.equipment) <= have, (ex.id, x.id)
            assert LEVELS.index(x.level) <= LEVEL_OF[level], (ex.id, x.id)
            assert not x.retired and x.id != ex.id
            seen += 1
    assert seen > 0


def test_options_leave_out_the_day_and_what_was_swapped_away() -> None:
    c = default_catalog()
    full = ids(swap_options(c, "back-squat", GYM, "experienced", set(), None, None, None))
    in_day, away = full[0], full[1]
    left = ids(swap_options(c, "back-squat", GYM, "experienced", {in_day}, {away: "x"}, None, None))
    assert in_day not in left and away not in left
    assert left == [x for x in full if x not in (in_day, away)]
    # The caps count what is offered: a hidden option frees its place for the next one.
    capped = ids(swap_options(c, "back-squat", GYM, "experienced", set(), {full[0]: "x"}), "same")
    assert capped == [x for x in full if x != full[0]][:SAME_MAX]


# --- the generator ----------------------------------------------------------------------------


def test_no_swaps_and_empty_swaps_are_the_same_program() -> None:
    c = default_catalog()
    plain = generate_program(c, 4, [1, 3, 5, 6], GYM, "some", 60)
    assert generate_program(c, 4, [1, 3, 5, 6], GYM, "some", 60, swaps={}) == plain
    # A swap of an exercise the program never picks changes nothing either.
    unused = {"goblet-squat": "dumbbell-squat"}
    assert generate_program(c, 4, [1, 3, 5, 6], GYM, "some", 60, swaps=unused) == plain


def test_a_swap_replaces_in_place_and_moves_no_other_pick() -> None:
    c = default_catalog()
    plain = generate_program(c, 4, [1, 3, 5, 6], GYM, "some", 60)
    assert exercises_of(plain)[0][0] == "bench-press"
    swapped = generate_program(
        c, 4, [1, 3, 5, 6], GYM, "some", 60, swaps={"bench-press": "dumbbell-bench-press"}
    )
    before, after = exercises_of(plain), exercises_of(swapped)
    assert after[0][0] == "dumbbell-bench-press"
    diff = [
        (d, i)
        for d, day in enumerate(before)
        for i, x in enumerate(day)
        if after[d][i] != x
    ]  # fmt: skip
    assert diff == [(0, 0)]  # only that slot: no later pick of the pattern moved
    assert all("bench-press" not in day for day in after)
    assert swapped.warnings == plain.warnings
    slot = swapped.days[0].slots[0]
    assert (slot.sets, slot.rep_lo, slot.rep_hi, slot.rest_s) == (
        plain.days[0].slots[0].sets,
        plain.days[0].slots[0].rep_lo,
        plain.days[0].slots[0].rep_hi,
        plain.days[0].slots[0].rest_s,
    )


def test_a_swap_to_a_timed_exercise_takes_the_seconds_range() -> None:
    c = default_catalog()
    plain = generate_program(c, 3, [1, 3, 5], ["bodyweight"], "new", 60)
    slot = next(s for d in plain.days for s in d.slots if s.exercise_id == "plank")
    assert (slot.rep_lo, slot.rep_hi) == (30, 60)
    swapped = generate_program(
        c, 3, [1, 3, 5], ["bodyweight"], "new", 60, swaps={"plank": "dead-bug"}
    )
    slot = next(s for d in swapped.days for s in d.slots if s.exercise_id == "dead-bug")
    assert (slot.rep_lo, slot.rep_hi) == (10, 15)


def test_one_exercise_is_never_twice_in_a_day_after_a_swap() -> None:
    c = default_catalog()
    for level in ("new", "some", "experienced"):
        for days in (2, 3, 4, 5, 6):
            plain = generate_program(c, days, list(range(1, days + 1)), GYM, level, 90)
            picked = sorted({x for day in exercises_of(plain) for x in day})
            # Swap every picked exercise for the first option that is also picked somewhere.
            swaps: dict[str, str] = {}
            for xid in picked:
                options = ids(swap_options(c, xid, GYM, level, set(), None, None, None))
                target = next((o for o in options if o in picked and o not in swaps), None)
                if target is not None and target not in swaps.values():
                    swaps[xid] = target
            assert swaps
            plan = generate_program(c, days, list(range(1, days + 1)), GYM, level, 90, swaps=swaps)
            for day in exercises_of(plan):
                assert len(day) == len(set(day)), (level, days, day)


def test_swap_chains_are_followed_and_cycles_dropped() -> None:
    c = default_catalog()
    have = available_equipment(GYM)
    chain = {"bench-press": "dumbbell-bench-press", "dumbbell-bench-press": "machine-chest-press"}
    assert swap_end(c, "bench-press", chain, have) == "machine-chest-press"
    cycle = {"bench-press": "dumbbell-bench-press", "dumbbell-bench-press": "bench-press"}
    assert swap_end(c, "bench-press", cycle, have) is None
    assert swap_end(c, "bench-press", {"bench-press": "bench-press"}, have) is None
    assert swap_end(c, "bench-press", {"bench-press": "no-such-exercise"}, have) is None
    # A replacement that needs equipment the member no longer has is a misfit.
    home = available_equipment(["dumbbells", "bench"])
    assert swap_end(c, "push-up", {"push-up": "machine-chest-press"}, home) is None
    # Six hops is one too many.
    names = ["bench-press", "dumbbell-bench-press", "machine-chest-press", "push-up",
             "incline-dumbbell-press", "incline-bench-press", "floor-press"]  # fmt: skip
    long = dict(pairwise(names))
    assert swap_end(c, names[0], long, have) is None
    assert swap_end(c, names[1], long, have) == "floor-press"


def test_apply_swaps_keeps_duplicates_and_drops_dead_ends() -> None:
    c = default_catalog()
    have = available_equipment(GYM)
    pool = eligible(c, "h-push", have, 1)
    first, second = pool[0].id, pool[1].id
    out = apply_swaps(pool, {first: second}, c, have)
    assert [x.id for x in out[:2]] == [second, second] and len(out) == len(pool)
    assert [x.id for x in out[2:]] == [x.id for x in pool[2:]]
    out = apply_swaps(pool, {first: "no-such-exercise"}, c, have)
    assert [x.id for x in out] == [x.id for x in pool[1:]]  # a drop moves later picks up by one


def test_a_replacement_above_the_level_is_kept() -> None:
    """The member chose it at a higher level, then lowered the level: it stays their choice."""
    c = default_catalog()
    plain = generate_program(c, 4, [1, 2, 4, 5], GYM, "new", 60)
    first = plain.days[0].slots[0].exercise_id
    harder = next(
        x
        for x in exercise_alternatives(c, first, GYM, "experienced", set())
        if LEVELS.index(x.level) > 0
    )
    plan = generate_program(c, 4, [1, 2, 4, 5], GYM, "new", 60, swaps={first: harder.id})
    assert plan.days[0].slots[0].exercise_id == harder.id


def test_a_swap_that_would_empty_a_pattern_is_ignored_with_a_warning() -> None:
    c = default_catalog()
    have = available_equipment(["bodyweight"])
    plain = generate_program(c, 3, [1, 3, 5], ["bodyweight"], "new", 60)
    pattern = "core-brace"
    pool = [x.id for x in eligible(c, pattern, have, 0)]
    assert "plank" in pool
    # Every exercise of the pattern is swapped for something this equipment cannot do.
    swaps = dict.fromkeys(pool, "cable-pallof-press")
    plan = generate_program(c, 3, [1, 3, 5], ["bodyweight"], "new", 60, swaps=swaps)
    assert exercises_of(plan) == exercises_of(plain)  # the original list was used
    ignored = [w for w in plan.warnings if w.code == "swap_ignored"]
    assert ignored
    for w in ignored:
        slot = next(s for s in plan.days[w.day_index].slots if s.exercise_id in swaps)
        assert slot.pattern == pattern
    # The rest of the warnings are the plain program's.
    assert [w for w in plan.warnings if w.code != "swap_ignored"] == list(plain.warnings)


# --- the break rule ---------------------------------------------------------------------------


def session(day: date, weight: float | None, *reps: int, deload: bool = False) -> pg.SessionRec:
    sets = tuple(pg.SetRec(weight, r, None) for r in reps)
    return pg.SessionRec(day, 1, deload, sets)


def test_back_after_a_break_starts_lighter() -> None:
    c = default_catalog()
    bench = c.exercises["bench-press"]
    hist = [session(D0, 60.0, 8, 8, 8)]
    # 20 days later: the usual rule (every set at the top of 5-8: one step up).
    soon = pg.targets(bench, hist, 3, 5, 8, 2.5, day=D0 + timedelta(days=20))
    assert (soon.weight_kg, soon.suggestion) == (62.5, "increase")
    # 21 days: 10% lighter on the step grid, the low end of the range. It beats "increase".
    back = pg.targets(bench, hist, 3, 5, 8, 2.5, day=D0 + timedelta(days=pg.BREAK_DAYS))
    assert back.weight_kg == 52.5 and back.reps == (5, 5, 5)  # floor(54 / 2.5) * 2.5
    assert back.suggestion == "break"
    # Design v2: no space before "%" in text the screens show.
    assert back.text == "Back after 3 weeks: 10% lighter today, then build back up."
    assert back.last == hist[-1]
    long = pg.targets(bench, hist, 3, 5, 8, 2.5, day=D0 + timedelta(days=75))
    assert long.text is not None and long.text.startswith("Back after 10 weeks")
    # It beats "reset" (two failed sessions) and a plain hold too.
    failed = [session(D0 - timedelta(days=7), 60.0, 4, 4, 4), session(D0, 60.0, 4, 3, 3)]
    assert pg.targets(bench, failed, 3, 5, 8, 2.5, day=D0 + timedelta(days=7)).suggestion == "reset"
    assert (
        pg.targets(bench, failed, 3, 5, 8, 2.5, day=D0 + timedelta(days=30)).suggestion == "break"
    )
    hold = [session(D0, 60.0, 7, 6, 6)]
    assert pg.targets(bench, hold, 3, 5, 8, 2.5, day=D0 + timedelta(days=30)).weight_kg == 52.5
    # Without a day (old callers) nothing changes.
    assert pg.targets(bench, hist, 3, 5, 8, 2.5).suggestion == "increase"
    # A weight that cannot go lower says so instead of "10% lighter".
    light = pg.targets(
        bench, [session(D0, 2.5, 8, 8, 8)], 3, 5, 8, 2.5, day=D0 + timedelta(days=30)
    )
    assert light.weight_kg == 2.5 and light.suggestion == "break"
    assert light.text == "Back after 4 weeks: the low end of the range today, then build back up."


def test_a_lighter_week_counts_as_training_for_the_break() -> None:
    c = default_catalog()
    bench = c.exercises["bench-press"]
    hist = [
        session(D0, 60.0, 7, 6, 6),
        session(D0 + timedelta(days=14), 52.5, 5, 5, deload=True),
    ]
    t = pg.targets(bench, hist, 3, 5, 8, 2.5, day=D0 + timedelta(days=24))
    assert (t.weight_kg, t.suggestion) == (60.0, None)  # 10 days since the lighter week
    t = pg.targets(bench, hist, 3, 5, 8, 2.5, day=D0 + timedelta(days=36))
    assert (t.weight_kg, t.suggestion) == (52.5, "break")  # 10 % under the last normal session


def test_break_rule_leaves_bodyweight_and_timed_alone() -> None:
    c = default_catalog()
    later = D0 + timedelta(days=60)
    push_up = c.exercises["push-up"]
    assert push_up.load == "bodyweight"
    hist = [session(D0, None, 10, 9, 8)]
    assert pg.targets(push_up, hist, 3, 8, 15, 2.5, day=later) == pg.targets(
        push_up, hist, 3, 8, 15, 2.5
    )
    plank = c.exercises["plank"]
    timed = [pg.SessionRec(D0, 1, False, (pg.SetRec(None, None, 40), pg.SetRec(None, None, 35)))]
    assert pg.targets(plank, timed, 2, 30, 60, 2.5, day=later) == pg.targets(
        plank, timed, 2, 30, 60, 2.5
    )
    assisted = next(x for x in c.exercises.values() if x.load == "assisted")
    helped = [session(D0, 30.0, 8, 8, 8)]
    assert pg.targets(assisted, helped, 3, 5, 8, 5.0, day=later) == pg.targets(
        assisted, helped, 3, 5, 8, 5.0
    )
    # A loaded lift logged without a weight has no known weight to take 10 % off.
    bench = c.exercises["bench-press"]
    unknown = [session(D0, None, 8, 8, 8)]
    assert pg.targets(bench, unknown, 3, 5, 8, 2.5, day=later).suggestion is None


def test_a_swap_never_costs_a_slot() -> None:
    """A pull day with two biceps slots and only two biceps exercises for this equipment: after
    "curl → towel curl" the second slot would find nothing new. It keeps the swapped-away curl
    and says so, as a swap in a running program keeps a slot whose day has the new exercise."""
    c = default_catalog()
    args = (c, 6, [1, 2, 3, 4, 5, 6], ["bench"], "some", 60)
    plain = generate_program(*args)
    swaps = {"bodyweight-biceps-curl": "isometric-towel-curl"}
    plan = generate_program(*args, swaps=swaps)
    assert [len(d.slots) for d in plan.days] == [len(d.slots) for d in plain.days]
    assert [w for w in plan.warnings if w.code == "dropped"] == [
        w for w in plain.warnings if w.code == "dropped"
    ]
    pulls = [d for d in plan.days if "bodyweight-biceps-curl" in {s.exercise_id for s in d.slots}]
    assert pulls
    for d in plan.days:
        names = [s.exercise_id for s in d.slots]
        assert len(names) == len(set(names))
    for d in pulls:  # both biceps exercises, and a warning for the one that came back
        assert "isometric-towel-curl" in {s.exercise_id for s in d.slots}
        assert any(w.code == "swap_ignored" and w.day_index == d.day_index for w in plan.warnings)
