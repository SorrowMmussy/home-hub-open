"""NYSE calendar: holiday rules and one-off closures, early closes, month/quarter/year ends and
the session state across the EU/US daylight saving gap. Known dates only, no clock."""

from datetime import UTC, date, datetime, time

import pytest

from homehub_trading.data.calendar import (
    NY,
    add_trading_days,
    early_close,
    holidays,
    is_last_trading_day_of_month,
    is_last_trading_day_of_quarter,
    is_last_trading_day_of_year,
    is_trading_day,
    last_closed_session,
    next_trading_day,
    previous_trading_day,
    session_close,
    session_state,
    trading_days,
)

HOLIDAYS_2026 = {
    date(2026, 1, 1),  # New Year
    date(2026, 1, 19),  # MLK
    date(2026, 2, 16),  # Washington's Birthday
    date(2026, 4, 3),  # Good Friday
    date(2026, 5, 25),  # Memorial Day
    date(2026, 6, 19),  # Juneteenth
    date(2026, 7, 3),  # Independence Day observed (Jul 4 is a Saturday)
    date(2026, 9, 7),  # Labor Day
    date(2026, 11, 26),  # Thanksgiving
    date(2026, 12, 25),  # Christmas
}


def utc(y: int, mo: int, d: int, h: int, mi: int = 0) -> datetime:
    return datetime(y, mo, d, h, mi, tzinfo=UTC)


def ny(y: int, mo: int, d: int, h: int, mi: int = 0) -> datetime:
    return datetime(y, mo, d, h, mi, tzinfo=NY)


def test_2026_holidays_are_exactly_the_nyse_list() -> None:
    assert holidays(2026) == HOLIDAYS_2026
    assert not any(is_trading_day(d) for d in HOLIDAYS_2026)


@pytest.mark.parametrize(
    "day",
    [
        date(2022, 6, 20),  # Juneteenth 2022 (a Sunday) observed on Monday
        date(2027, 6, 18),  # Juneteenth 2027 (a Saturday) observed on Friday
        date(2027, 12, 24),  # Christmas 2027 (a Saturday) observed on Friday
        date(2023, 1, 2),  # New Year 2023 (a Sunday) observed on Monday
        date(2012, 10, 29),  # Hurricane Sandy
        date(2012, 10, 30),
        date(2025, 1, 9),  # President Carter's national day of mourning
        date(2001, 9, 11),
        date(2018, 12, 5),
    ],
)
def test_observed_and_special_closures(day: date) -> None:
    assert not is_trading_day(day)


@pytest.mark.parametrize(
    "day",
    [
        date(2021, 12, 31),  # New Year 2022 on a Saturday: NYSE stays open on Dec 31
        date(2027, 12, 31),  # same for 2028
        date(2021, 6, 18),  # before Juneteenth became an NYSE holiday
        date(2026, 7, 2),
        date(2026, 11, 27),
    ],
)
def test_days_that_look_like_holidays_but_trade(day: date) -> None:
    assert is_trading_day(day)


def test_weekends_never_trade() -> None:
    assert not is_trading_day(date(2026, 11, 28))
    assert not is_trading_day(date(2026, 11, 29))


def test_early_closes() -> None:
    assert early_close(date(2026, 11, 27))  # day after Thanksgiving
    assert early_close(date(2026, 12, 24))
    assert early_close(date(2025, 7, 3))  # Jul 4 2025 is a Friday
    assert session_close(date(2026, 12, 24)) == time(13, 0)
    assert not early_close(date(2026, 7, 2))  # Jul 3 2026 is the holiday, Jul 2 is a full day
    assert not early_close(date(2027, 12, 24))  # a holiday, not an early close
    assert not early_close(date(2026, 11, 25))
    assert session_close(date(2026, 11, 25)) == time(16, 0)


