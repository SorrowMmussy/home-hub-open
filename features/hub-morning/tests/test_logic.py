"""Pure helpers: the wall clock, the month and the nudge's streak."""

from datetime import date, datetime

from homehub_morning.logic import local_now, local_today, month_start, streak


def test_local_today_uses_the_owner_time_zone() -> None:
    late_utc = datetime(2026, 11, 25, 22, 30)  # 00:30 on the 26th in Vilnius
    assert local_today("Europe/Vilnius", late_utc) == date(2026, 11, 26)
    assert local_today("America/Los_Angeles", late_utc) == date(2026, 11, 25)
    assert local_now("Europe/Vilnius", late_utc).hour == 0


def test_month_start() -> None:
    assert month_start(date(2026, 11, 25)) == date(2026, 11, 1)
    assert month_start(date(2026, 12, 1)) == date(2026, 12, 1)


def test_streak_counts_back_from_today_or_from_yesterday() -> None:
    days = {date(2026, 11, d) for d in (20, 21, 22, 24)}
    assert streak(days, date(2026, 11, 22)) == 3
    assert streak(days, date(2026, 11, 23)) == 3  # today not done yet: yesterday's run still shows
    assert streak(days, date(2026, 11, 24)) == 1
    assert streak(days, date(2026, 11, 26)) == 0
    assert streak(set(), date(2026, 11, 24)) == 0
