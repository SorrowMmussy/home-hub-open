"""Progression, PRs and stalls."""

from datetime import date, timedelta

from homehub_fitness.catalog.loader import default_catalog
from homehub_fitness.engine.progression import (
    SessionRec,
    SetRec,
    e1rm,
    is_stalled,
    lighter,
    main_load,
    progress_metric,
    records,
    session_metric,
    set_prs,
    sets_text,
    targets,
    trend_word,
)

D0 = date(2026, 11, 2)


def sess(i: int, *sets: tuple[float | None, int], deload: bool = False) -> SessionRec:
    return SessionRec(
        D0 + timedelta(days=7 * i), i, deload, tuple(SetRec(w, r, None) for w, r in sets)
    )


def squat() -> object:
    return default_catalog().exercises["back-squat"]


def test_no_history_asks_for_a_weight() -> None:
    ex = default_catalog().exercises["back-squat"]
    t = targets(ex, [], 3, 6, 8, 2.5)
    assert t.weight_kg is None and t.reps == (6, 6, 6) and t.suggestion is None


def test_increase_after_every_set_at_the_top() -> None:
    ex = default_catalog().exercises["back-squat"]
    t = targets(ex, [sess(0, (80, 8), (80, 8), (80, 8))], 3, 6, 8, 2.5)
    assert t.weight_kg == 82.5 and t.reps == (6, 6, 6) and t.suggestion == "increase"
    assert t.text == "You hit 8 on every set last time. 82.5 kg today."


def test_hold_copies_reps_capped_at_the_top() -> None:
    ex = default_catalog().exercises["back-squat"]
    t = targets(ex, [sess(0, (80, 8), (80, 7), (80, 6))], 3, 6, 8, 2.5)
    assert t.weight_kg == 80 and t.reps == (8, 7, 6) and t.suggestion is None


def test_reset_after_two_failed_sessions_at_the_same_weight() -> None:
    ex = default_catalog().exercises["back-squat"]
    hist = [sess(0, (80, 6), (80, 5), (80, 5)), sess(1, (80, 6), (80, 5), (80, 4))]
    t = targets(ex, hist, 3, 6, 8, 2.5)
    assert t.suggestion == "reset" and t.weight_kg == 70  # floor_to(72, 2.5)


def test_mixed_loads_use_the_most_frequent_heavier_on_ties() -> None:
    assert main_load([SetRec(80, 5, None), SetRec(75, 8, None), SetRec(80, 5, None)]) == 80
    assert main_load([SetRec(80, 5, None), SetRec(75, 8, None)]) == 80


def test_deload_sessions_are_ignored() -> None:
    ex = default_catalog().exercises["back-squat"]
    hist = [sess(0, (80, 8), (80, 8), (80, 8)), sess(1, (70, 6), (70, 6), deload=True)]
    assert targets(ex, hist, 3, 6, 8, 2.5).weight_kg == 82.5


def test_bodyweight_adds_a_rep_and_suggests_the_next_variation() -> None:
    c = default_catalog()
    ex = c.exercises["push-up"]
    assert ex.next is not None
    one = targets(ex, [sess(0, (None, 8), (None, 7))], 2, 6, 10, 2)
    assert one.reps == (9, 8) and one.suggestion is None
    top = [sess(0, (None, 10), (None, 10)), sess(1, (None, 10), (None, 10))]
    t = targets(ex, top, 2, 6, 10, 2, next_fits=True, next_name="Decline push-up")
    assert t.suggestion == "variation" and t.text == "Ready for decline push-up"
    assert targets(ex, top, 2, 6, 10, 2, next_fits=False).suggestion is None


def test_timed_adds_five_seconds_up_to_the_top() -> None:
    ex = default_catalog().exercises["plank"]
    hist = [SessionRec(D0, 1, False, (SetRec(None, None, 40), SetRec(None, None, 58)))]
    assert targets(ex, hist, 2, 30, 60, 0).reps == (45, 60)


def test_e1rm_and_records() -> None:
    assert e1rm(82.5, 7) == 82.5 * (1 + 7 / 30)
    assert round(e1rm(82.5, 7) or 0) == 102
    assert e1rm(100, 13) is None and e1rm(None, 5) is None
    r = records([sess(0, (80, 8)), sess(1, (82.5, 7)), sess(2, (60, 15))])
    assert r.best_e1rm is not None and r.best_e1rm[0] == e1rm(82.5, 7)
    assert r.heaviest is not None and r.heaviest[0] == 82.5
    assert r.most_reps is not None and r.most_reps[0] == 15