def test_next_previous_and_add_trading_days() -> None:
    assert next_trading_day(date(2026, 11, 25)) == date(2026, 11, 27)  # skips Thanksgiving
    assert next_trading_day(date(2026, 7, 2)) == date(2026, 7, 6)
    assert previous_trading_day(date(2025, 1, 10)) == date(2025, 1, 8)  # skips Carter day
    assert previous_trading_day(date(2026, 11, 30)) == date(2026, 11, 27)
    assert add_trading_days(date(2026, 11, 24), 3) == date(2026, 11, 30)
    assert add_trading_days(date(2026, 11, 24), 0) == date(2026, 11, 24)
    assert trading_days(date(2026, 11, 23), date(2026, 11, 29)) == [
        date(2026, 11, 23),
        date(2026, 11, 24),
        date(2026, 11, 25),
        date(2026, 11, 27),
    ]


def test_last_trading_day_of_month_quarter_year() -> None:
    assert is_last_trading_day_of_month(date(2027, 2, 26))  # Feb 27-28 2027 is a weekend
    assert not is_last_trading_day_of_month(date(2027, 2, 25))
    assert is_last_trading_day_of_quarter(date(2024, 3, 28))  # Mar 29 2024 was Good Friday
    assert not is_last_trading_day_of_quarter(date(2026, 4, 30))  # month end, not quarter end
    assert is_last_trading_day_of_quarter(date(2026, 6, 30))
    assert is_last_trading_day_of_year(date(2021, 12, 31))
    assert is_last_trading_day_of_year(date(2026, 12, 31))
    assert not is_last_trading_day_of_year(date(2026, 12, 30))
    assert not is_last_trading_day_of_month(date(2026, 1, 31))  # a Saturday


@pytest.mark.parametrize(
    ("now", "state"),
    [
        # US on summer time since Mar 8 2026, EU only from Mar 29: New York is UTC-4
        (utc(2026, 3, 10, 14, 0), "open"),  # 10:00 New York
        (utc(2026, 3, 10, 13, 0), "pre"),  # 09:00 New York
        (utc(2026, 3, 10, 13, 30), "open"),  # 09:30 sharp
        (utc(2026, 3, 10, 20, 0), "after"),  # 16:00 sharp
        # before the US switch New York is UTC-5
        (utc(2026, 3, 6, 14, 0), "pre"),
        (utc(2026, 3, 6, 14, 30), "open"),
        # autumn gap: EU back on winter time Oct 25, US only Nov 1
        (utc(2026, 10, 27, 13, 30), "open"),
        (utc(2026, 11, 27, 18, 0), "after"),  # 13:00 New York on an early close
        (utc(2026, 11, 26, 15, 0), "closed"),  # Thanksgiving
        (utc(2026, 11, 28, 15, 0), "closed"),  # Saturday
    ],
)
def test_session_state(now: datetime, state: str) -> None:
    assert session_state(now) == state


@pytest.mark.parametrize(
    ("now", "session"),
    [
        (ny(2026, 11, 25, 16, 14), date(2026, 11, 24)),  # final bars not in yet
        (ny(2026, 11, 25, 16, 15), date(2026, 11, 25)),
        (ny(2026, 11, 25, 9, 0), date(2026, 11, 24)),
        (ny(2026, 11, 26, 12, 0), date(2026, 11, 25)),  # Thanksgiving
        (ny(2026, 11, 27, 13, 14), date(2026, 11, 25)),  # early close at 13:00
        (ny(2026, 11, 27, 13, 15), date(2026, 11, 27)),
        (ny(2026, 11, 28, 12, 0), date(2026, 11, 27)),  # Saturday
        (ny(2026, 11, 30, 8, 0), date(2026, 11, 27)),  # Monday morning
        (utc(2026, 11, 25, 21, 15), date(2026, 11, 25)),  # 16:15 New York given in UTC
    ],
)
def test_last_closed_session(now: datetime, session: date) -> None:
    assert last_closed_session(now) == session
