"""Scheduled-event sources: BLS and BEA release calendars (ICS), FOMC meetings (HTML) and
Treasury auctions (TreasuryDirect JSON).
"""

import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

from homehub_trading.http import PoliteClient
from homehub_trading.parsers import ParseError, parse_ics
from homehub_trading.sources.base import CALENDAR_INTERVAL, Batch, EventDraft, Kind
from homehub_trading.text import et_to_utc, parse_12h, plain_text

PAST_WINDOW = timedelta(days=7)  # keep a week of history, drop older calendar entries
FUTURE_WINDOW = timedelta(days=400)

BLS_ICS = "https://www.bls.gov/schedule/news_release/bls.ics"
BEA_ICS = "https://www.bea.gov/news/schedule/ics/online-calendar-subscription.ics"
FOMC_PAGE = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"
TREASURY_UPCOMING = "https://www.treasurydirect.gov/TA_WS/securities/upcoming?format=json"


def _in_window(at: datetime, now: datetime) -> bool:
    return now - PAST_WINDOW <= at <= now + FUTURE_WINDOW


@dataclass
class IcsCalendarSource:
    """A release calendar published as an iCalendar file (BLS, BEA)."""

    name: str
    url: str
    link: str = ""
    kind: Kind = "calendar"
    min_interval: timedelta = field(default=CALENDAR_INTERVAL)

    def fetch(self, client: PoliteClient, now: datetime) -> Batch:
        r = client.get(self.url)
        if r.not_modified:
            return Batch(not_modified=True)
        events = []
        for ev in parse_ics(r.text()):
            if not _in_window(ev.start, now):
                continue
            # An all-day entry has no release time; 8:30 ET is when BLS/BEA releases go out.
            at = et_to_utc(ev.start.date(), time(8, 30)) if ev.all_day else ev.start
            events.append(
                EventDraft(
                    external_id=ev.uid[:200],
                    name=plain_text(ev.summary, 300),
                    scheduled_at=at,
                    url=ev.url if ev.url.startswith("http") else self.link,
                )
            )
        return Batch(events=events)


# ------------------------------------------------------------------------------------ FOMC

_MONTHS = {
    m: i
    for i, m in enumerate(
        ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1
    )
}
_PANEL = re.compile(r">\s*(\d{4}) FOMC Meetings\s*<")
_MEETING = re.compile(r'<div class="[^"]*\bfomc-meeting"')
_MONTH = re.compile(r"fomc-meeting__month[^>]*>\s*<strong>([^<]+)</strong>")
_DATE = re.compile(r"fomc-meeting__date[^>]*>([^<]+)<")
_RELEASED = re.compile(r"\(Released ([A-Z][a-z]+ \d{1,2}, \d{4})\)")
DECISION_TIME = time(14, 0)
PRESS_TIME = time(14, 30)
MINUTES_LAG = timedelta(days=21)


@dataclass(frozen=True)
class FomcMeeting:
    last_day: date
    sep: bool
    minutes_released: date | None


def parse_fomc(html: str) -> list[FomcMeeting]:
    """Scheduled meetings from the Fed's FOMC calendar page (notation votes are skipped)."""
    meetings: list[FomcMeeting] = []
    panels = _PANEL.split(html)
    # split() gives [before, year, panel, year, panel, ...]
    for year_text, panel in zip(panels[1::2], panels[2::2], strict=True):
        year = int(year_text)
        for chunk in _MEETING.split(panel)[1:]:
            month_m, date_m = _MONTH.search(chunk), _DATE.search(chunk)
            if not month_m or not date_m:
                continue
            months_text, days_text = month_m.group(1).strip(), date_m.group(1).strip()
            if not re.fullmatch(r"\d{1,2}(-\d{1,2})?\*?", days_text):
                continue  # "22 (notation vote)", "unscheduled", ...
            months = [_MONTHS.get(m.strip()[:3].lower()) for m in months_text.split("/")]
            end_month = months[-1]
            if end_month is None:
                continue
            last = int(days_text.rstrip("*").split("-")[-1])
            # "Dec/Jan 31-1" would roll into the next year.
            end_year = year + 1 if months[0] == 12 and end_month == 1 else year
            released = _RELEASED.search(chunk)
            meetings.append(
                FomcMeeting(
                    last_day=date(end_year, end_month, last),
                    sep=days_text.endswith("*"),
                    minutes_released=(
                        datetime.strptime(released.group(1), "%B %d, %Y").date()
                        if released
                        else None
                    ),
                )
            )
    if not meetings:
        raise ParseError("no FOMC meetings found on the calendar page")
    return meetings