def test_set_prs_need_history() -> None:
    assert set_prs([], SetRec(100, 5, None)) == []
    earlier = [sess(0, (80, 8), (80, 8))]
    assert set(set_prs(earlier, SetRec(82.5, 7, None))) == {"e1rm", "weight"}
    assert set_prs(earlier, SetRec(80, 9, None)) == ["e1rm", "reps"]
    assert set_prs(earlier, SetRec(80, 8, None)) == []


def test_stall_and_trend_words() -> None:
    ex = default_catalog().exercises["back-squat"]
    flat = [sess(i, (80, 8)) for i in range(4)]
    assert is_stalled(ex, flat) and trend_word(ex, flat) == "stalled"
    rising = [sess(i, (70 + 2.5 * i, 8)) for i in range(6)]
    assert not is_stalled(ex, rising) and trend_word(ex, rising) == "up"
    assert trend_word(ex, rising[:3]) == "new"


def test_sets_text() -> None:
    assert sets_text([SetRec(80, 8, None)] * 3, "reps") == "80 × 8, 8, 8"
    assert sets_text([SetRec(None, 12, None), SetRec(None, 10, None)], "reps") == "BW × 12, 10"
    assert sets_text([SetRec(None, None, 45)], "seconds") == "45 s"


def test_sets_above_twelve_reps_still_count_for_stalls() -> None:
    """A curl at 2 x 15 that gains 2.5 kg a week is progressing, not stalled."""
    ex = default_catalog().exercises["barbell-curl"]
    rising = [sess(i, (20 + 2.5 * i, 15), (20 + 2.5 * i, 15)) for i in range(5)]
    assert not is_stalled(ex, rising)
    assert trend_word(ex, rising) == "up"
    flat = [sess(i, (30, 15), (30, 15)) for i in range(4)]
    assert is_stalled(ex, flat)
    # More reps at the same weight above 12 is progress too.
    reps_up = [sess(0, (30, 12)), sess(1, (30, 13)), sess(2, (30, 14)), sess(3, (30, 15))]
    assert not is_stalled(ex, reps_up)


def test_reset_never_targets_zero_kg() -> None:
    ex = default_catalog().exercises["goblet-squat"]
    fails = [sess(0, (2.0, 4), (2.0, 4)), sess(1, (2.0, 4), (2.0, 4))]
    t = targets(ex, fails, 2, 8, 12, 2.0)
    assert t.suggestion == "reset" and t.weight_kg == 2.0
    assert lighter(ex, 2.0, 2.0) == 2.0 and lighter(ex, 5.0, 5.0) == 5.0
    assert lighter(ex, 80.0, 2.5) == 70.0


def test_assisted_machines_go_the_other_way() -> None:
    """Assisted kg is help: a reset or deload adds help on the step grid; more help is no PR."""
    ex = default_catalog().exercises["assisted-pull-up-machine"]
    assert ex.load == "assisted"
    fails = [sess(0, (25.0, 3), (25.0, 3)), sess(1, (25.0, 3), (25.0, 3))]
    t = targets(ex, fails, 2, 6, 10, 2.5)
    assert t.suggestion == "reset" and t.weight_kg == 27.5
    assert lighter(ex, 30.0, 2.5, 0.9) == 35.0
    earlier = [sess(0, (30.0, 8))]
    assert set_prs(earlier, SetRec(40.0, 8, None), ex.load) == []
    assert set_prs(earlier, SetRec(30.0, 9, None), ex.load) == ["reps"]
    rec = records([sess(0, (30.0, 8)), sess(1, (40.0, 10))], ex.load)
    assert rec.best_e1rm is None and rec.heaviest is None and rec.most_reps is not None


def test_the_shown_e1rm_keeps_the_twelve_rep_cap() -> None:
    """Stalls compare uncapped Epley, but the chart's e1RM stays reps <= 12."""
    ex = default_catalog().exercises["barbell-curl"]
    assert session_metric(ex, sess(0, (30, 15))) == 0.0
    assert progress_metric(ex, sess(0, (30, 15))) == 45.0
    assert session_metric(ex, sess(0, (30, 10))) == 40.0
