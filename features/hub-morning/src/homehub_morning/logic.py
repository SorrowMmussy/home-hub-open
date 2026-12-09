"""Pure helpers: the person's wall clock, the month a day belongs to, and the nudge's streak.

Nothing here touches the database, so each rule is easy to test on its own.
"""

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

MAX_MITS = 3  # the one thing, plus two extras
MAX_SUGGESTIONS = 3
HISTORY_DAYS = 90
HISTORY_SHOWN = 30


def local_now(tz: str, now_utc: datetime | None = None) -> datetime:
    """The owner's wall clock. ``now_utc`` is naive UTC (the core's convention) when given."""
    base = (now_utc or datetime.now(UTC).replace(tzinfo=None)).replace(tzinfo=UTC)
    return base.astimezone(ZoneInfo(tz))


def local_today(tz: str, now_utc: datetime | None = None) -> date:
    return local_now(tz, now_utc).date()


def month_start(day: date) -> date:
    return day.replace(day=1)


def streak(done_days: set[date], on: date) -> int:
    """Consecutive planned days ending on ``on``, or on the day before if ``on`` is not done yet.

    Only the agent status carries it (the nudge may use it). The UI never shows a streak: it
    shows how many days the person showed up, a number that only grows.
    """
    cursor = on if on in done_days else on - timedelta(days=1)
    count = 0
    while cursor in done_days:
        count += 1
        cursor -= timedelta(days=1)
    return count
