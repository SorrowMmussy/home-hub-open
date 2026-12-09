"""The pure parts of the insights (engine/insights.py)."""

from datetime import date, timedelta

import pytest

from homehub_fitness.catalog.loader import default_catalog
from homehub_fitness.engine import insights as ins
from homehub_fitness.engine import progression as pg

C = default_catalog()
MON = date(2026, 11, 30)  # a Monday: "today" below


def sess(
    day: date, *sets: tuple[float | None, int], deload: bool = False, wid: int = 0
) -> pg.SessionRec:
    return pg.SessionRec(day, wid, deload, tuple(pg.SetRec(w, r, None) for w, r in sets))


# --- strength ----------------------------------------------------------------------------------


def test_strength_uses_the_capped_e1rm_and_skips_lighter_weeks() -> None:
    bench = C.exercises["bench-press"]
    hist = [
        sess(MON - timedelta(days=90), (60, 8)),
        sess(MON - timedelta(days=40), (70, 6)),
        sess(MON - timedelta(days=20), (80, 5)),
        sess(MON - timedelta(days=10), (40, 20)),  # 20 reps: no e1RM (the 12-rep cap)
        sess(MON - timedelta(days=3), (50, 5), deload=True),  # a lighter week never counts
    ]
    row = ins.strength_trend(bench, hist, MON)
    assert row.unit == "kg"
    assert row.now == pytest.approx(pg.e1rm(80, 5))  # best of the last 3 that have one
    assert row.then_4w == pytest.approx(pg.e1rm(70, 6))  # as of 28 days ago
    assert row.then_12w == pytest.approx(pg.e1rm(60, 8))
    assert row.sessions == 4 and row.trend == pg.trend_word(bench, hist)
    change, percent = row.change(row.then_4w)
    now, then = pg.e1rm(80, 5), pg.e1rm(70, 6)
    assert now is not None and then is not None and change is not None
    assert change == pytest.approx(now - then)
    assert percent == pytest.approx(change / then * 100)
    assert ins.strength_trend(bench, [], MON).now is None


def test_strength_of_bodyweight_and_timed_moves() -> None:
    pushup = next(x for x in C.exercises.values() if x.load == "bodyweight" and x.measure == "reps")
    plank = C.exercises["plank"]
    assert ins.unit_of(pushup) == "reps" and ins.unit_of(plank) == "s"
    row = ins.strength_trend(pushup, [sess(MON - timedelta(days=2), (None, 14))], MON)
    assert row.now == 14 and row.trend == "new"


# --- sets per muscle ---------------------------------------------------------------------------


def test_volume_average_leaves_out_the_current_week_and_unusable_ones() -> None:
    weeks = [{"chest": 20.0}, {"chest": 4.0}, {"chest": 12.0}, {"chest": 14.0}, {"chest": 2.0}]
    usable = [True, False, True, True, True]  # week 2 was a lighter week
    (row,) = ins.volume_weeks(weeks, ["chest"], (10, 20), usable)
    assert row.sets == (20.0, 4.0, 12.0, 14.0, 2.0)
    assert row.avg == round((20 + 12 + 14) / 3, 1) and row.word == "in_range"
    (low,) = ins.volume_weeks([{"chest": 6.0}, {}], ["chest"], (10, 20), [True, True])
    assert (low.avg, low.word) == (6.0, "below")
    (none,) = ins.volume_weeks([{}, {}], ["chest"], (10, 20), [False, True])
    assert (none.avg, none.word) == (None, None)
    assert ins.volume_word(21, (10, 20)) == "above" and ins.volume_word(10, (10, 20)) == "in_range"


# --- weeks as planned --------------------------------------------------------------------------


def span(
    pid: int, start: date, end: date | None, weekdays: tuple[int, ...], active: bool
) -> ins.Span:
    return ins.Span(pid, start, end, len(weekdays), weekdays, active)


