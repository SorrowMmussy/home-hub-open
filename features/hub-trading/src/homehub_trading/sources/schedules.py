"""More scheduled events, each from the publisher's own public page (one request per run):

- ``census``: the Census Bureau's economic indicator calendar (durable goods, housing starts,
  new home sales, retail sales, trade, ...), with the real release times.
- ``ecb-meetings``: ECB Governing Council monetary policy meetings (decision + press conference).
- ``eia-petroleum``: the EIA Weekly Petroleum Status Report (crude oil inventories): Wednesday
  10:30 New York, except the holiday weeks the EIA lists on its schedule page.
- ``cftc-cot``: the CFTC Commitments of Traders report, Fridays 15:30 New York.

The pages are untrusted HTML: only dates, times and names are read out of them, as plain text.
"""

import re
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from homehub_trading.http import PoliteClient
from homehub_trading.parsers import ParseError
from homehub_trading.sources.base import CALENDAR_INTERVAL, Batch, EventDraft, Kind
from homehub_trading.sources.calendars import FUTURE_WINDOW, PAST_WINDOW
from homehub_trading.text import et_to_utc, parse_12h, plain_text, to_utc_naive

CENSUS_CALENDAR = "https://www.census.gov/economic-indicators/calendar-listview.html"
ECB_CALENDAR = "https://www.ecb.europa.eu/press/calendars/mgcgc/html/index.en.html"
EIA_WPSR_SCHEDULE = "https://www.eia.gov/petroleum/supply/weekly/schedule.php"
EIA_WPSR_PAGE = "https://www.eia.gov/petroleum/supply/weekly/"
CFTC_COT_SCHEDULE = (
    "https://www.cftc.gov/MarketReports/CommitmentsofTraders/ReleaseSchedule/index.htm"
)

FRANKFURT = ZoneInfo("Europe/Berlin")
_ROW = re.compile(r"<tr\b[^>]*>(.*?)</tr>", re.IGNORECASE | re.DOTALL)
_CELL = re.compile(r"<t[dh]\b[^>]*>(.*?)</t[dh]>", re.IGNORECASE | re.DOTALL)
_HREF = re.compile(r'<a\b[^>]*\bhref="(/[^"\s<>]*)"', re.IGNORECASE)
_MONTHS = (
    *("january", "february", "march", "april", "may", "june"),
    *("july", "august", "september", "october", "november", "december"),
)


def _in_window(at: datetime, now: datetime, future: timedelta = FUTURE_WINDOW) -> bool:
    return now - PAST_WINDOW <= at <= now + future


def _cells(row: str) -> list[str]:
    return [plain_text(c, 300) for c in _CELL.findall(row)]


def _long_date(value: str) -> date | None:
    """'January 4, 2027' -> date."""
    m = re.fullmatch(r"\s*([A-Za-z]+)\.? (\d{1,2}), (\d{4})\s*", value)
    if not m or m.group(1).lower() not in _MONTHS:
        return None
    try:
        return date(int(m.group(3)), _MONTHS.index(m.group(1).lower()) + 1, int(m.group(2)))
    except ValueError:
        return None


def _slug(value: str) -> str:
    return "-".join(re.findall(r"[a-z0-9]+", value.lower()))


# ---------------------------------------------------------------------------------- Census


def parse_census(html: str, base: str = "https://www.census.gov") -> list[EventDraft]:
    """The Census economic indicator calendar (list view): one event per table row."""
    out: list[EventDraft] = []
    for row in _ROW.findall(html):
        cells = _cells(row)
        if len(cells) < 4:
            continue
        name, day, at, period = (
            cells[0].replace("--", ": "),
            _long_date(cells[1]),
            cells[2],
            cells[3],
        )
        clock = parse_12h(at)
        if not name or day is None or clock is None:
            continue  # the header row, or a row without a date
        href = _HREF.search(row)
        out.append(
            EventDraft(
                external_id=f"census-{_slug(name)[:120]}-{_slug(period)[:40]}",
                name=f"{name}, {period}" if period else name,
                scheduled_at=et_to_utc(day, clock),
                url=base + href.group(1) if href else CENSUS_CALENDAR,
            )
        )
    if not out:
        raise ParseError("no releases found on the Census calendar page")
    return out


