"""The clock, buy-by dates, the status line of a gift, and birthdays. Pure: no database, no HTTP.

"Today" is always the calendar's own day: the server works it out in the calendar's time zone.
Day ``d`` of a calendar is the date ``start_date + (d - 1)``. Birthdays use the giver's zone.
"""

import logging
import os
from calendar import isleap, monthrange
from collections.abc import Container
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

log = logging.getLogger(__name__)

FAKE_TODAY_VAR = "GIFTS_FAKE_TODAY"
ENV_VAR = "HUB_ENV"
# The fake date works only where HUB_ENV says so. Unset means prod: a normal Hub does not set
# HUB_ENV (nothing in the core reads it), so a forgotten GIFTS_FAKE_TODAY there changes nothing.
TEST_ENV_NAMES = ("dev", "test", "staging")


def utcnow() -> datetime:
    """The real clock, as an aware UTC datetime. Tests replace this function."""
    return datetime.now(UTC)


def naive(moment: datetime) -> datetime:
    """Aware datetime -> naive UTC, the form the database stores (SQLite keeps no zone)."""
    return moment.astimezone(UTC).replace(tzinfo=None)


def fake_date_allowed() -> bool:
    return os.environ.get(ENV_VAR, "").strip().lower() in TEST_ENV_NAMES


def zone(name: str) -> ZoneInfo:
    """The calendar's zone. An unknown name raises ``ValueError`` (checked on input)."""
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, OSError) as error:
        raise ValueError(f"unknown time zone: {name}") from error


def fake_today() -> date | datetime | None:
    """``GIFTS_FAKE_TODAY`` for tests and staging: ``YYYY-MM-DD`` or ``YYYY-MM-DDTHH:MM``.

    Honoured only when ``HUB_ENV`` is ``dev``, ``test`` or ``staging``. Anywhere else, unset
    included, the real clock always wins.
    """
    raw = os.environ.get(FAKE_TODAY_VAR, "").strip()
    if not raw or not fake_date_allowed():
        return None
    try:
        if len(raw) == 10:
            return date.fromisoformat(raw)
        return datetime.fromisoformat(raw).replace(tzinfo=None)
    except ValueError:
        return None


def check_environment() -> bool:
    """Log loudly when the fake date is set where it does not apply. True when it is refused."""
    refused = bool(os.environ.get(FAKE_TODAY_VAR, "").strip()) and not fake_date_allowed()
    if refused:
        log.error(
            "%s is set but %s is not dev, test or staging: refused, the real clock is used",
            FAKE_TODAY_VAR,
            ENV_VAR,
        )
    return refused


def effective_now(tz: ZoneInfo) -> datetime:
    """Now (aware, UTC). A fake date is read in the calendar's zone; a bare date keeps the
    real time of day."""
    real = utcnow()
    fake = fake_today()
    if fake is None:
        return real
    if isinstance(fake, datetime):
        local = fake.replace(tzinfo=tz)
    else:
        local = datetime.combine(fake, real.astimezone(tz).time(), tzinfo=tz)
    return local.astimezone(UTC)


def door_date(start_date: date, day: int) -> date:
    return start_date + timedelta(days=day - 1)


def local_date(now: datetime, tz: ZoneInfo) -> date:
    return now.astimezone(tz).date()


def has_started(start_date: date, day: int, today: date) -> bool:
    """Day ``day`` begins at 00:00 of its date in the calendar's zone. ``today`` is that zone's
    date. A day that has begun is done: it is given and stays given (a swap moves only what it
    holds)."""
    return door_date(start_date, day) <= today


def started_days(start_date: date, days: int, today: date) -> int:
    """How many days have begun by ``today``: 0 before day 1, at most ``days``. Days begin in
    order, so these are days 1 to the result."""
    return max(0, min(days, (today - start_date).days + 1))


# -------------------------------------------------------------------------------- buying