def fomc_events(meetings: list[FomcMeeting], link: str = FOMC_PAGE) -> list[EventDraft]:
    out: list[EventDraft] = []
    for m in meetings:
        key = f"fomc-{m.last_day.isoformat()}"
        decision = et_to_utc(m.last_day, DECISION_TIME)
        out.append(EventDraft(f"{key}-decision", "FOMC rate decision (statement)", decision, link))
        out.append(
            EventDraft(
                f"{key}-press", "FOMC press conference", et_to_utc(m.last_day, PRESS_TIME), link
            )
        )
        if m.sep:
            out.append(
                EventDraft(
                    f"{key}-sep", "FOMC Summary of Economic Projections (SEP)", decision, link
                )
            )
        if m.minutes_released:
            minutes_at, name = et_to_utc(m.minutes_released, DECISION_TIME), "FOMC minutes"
        else:
            expected = m.last_day + MINUTES_LAG
            minutes_at, name = et_to_utc(expected, DECISION_TIME), "FOMC minutes (expected)"
        out.append(EventDraft(f"{key}-minutes", name, minutes_at, link))
    return out


@dataclass
class FomcSource:
    name: str = "fomc"
    url: str = FOMC_PAGE
    kind: Kind = "calendar"
    min_interval: timedelta = field(default=CALENDAR_INTERVAL)

    def fetch(self, client: PoliteClient, now: datetime) -> Batch:
        r = client.get(self.url)
        if r.not_modified:
            return Batch(not_modified=True)
        events = fomc_events(parse_fomc(r.text()), self.url)
        return Batch(events=[e for e in events if _in_window(e.scheduled_at, now)])


# -------------------------------------------------------------------------------- Treasury

BILL_CLOSE = time(11, 30)
COUPON_CLOSE = time(13, 0)


def parse_treasury(body: bytes) -> list[EventDraft]:
    """TreasuryDirect ``securities/upcoming`` JSON -> one event per auction."""
    try:
        data = json.loads(body)
    except ValueError:
        raise ParseError("TreasuryDirect did not answer JSON") from None
    if not isinstance(data, list):
        raise ParseError("TreasuryDirect answered unexpected JSON")
    out: list[EventDraft] = []
    for a in data:
        if not isinstance(a, dict):
            continue
        day_text = str(a.get("auctionDate") or a.get("competitiveAuctionCloseDate") or "")
        try:
            day = datetime.fromisoformat(day_text[:19]).date()
        except ValueError:
            continue
        kind = str(a.get("securityType") or a.get("type") or "Security").strip()
        term = str(a.get("securityTerm") or "").strip()
        at = parse_12h(str(a.get("competitiveAuctionCloseTime") or "")) or (
            BILL_CLOSE if kind == "Bill" else COUPON_CLOSE
        )
        label = kind
        if str(a.get("tips") or "") == "Yes" or "TIPS" in str(a.get("securityTermWeekYear", "")):
            label = "TIPS"
        elif str(a.get("floatingRate") or "") == "Yes":
            label = "FRN"
        name = plain_text(f"Treasury {term} {label} auction".replace("  ", " "), 300)
        cusip = re.sub(r"[^A-Z0-9]", "", str(a.get("cusip") or "").upper())
        amount = str(a.get("offeringAmount") or "").strip()
        out.append(
            EventDraft(
                external_id=f"{cusip or name}-{day.isoformat()}",
                name=name + (f" (${int(amount) / 1e9:.0f}B)" if amount.isdigit() else ""),
                scheduled_at=et_to_utc(day, at),
                url="https://www.treasurydirect.gov/auctions/upcoming/",
            )
        )
    return out


@dataclass
class TreasurySource:
    name: str = "treasury"
    url: str = TREASURY_UPCOMING
    kind: Kind = "calendar"
    min_interval: timedelta = field(default=CALENDAR_INTERVAL)

    def fetch(self, client: PoliteClient, now: datetime) -> Batch:
        r = client.get(self.url)
        if r.not_modified:
            return Batch(not_modified=True)
        return Batch(events=parse_treasury(r.body))
