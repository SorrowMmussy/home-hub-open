"""FRED release calendar: dates of the big US data releases, including upcoming ones.

Replaces the BLS calendar (www.bls.gov answers 403 to bots). FRED's ``fred/release/dates``
lists the release dates of one release, future ones too with
``include_release_dates_with_no_data=true`` (FRED knows about a month ahead). FRED gives dates
only, so each release gets its usual New York release time from :data:`RELEASES`.

The key comes from ``HUB_TRADING_FRED_API_KEY``. Without it the source is skipped. The key is
only sent to ``api.stlouisfed.org`` (as a secret query parameter: never in the cache, the
stored URL, errors or logs).
"""

import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

from homehub_trading.http import PoliteClient, host_of
from homehub_trading.parsers import ParseError
from homehub_trading.sources.base import CALENDAR_INTERVAL, Batch, EventDraft, Kind, SourceSkipped
from homehub_trading.text import et_to_utc

FRED_HOST = "api.stlouisfed.org"
RELEASE_DATES = (
    f"https://{FRED_HOST}/fred/release/dates?release_id={{release_id}}&file_type=json"
    "&include_release_dates_with_no_data=true&sort_order=desc&limit=40"
)
RELEASE_PAGE = "https://fred.stlouisfed.org/releases/{release_id}"
PAST_WINDOW = timedelta(days=7)
FUTURE_WINDOW = timedelta(days=400)
_KEY = re.compile(r"^[a-z0-9]{32}$")
AT_0830 = time(8, 30)
AT_1000 = time(10, 0)
AT_0815 = time(8, 15)
AT_0915 = time(9, 15)


@dataclass(frozen=True)
class FredRelease:
    release_id: int
    name: str  # our event name; it drives importance through rules.EVENT_RULES
    at: time  # usual release time, New York


# IDs looked up with fred/releases on 2026-11-24. FRED has no ISM data (removed in 2016), no
# Conference Board consumer confidence and no dates for existing home sales (release 291).
# Housing starts, new home sales and durable goods come from the Census calendar instead
# (sources/schedules.py): it has the real release times and a year of dates.
RELEASES: tuple[FredRelease, ...] = (
    FredRelease(10, "Consumer Price Index (CPI)", AT_0830),
    FredRelease(50, "Employment Situation (nonfarm payrolls)", AT_0830),
    FredRelease(46, "Producer Price Index (PPI)", AT_0830),
    FredRelease(9, "Retail sales (Advance Monthly Sales for Retail and Food Services)", AT_0830),
    FredRelease(180, "Initial jobless claims (Unemployment Insurance Weekly Claims)", AT_0830),
    FredRelease(54, "Personal Income and Outlays (PCE)", AT_0830),
    FredRelease(53, "Gross Domestic Product (GDP)", AT_0830),
    FredRelease(192, "Job Openings and Labor Turnover Survey (JOLTS)", AT_1000),
    # Added 2026-11-24 (each one checked live: FRED lists upcoming dates for it).
    FredRelease(194, "ADP National Employment Report", AT_0815),
    FredRelease(
        91, "University of Michigan consumer sentiment (Surveys of Consumers, final)", AT_1000
    ),
    FredRelease(13, "Industrial Production and Capacity Utilization (G.17)", AT_0915),
    FredRelease(321, "Empire State Manufacturing Survey", AT_0830),
    FredRelease(351, "Philadelphia Fed Manufacturing Business Outlook Survey", AT_0830),
)


class MissingKey(SourceSkipped):
    """``HUB_TRADING_FRED_API_KEY`` is not set."""


def parse_release_dates(body: bytes, release_id: int) -> list[date]:
    """``fred/release/dates`` JSON -> the release dates of ``release_id``."""
    try:
        data = json.loads(body)
        rows = data["release_dates"]
    except (ValueError, KeyError, TypeError):
        raise ParseError(f"FRED answered unexpected JSON for release {release_id}") from None
    if not isinstance(rows, list):
        raise ParseError(f"FRED answered unexpected JSON for release {release_id}")
    out: list[date] = []
    for row in rows:
        if not isinstance(row, dict) or row.get("release_id") != release_id:
            continue
        try:
            out.append(date.fromisoformat(str(row.get("date"))))
        except ValueError:
            continue
    return out


def release_events(release: FredRelease, days: list[date]) -> list[EventDraft]:
    return [
        EventDraft(
            external_id=f"fred-{release.release_id}-{day.isoformat()}",
            name=release.name,
            scheduled_at=et_to_utc(day, release.at),
            url=RELEASE_PAGE.format(release_id=release.release_id),
        )
        for day in sorted(set(days))
    ]


@dataclass
class FredSource:
    api_key: str = field(default="", repr=False)
    releases: tuple[FredRelease, ...] = RELEASES
    name: str = "fred"
    kind: Kind = "calendar"
    min_interval: timedelta = field(default=CALENDAR_INTERVAL)

    def key(self) -> str:
        key = self.api_key.strip()
        if not key:
            raise MissingKey(
                "HUB_TRADING_FRED_API_KEY is not set, so the fred source is skipped "
                "(a free key: https://fredaccount.stlouisfed.org/apikey)"
            )
        if not _KEY.match(key):
            raise ValueError("HUB_TRADING_FRED_API_KEY is not a 32-character FRED key")
        return key

    def fetch(self, client: PoliteClient, now: datetime) -> Batch:
        key = self.key()
        events: list[EventDraft] = []
        for release in self.releases:
            url = RELEASE_DATES.format(release_id=release.release_id)
            if host_of(url) != FRED_HOST:  # the key never goes anywhere else
                raise ValueError(f"refusing to send the FRED key to {host_of(url)}")
            r = client.get(url, conditional=False, secret_params={"api_key": key})
            for ev in release_events(release, parse_release_dates(r.body, release.release_id)):
                if now - PAST_WINDOW <= ev.scheduled_at <= now + FUTURE_WINDOW:
                    events.append(ev)
        return Batch(events=events)