# Days between "buy it" and the day it is given: a shop trip, or a parcel on its way.
LEAD_DAYS = {"shop": 2, "online": 7}
STATUS_ORDER = ("idea", "to_buy", "ordered", "arrived", "wrapped", "given")
NOT_BOUGHT = ("idea", "to_buy")


def source_of(source: str | None, link_url: str | None) -> str:
    """Where it is bought. Unset: an item with a link is an online order, else a shop."""
    if source in LEAD_DAYS:
        return source
    return "online" if link_url else "shop"


def default_buy_by(day_date: date, source: str) -> date:
    return day_date - timedelta(days=LEAD_DAYS[source])


def next_status(status: str, source: str) -> str:
    """One tick forward. Buying in a shop means it is at home; an online order has to arrive."""
    if status in NOT_BOUGHT:
        return "ordered" if source == "online" else "arrived"
    index = STATUS_ORDER.index(status)
    return STATUS_ORDER[min(index + 1, len(STATUS_ORDER) - 1)]


def prep_action(gift_name: str | None, status: str) -> str:
    """What tomorrow's gift still needs tonight: plan, buy, wait, wrap or nothing (ready)."""
    if not gift_name:
        return "plan"
    if status in NOT_BOUGHT:
        return "buy"
    if status == "ordered":
        return "wait"
    return "wrap" if status == "arrived" else "ready"


def first_line(text: str | None, limit: int = 80) -> str | None:
    """The short "where to hide" line of the notes, for the Today card and the Home widget."""
    for line in (text or "").splitlines():
        line = " ".join(line.split())
        if line:
            return line if len(line) <= limit else line[: limit - 1].rstrip() + "…"
    return None


# ------------------------------------------------------------------------------ birthdays

# A birthday that passed with a gift still to buy stays on the list this many days.
GRACE_DAYS = 7
# From this many days before the birthday a gift that is not bought shows amber.
SOON_DAYS = 14
# A leap year, to check a day against its month when the birth year is not known.
_LEAP = 2024


def valid_birthday(month: int, day: int, year: int | None = None) -> bool:
    """A real day of the year: no 31 April, no 30 February. 29 February needs a leap birth year
    when the year is known."""
    if not 1 <= month <= 12 or day < 1:
        return False
    return day <= monthrange(_LEAP if year is None else year, month)[1]


def birthday_in(year: int, month: int, day: int) -> date:
    """The birthday's date in ``year``. In a year without 29 February it is kept on the 28th."""
    if (month, day) == (2, 29) and not isleap(year):
        return date(year, 2, 28)
    return date(year, month, day)


def next_birthday(month: int, day: int, today: date) -> date:
    """The birthday that is today or still to come."""
    this_year = birthday_in(today.year, month, day)
    return this_year if this_year >= today else birthday_in(today.year + 1, month, day)


def last_birthday(month: int, day: int, today: date) -> date:
    """The most recent birthday before today."""
    this_year = birthday_in(today.year, month, day)
    return this_year if this_year < today else birthday_in(today.year - 1, month, day)


def shown_birthday(
    month: int, day: int, today: date, gift_on: bool, bought_years: Container[int]
) -> date:
    """The birthday a row is about. Its year is the key of the gift row, so it is the year of the
    birthday itself, never just today's year.

    Normally the next one. A birthday that passed in the last ``GRACE_DAYS`` days with its gift
    still not bought stays (a late gift is still a gift); after that the year rolls over. With
    the "Gift?" switch off nothing is waited for, so there is no grace.
    """
    last = last_birthday(month, day, today)
    if gift_on and (today - last).days <= GRACE_DAYS and last.year not in bought_years:
        return last
    return next_birthday(month, day, today)


def gift_is_due(days: int, gift_on: bool, bought: bool) -> bool:
    """Amber: a gift is wanted, is not bought, and the day is within two weeks or has passed."""
    return gift_on and not bought and days <= SOON_DAYS
