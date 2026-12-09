"""US equity market calendar (NYSE rules): holidays, early closes, month and quarter ends.

Rules since 2000 plus the one-off closures. Times are in New York time, so the EU/US daylight
saving gaps (2-3 weeks a year when Europe is an hour nearer) need no special case: the
timers run on New York time and the commands check the session themselves.
"""

from datetime import UTC, date, datetime, time, timedelta
from functools import cache
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")
OPEN = time(9, 30)
CLOSE = time(16, 0)
EARLY_CLOSE = time(13, 0)

# One-off closures (weather, national days of mourning, 9/11).
SPECIAL_CLOSURES = frozenset(
    {
        date(2001, 9, 11),
        date(2001, 9, 12),
        date(2001, 9, 13),
        date(2001, 9, 14),
        date(2004, 6, 11),  # Reagan
        date(2007, 1, 2),  # Ford
        date(2012, 10, 29),  # Sandy
        date(2012, 10, 30),
        date(2018, 12, 5),  # G. H. W. Bush
        date(2025, 1, 9),  # Carter
    }
)


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    d = date(year, month, 1)
    d += timedelta(days=(weekday - d.weekday()) % 7)
    return d + timedelta(weeks=n - 1)


def _last_weekday(year: int, month: int, weekday: int) -> date:
    d = date(year, month + 1, 1) - timedelta(days=1) if month < 12 else date(year, 12, 31)
    return d - timedelta(days=(d.weekday() - weekday) % 7)


def _observed(d: date) -> date:
    if d.weekday() == 5:
        return d - timedelta(days=1)
    if d.weekday() == 6:
        return d + timedelta(days=1)
    return d


def _easter(year: int) -> date:
    """Gregorian Easter Sunday (anonymous algorithm)."""
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    m = (32 + 2 * e + 2 * i - h - k) % 7
    n = (a + 11 * h + 22 * m) // 451
    month, day = divmod(h + m - 7 * n + 114, 31)
    return date(year, month, day + 1)


@cache
def holidays(year: int) -> frozenset[date]:
    days = {
        _nth_weekday(year, 1, 0, 3),  # Martin Luther King Jr. Day
        _nth_weekday(year, 2, 0, 3),  # Washington's Birthday
        _easter(year) - timedelta(days=2),  # Good Friday
        _last_weekday(year, 5, 0),  # Memorial Day
        _observed(date(year, 7, 4)),
        _nth_weekday(year, 9, 0, 1),  # Labor Day
        _nth_weekday(year, 11, 3, 4),  # Thanksgiving
        _observed(date(year, 12, 25)),
    }
    new_year = date(year, 1, 1)
    if new_year.weekday() != 5:  # NYSE does not close on Dec 31 for a Saturday New Year
        days.add(_observed(new_year))
    if year >= 2022:
        days.add(_observed(date(year, 6, 19)))  # Juneteenth
    days |= {d for d in SPECIAL_CLOSURES if d.year == year}
    return frozenset(days)


def is_trading_day(d: date) -> bool:
    return d.weekday() < 5 and d not in holidays(d.year)


def early_close(d: date) -> bool:
    """13:00 close: day after Thanksgiving, Christmas Eve, the day before July 4th."""
    if not is_trading_day(d):
        return False
    if d == _nth_weekday(d.year, 11, 3, 4) + timedelta(days=1):
        return True
    if d.month == 12 and d.day == 24:
        return True
    return d.month == 7 and d.day == 3 and date(d.year, 7, 4).weekday() < 5


def session_close(d: date) -> time:
    return EARLY_CLOSE if early_close(d) else CLOSE


def next_trading_day(d: date) -> date:
    d += timedelta(days=1)
    while not is_trading_day(d):
        d += timedelta(days=1)
    return d


def previous_trading_day(d: date) -> date:
    d -= timedelta(days=1)
    while not is_trading_day(d):
        d -= timedelta(days=1)
    return d


def add_trading_days(d: date, n: int) -> date:
    for _ in range(n):
        d = next_trading_day(d)
    return d


def trading_days(start: date, end: date) -> list[date]:
    out = []
    d = start
    while d <= end:
        if is_trading_day(d):
            out.append(d)
        d += timedelta(days=1)
    return out


def is_last_trading_day_of_month(d: date) -> bool:
    return is_trading_day(d) and next_trading_day(d).month != d.month


def is_last_trading_day_of_quarter(d: date) -> bool:
    return is_last_trading_day_of_month(d) and d.month in (3, 6, 9, 12)


def is_last_trading_day_of_year(d: date) -> bool:
    return is_last_trading_day_of_month(d) and d.month == 12


def ny_now(now: datetime | None = None) -> datetime:
    return (now or datetime.now(UTC)).astimezone(NY)


def session_state(now: datetime | None = None) -> str:
    """``closed`` (holiday/weekend), ``pre``, ``open`` or ``after`` for the New York session."""
    t = ny_now(now)
    if not is_trading_day(t.date()):
        return "closed"
    if t.time() < OPEN:
        return "pre"
    if t.time() < session_close(t.date()):
        return "open"
    return "after"


def last_closed_session(now: datetime | None = None) -> date:
    """The most recent trading day whose close (plus 15 min for final bars) has passed."""
    t = ny_now(now)
    d = t.date()
    close = (
        datetime.combine(d, session_close(d), NY) + timedelta(minutes=15)
        if (is_trading_day(d))
        else None
    )
    if close is not None and t >= close:
        return d
    return previous_trading_day(d)