# ------------------------------------------------------------------------------------- ECB

_ECB_ENTRY = re.compile(
    r"<dt\b[^>]*>\s*(\d{2})/(\d{2})/(\d{4})\s*</dt>\s*<dd\b[^>]*>(.*?)</dd>",
    re.IGNORECASE | re.DOTALL,
)
ECB_DECISION = time(14, 15)  # Frankfurt time, since July 2022
ECB_PRESS = time(14, 45)


def parse_ecb_meetings(html: str) -> list[date]:
    """Decision days: the day of a monetary policy meeting that ends with a press conference."""
    days: list[date] = []
    for dd, mm, yyyy, text in _ECB_ENTRY.findall(html):
        what = plain_text(text, 300).lower()
        if "non-monetary" in what or "monetary policy meeting" not in what:
            continue
        if "press conference" not in what:
            continue  # day 1 of a two-day meeting
        try:
            days.append(date(int(yyyy), int(mm), int(dd)))
        except ValueError:
            continue
    if not days:
        raise ParseError("no ECB monetary policy meetings found on the calendar page")
    return sorted(set(days))


def ecb_events(days: list[date], link: str = ECB_CALENDAR) -> list[EventDraft]:
    out: list[EventDraft] = []
    for day in days:
        for key, name, at in (
            ("decision", "ECB rate decision (monetary policy statement)", ECB_DECISION),
            ("press", "ECB press conference", ECB_PRESS),
        ):
            when = to_utc_naive(datetime.combine(day, at, tzinfo=FRANKFURT))
            out.append(EventDraft(f"ecb-{day.isoformat()}-{key}", name, when, link, country="EU"))
    return out


# ------------------------------------------------------------------------------------- EIA

WPSR_TIME = time(10, 30)  # New York, Wednesdays
WPSR_AHEAD = timedelta(days=60)
WPSR_NAME = "EIA Weekly Petroleum Status Report (crude oil inventories)"


def parse_wpsr_exceptions(html: str) -> dict[date, tuple[date, time]]:
    """EIA schedule page -> ``{week ending (a Friday): (release day, New York time)}``."""
    if "Weekly Petroleum Status Report" not in html or not _ROW.search(html):
        raise ParseError("the EIA petroleum schedule page looks different")
    out: dict[date, tuple[date, time]] = {}
    for row in _ROW.findall(html):
        cells = _cells(row)
        if len(cells) < 4:
            continue
        week, release, clock = _long_date(cells[0]), _long_date(cells[1]), parse_12h(cells[3])
        if week is not None and release is not None and clock is not None:
            out[week] = (release, clock)
    return out


def wpsr_events(
    now: datetime, exceptions: dict[date, tuple[date, time]], link: str = EIA_WPSR_PAGE
) -> list[EventDraft]:
    """One report per data week (ending on a Friday): the Wednesday after, 10:30 New York,
    unless the EIA moved it."""
    out: list[EventDraft] = []
    friday = (now - PAST_WINDOW - timedelta(days=14)).date()
    friday += timedelta(days=(4 - friday.weekday()) % 7)
    end = (now + WPSR_AHEAD).date()
    while friday <= end:
        moved = friday in exceptions
        day, at = exceptions.get(friday, (friday + timedelta(days=5), WPSR_TIME))
        when = et_to_utc(day, at)
        if _in_window(when, now, WPSR_AHEAD):
            name = WPSR_NAME + (" (moved by a holiday)" if moved else "")
            out.append(EventDraft(f"eia-wpsr-{friday.isoformat()}", name, when, link))
        friday += timedelta(days=7)
    return out