def test_weeks_as_planned_counts_only_full_weeks_and_never_says_missed() -> None:
    first = MON - timedelta(weeks=6)  # Mon/Wed/Fri for 3 weeks, then Tue/Thu
    switch = MON - timedelta(weeks=3)
    spans = [
        span(1, first, switch - timedelta(days=1), (1, 3, 5), False),
        span(2, switch, None, (2, 4), True),
    ]
    done = [first + timedelta(days=d) for d in (0, 2, 4)]  # week 1: all 3
    done += [first + timedelta(days=7 + d) for d in (0, 2)]  # week 2: 2 of 3
    done += [first + timedelta(days=14 + d) for d in (0, 1, 3)]  # week 3: 3 (one moved)
    done += [switch + timedelta(days=1), switch + timedelta(days=3)]  # week 4: 2 of 2
    done += [MON + timedelta(days=1)]  # this week: never counted
    weeks = ins.weeks_as_planned(spans, done, MON + timedelta(days=2))
    assert [(w.monday, w.planned, w.done) for w in weeks] == [
        (first, 3, 3),
        (first + timedelta(weeks=1), 3, 2),
        (first + timedelta(weeks=2), 3, 3),
        (switch, 2, 2),
        (switch + timedelta(weeks=1), 2, 0),
        (switch + timedelta(weeks=2), 2, 0),
    ]  # each week by the program of that week; the weeks before the first are not looked at
    assert [w.as_planned for w in weeks] == [True, False, True, True, False, False]
    assert not any(hasattr(w, "missed") for w in weeks)
    assert ins.weeks_as_planned([], done, MON) == []


def test_weeks_as_planned_takes_the_last_12_and_a_taken_back_program() -> None:
    start = MON - timedelta(weeks=20)
    spans = [
        span(1, start, None, (1, 4), True),
        span(2, MON - timedelta(weeks=2), MON - timedelta(weeks=2), (2,), False),  # taken back
    ]
    weeks = ins.weeks_as_planned(spans, [], MON)
    assert len(weeks) == 12 and weeks[-1].monday == MON - timedelta(weeks=1)
    assert all(w.planned == 2 for w in weeks)  # the active one wins the overlapping day


# --- effort ------------------------------------------------------------------------------------


def test_effort_is_rpe_times_minutes_with_unanswered_sessions_at_the_average() -> None:
    assert ins.effort_load([(7, 60.0)], 1) == 420
    assert ins.effort_load([(7, 60.0), (5, 40.0)], 2) == 7 * 60 + 5 * 40
    assert ins.effort_load([(6, 50.0)], 3) == 6 * 50 * 3  # two without an answer
    assert ins.effort_load([], 3) is None


@pytest.mark.parametrize(
    ("ratio", "word", "text"),
    [
        (0.3, "lighter", "much lighter than usual"),
        (0.5, "lighter", "about half as hard as usual"),
        (0.75, "lighter", "about a quarter lighter than usual"),
        (0.85, "normal", "a normal week"),
        (1.0, "normal", "a normal week"),
        (1.15, "normal", "a normal week"),
        (1.25, "harder", "about a quarter harder than usual"),
        (1.5, "harder", "about half again as hard as usual"),
        (2.0, "harder", "about twice as hard as usual"),
        (3.0, "harder", "much harder than usual"),
    ],
)
def test_effort_words(ratio: float, word: str, text: str) -> None:
    found = ins.effort_word(400 * ratio, [None, 400, 400, 400, 400])
    assert found is not None and (found.word, found.text) == (word, text)


def test_effort_word_needs_an_answer_and_earlier_weeks() -> None:
    assert ins.effort_word(None, [400]) is None
    first = ins.effort_word(400, [None, None])
    assert first is not None and first.word == "first" and first.ratio is None
    # only the member's own last 4 rated weeks are the base
    found = ins.effort_word(500, [10_000, 400, 400, 400, 400])
    assert found is not None and found.ratio == 1.25


# --- the level ---------------------------------------------------------------------------------


def test_level_up_only_for_a_beginner_after_12_weeks_and_24_sessions() -> None:
    assert ins.level_up_due("new", 12, 24) == "some"
    assert ins.level_up_due("new", 11, 40) is None
    assert ins.level_up_due("new", 20, 23) is None
    assert ins.level_up_due("some", 52, 200) is None
    assert ins.level_up_due("experienced", 52, 200) is None
