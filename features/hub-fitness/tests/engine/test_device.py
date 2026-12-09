"""Watch activities, pure: matching, rest, zones, names."""

from datetime import date, datetime, timedelta

from homehub_fitness.engine import device as dev
from homehub_fitness.engine.device import Activity, Ask, Session, SetSpan

DAY = date(2026, 11, 30)
START = datetime(2026, 11, 30, 16, 0)  # naive UTC


def activity(minutes: int = 60, sport: str = dev.STRENGTH, start: datetime = START) -> Activity:
    return Activity(sport, start, minutes * 60, minutes * 60)


def session(
    sid: int, start_min: int | None, length_min: int = 0, day: date = DAY, base: datetime = START
) -> Session:
    """A session ``start_min`` after the activity's start (None: no window at all)."""
    if start_min is None:
        return Session(sid, day)
    begun = base + timedelta(minutes=start_min)
    return Session(sid, day, begun, begun + timedelta(minutes=length_min))


def test_the_overlapping_session_wins() -> None:
    # logged in the Hub while training: the windows are nearly the same
    assert dev.match(activity(), [session(1, 2, 55)], DAY) == 1
    # two that day: the one the activity overlaps, not the morning one
    morning = session(2, -8 * 60, 50)
    assert dev.match(activity(), [morning, session(1, 2, 55)], DAY) == 1
    # half of the shorter one is enough, less is not
    half = session(3, 30, 60)  # 30 of its 60 minutes inside the activity
    assert dev.match(activity(), [morning, half], DAY) == 3
    barely = session(4, 50, 60)  # 10 of 60 minutes
    assert dev.match(activity(), [morning, barely], DAY) == Ask((2, 4))  # no overlap rule: ask


def test_a_session_on_another_date_matches_by_its_window() -> None:
    # training across midnight in the module's zone: dated the day before, the windows agree
    late = Session(
        7, DAY - timedelta(days=1), START - timedelta(minutes=5), START + timedelta(minutes=50)
    )
    assert dev.match(activity(), [late], DAY) == 7
    # without a window a session of another date is nobody's
    assert dev.match(activity(), [Session(7, DAY - timedelta(days=1))], DAY) is None


def test_the_only_session_of_the_day_matches_without_overlap() -> None:
    # a bot session: its first log line came an hour after training, in one message
    assert dev.match(activity(), [session(1, 75, 0)], DAY) == 1
    assert dev.match(activity(), [session(1, None)], DAY) == 1
    # a window too short to say anything is not held against it
    assert dev.match(activity(), [session(1, 200, 2)], DAY) == 1


def test_two_sessions_of_the_day_ask() -> None:
    verdict = dev.match(activity(), [session(1, None), session(2, 90, 1)], DAY)
    assert verdict == Ask((1, 2))


def test_equal_overlaps_ask() -> None:
    a, b = session(1, 0, 60), session(2, 0, 60)
    assert dev.match(activity(), [a, b], DAY) == Ask((1, 2))


def test_no_session_and_other_sports_stay_unmatched() -> None:
    assert dev.match(activity(), [], DAY) is None
    for sport in ("run", "ride", "cardio", "other"):
        assert dev.match(activity(sport=sport), [session(1, 0, 60)], DAY) is None


def spans(*pairs: tuple[int, int]) -> list[SetSpan]:
    """Active sets from (start, duration) pairs."""
    return [SetSpan(start, length, "active") for start, length in pairs]


def test_rest_is_the_gap_between_active_sets() -> None:
    sets = spans((300, 40), (460, 40), (650, 40))  # gaps 120 and 150
    assert dev.rests(sets) == [120, 150]
    assert dev.rest_stats(sets, [120, 120, 120]) == (135, 120)
    # rest spans of the watch change nothing: the gaps are measured between the active ones
    with_rest = [*sets, SetSpan(340, 120, "rest"), SetSpan(500, 150, "rest")]
    assert dev.rests(with_rest) == [120, 150]
    # any order in, the same out
    assert dev.rests(list(reversed(sets))) == [120, 150]


def test_a_break_or_a_double_press_is_not_a_rest() -> None:
    sets = spans((0, 40), (42, 40), (200, 40), (240 + 20 * 60, 40))
    # 2 s (a double press) and 20 minutes (a break) are left out
    assert dev.rests(sets) == [118]
    assert dev.rest_stats(spans((0, 40)), []) == (None, None)
    assert dev.rest_stats([], [90, 150]) == (None, 120)
    assert dev.rest_stats(sets, [0, 0]) == (118, None)  # an exercise with no planned rest


def test_five_zones_from_what_a_watch_writes() -> None:
    # seven numbers: under zone 1, zones 1 to 5, above the top (counts as zone 5)
    assert dev.five_zones([45, 240, 300, 180, 60, 10, 5]) == (240, 300, 180, 60, 15)
    assert dev.five_zones([45, 240, 300, 180, 60, 10]) == (240, 300, 180, 60, 10)
    assert dev.five_zones([240, 300, 180, 60, 10]) == (240, 300, 180, 60, 10)
    assert dev.five_zones([240.4, None, 180.6, 60, 10]) == (240, 0, 181, 60, 10)
    for not_five in ([], [1, 2, 3], [1] * 8, [1] * 4):
        assert dev.five_zones(not_five) is None
    assert dev.five_zones([0, 0, 0, 0, 0]) is None  # no heart rate was measured
    assert dev.five_zones([-5, 10, 0, 0, 0]) == (0, 10, 0, 0, 0)


def test_zone_words() -> None:
    zones = (240, 900, 1200, 480, 0)
    assert dev.zones_text(zones) == "4:00 · 15:00 · 20:00 · 8:00 · 0:00"
    bar = dev.zones_bar(zones)
    assert len(bar) == 5 and bar[2] == "█" and bar[4] == "▁" and bar[0] < bar[1] < bar[2]
    assert dev.zones_bar((0, 0, 0, 0, 0)) == ""
    assert (dev.clock(0), dev.clock(59), dev.clock(125), dev.clock(3725)) == (
        "0:00", "0:59", "2:05", "1:02:05",
    )  # fmt: skip


def test_device_names_come_from_numbers() -> None:
    assert dev.device_name(1, 4257) == "Garmin Forerunner 265"
    assert dev.device_name(1, 3906) == "Garmin Fenix 7"
    assert dev.device_name(1, 65000) == "Garmin device"  # a product the table does not know
    assert dev.device_name(1, None) == "Garmin device"
    assert dev.device_name(294, 4257) == "Coros device"  # Garmin's numbers mean nothing there
    assert dev.device_name(9999, 1) is None and dev.device_name(None, 4257) is None
    assert all(len(f"Garmin {name}") <= 40 for name in dev._GARMIN.values())  # the column


def test_sport_codes() -> None:
    assert dev.sport_code(10, 20) == dev.STRENGTH  # training, strength training
    assert dev.sport_code(4, 20) == dev.STRENGTH  # fitness equipment, on older watches
    assert dev.sport_code(10, 26) == "cardio" and dev.sport_code(10, 43) == "yoga"
    assert dev.sport_code(10, 0) == "training" and dev.sport_code(0, 0) == "other"
    assert dev.sport_code(1, 0) == "run" and dev.sport_code(2, 6) == "ride"
    assert dev.sport_code(1, 20) == "run"  # a sub-sport never makes a run a strength session
    assert dev.sport_code(62, 70) == "hiit" and dev.sport_code(None, None) == "other"
    assert dev.sport_code(200, 3) == "other"
    assert set(dev._SPORTS.values()) | set(dev._SUBS.values()) <= set(dev.SPORT_WORDS)