# ------------------------------------------------------------------------------------ CFTC

COT_TIME = time(15, 30)  # New York
_COT_YEAR = re.compile(r">\s*(\d{4}) Release Schedule\s*<")


def parse_cot_schedule(html: str) -> list[tuple[date, bool]]:
    """CFTC release schedule page -> ``(release day, delayed by a holiday)``."""
    out: list[tuple[date, bool]] = []
    parts = _COT_YEAR.split(html)
    # split() gives [before, year, table, year, table, ...]
    for year_text, block in zip(parts[1::2], parts[2::2], strict=True):
        for row in _ROW.findall(block):
            cells = _cells(row)
            if not cells or cells[0].lower() not in _MONTHS:
                continue
            month = _MONTHS.index(cells[0].lower()) + 1
            for cell in cells[1:]:
                m = re.fullmatch(r"(\d{1,2})(\*?)", cell)
                if not m:
                    continue
                try:
                    out.append((date(int(year_text), month, int(m.group(1))), bool(m.group(2))))
                except ValueError:
                    continue
    if not out:
        raise ParseError("no release dates found on the CFTC schedule page")
    return sorted(set(out))


def cot_events(days: list[tuple[date, bool]], link: str = CFTC_COT_SCHEDULE) -> list[EventDraft]:
    return [
        EventDraft(
            f"cftc-cot-{day.isoformat()}",
            "CFTC Commitments of Traders report" + (" (delayed by a holiday)" if delayed else ""),
            et_to_utc(day, COT_TIME),
            link,
        )
        for day, delayed in days
    ]


# --------------------------------------------------------------------------------- sources


@dataclass
class CensusSource:
    name: str = "census"
    url: str = CENSUS_CALENDAR
    kind: Kind = "calendar"
    min_interval: timedelta = field(default=CALENDAR_INTERVAL)

    def fetch(self, client: PoliteClient, now: datetime) -> Batch:
        r = client.get(self.url)
        if r.not_modified:
            return Batch(not_modified=True)
        return Batch(events=[e for e in parse_census(r.text()) if _in_window(e.scheduled_at, now)])


@dataclass
class EcbMeetingsSource:
    name: str = "ecb-meetings"
    url: str = ECB_CALENDAR
    kind: Kind = "calendar"
    min_interval: timedelta = field(default=CALENDAR_INTERVAL)

    def fetch(self, client: PoliteClient, now: datetime) -> Batch:
        r = client.get(self.url)
        if r.not_modified:
            return Batch(not_modified=True)
        events = ecb_events(parse_ecb_meetings(r.text()), self.url)
        return Batch(events=[e for e in events if _in_window(e.scheduled_at, now)])


@dataclass
class EiaPetroleumSource:
    name: str = "eia-petroleum"
    url: str = EIA_WPSR_SCHEDULE
    kind: Kind = "calendar"
    min_interval: timedelta = field(default=CALENDAR_INTERVAL)

    def fetch(self, client: PoliteClient, now: datetime) -> Batch:
        # Not conditional: the weekly dates are computed from ``now``, so a 304 must not
        # stop new weeks from being added.
        r = client.get(self.url, conditional=False)
        return Batch(events=wpsr_events(now, parse_wpsr_exceptions(r.text())))


@dataclass
class CftcCotSource:
    name: str = "cftc-cot"
    url: str = CFTC_COT_SCHEDULE
    kind: Kind = "calendar"
    min_interval: timedelta = field(default=CALENDAR_INTERVAL)

    def fetch(self, client: PoliteClient, now: datetime) -> Batch:
        r = client.get(self.url)
        if r.not_modified:
            return Batch(not_modified=True)
        events = cot_events(parse_cot_schedule(r.text()), self.url)
        return Batch(events=[e for e in events if _in_window(e.scheduled_at, now)])
