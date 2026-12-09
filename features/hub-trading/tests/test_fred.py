"""The FRED release-calendar source: parsing, the release-time table (DST), skipping without a
key, keeping the key out of every stored or logged text, and merging with BEA events.
All JSON is hand-written with made-up dates; no network."""

import logging
from datetime import date, datetime, time

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from homehub_trading.config import TradingConfig
from homehub_trading.http import redact
from homehub_trading.models import HIGH, LOW, MEDIUM, CalendarEvent, FetchRun, HttpCache
from homehub_trading.parsers import ParseError
from homehub_trading.rules import event_family, event_importance
from homehub_trading.sources import all_sources, enabled_sources
from homehub_trading.sources.base import Batch, EventDraft, Source
from homehub_trading.sources.calendars import IcsCalendarSource
from homehub_trading.sources.fred import (
    RELEASE_DATES,
    RELEASES,
    FredRelease,
    FredSource,
    parse_release_dates,
    release_events,
)
from homehub_trading.spider import run_sources
from homehub_trading.store import save_events
from tests.helpers import Web, fixture
from tests.test_spider import Fixed, clock

KEY = "0123456789abcdef0123456789abcdef"  # made up, the right shape
NOW = datetime(2026, 2, 20, 12, 0)
BY_ID = {r.release_id: r for r in RELEASES}
BEA_URL = "https://bea.example.gov/schedule.ics"


def fred_url(release_id: int, key: str = KEY) -> str:
    return f"{RELEASE_DATES.format(release_id=release_id)}&api_key={key}"


def fred_web(*release_ids: int) -> Web:
    web = Web()
    for rid in release_ids:
        web.add(fred_url(rid), fixture(f"fred_release_{rid}.json"))
    return web


def fred(*release_ids: int, key: str = KEY) -> FredSource:
    return FredSource(api_key=key, releases=tuple(BY_ID[r] for r in release_ids))


def events(db: Session) -> list[CalendarEvent]:
    return list(db.scalars(select(CalendarEvent).order_by(CalendarEvent.scheduled_at)))


# ------------------------------------------------------------------------------ parsing


def test_parse_release_dates_keeps_only_good_rows_of_that_release() -> None:
    days = parse_release_dates(fixture("fred_release_10.json"), 10)
    assert days == [date(2026, 7, 15), date(2026, 3, 11), date(2026, 2, 12), date(2025, 1, 15)]


@pytest.mark.parametrize(
    "body", [b"<html>", b"[]", b'{"error_code": 400}', b'{"release_dates": 1}']
)
def test_parse_release_dates_rejects_unexpected_json(body: bytes) -> None:
    with pytest.raises(ParseError):
        parse_release_dates(body, 10)


def test_release_ids_are_unique_and_cover_the_big_releases() -> None:
    assert len({r.release_id for r in RELEASES}) == len(RELEASES)
    assert {10, 50, 46, 192, 9, 180, 54, 53, 194, 91, 13, 321, 351} == set(BY_ID)


# -------------------------------------------------------------------- time table + DST


@pytest.mark.parametrize(
    ("release_id", "day", "utc"),
    [
        (10, date(2026, 1, 13), datetime(2026, 1, 13, 13, 30)),  # EST: 08:30 = 13:30 UTC
        (10, date(2026, 7, 14), datetime(2026, 7, 14, 12, 30)),  # EDT: 08:30 = 12:30 UTC
        (50, date(2026, 3, 6), datetime(2026, 3, 6, 13, 30)),  # Friday before DST starts
        (50, date(2026, 3, 9), datetime(2026, 3, 9, 12, 30)),  # Monday after (Mar 8)
        (180, date(2026, 11, 5), datetime(2026, 11, 5, 13, 30)),  # after DST ends (Nov 1)
        (192, date(2026, 2, 3), datetime(2026, 2, 3, 15, 0)),  # JOLTS 10:00 EST
        (192, date(2026, 6, 2), datetime(2026, 6, 2, 14, 0)),  # JOLTS 10:00 EDT
    ],
)
def test_release_time_table_is_dst_safe(release_id: int, day: date, utc: datetime) -> None:
    (ev,) = release_events(BY_ID[release_id], [day])
    assert ev.scheduled_at == utc
    assert ev.external_id == f"fred-{release_id}-{day.isoformat()}"
    assert ev.url == f"https://fred.stlouisfed.org/releases/{release_id}"


def test_same_day_twice_is_one_event() -> None:
    r = FredRelease(1, "Consumer Price Index (CPI)", time(8, 30))
    assert len(release_events(r, [date(2026, 1, 1), date(2026, 1, 1)])) == 1


def test_release_times() -> None:
    at = {r.release_id: r.at for r in RELEASES}
    assert at[192] == time(10, 0)
    assert all(at[r] == time(8, 30) for r in (10, 50, 46, 9, 180, 54, 53))


@pytest.mark.parametrize(
    ("release_id", "importance"),
    [
        (10, HIGH),
        (50, HIGH),
        (54, HIGH),
        (53, HIGH),
        (46, MEDIUM),
        (9, MEDIUM),
        (192, MEDIUM),
        (180, MEDIUM),
    ],
)
def test_importance_comes_from_the_rules(release_id: int, importance: int) -> None:
    assert event_importance(BY_ID[release_id].name)[0] == importance
    assert event_family(BY_ID[release_id].name)


def test_regional_claims_are_not_the_national_release() -> None:
    assert event_importance("State Unemployment Insurance Weekly Claims Report") == (LOW, "growth")


# ------------------------------------------------------------------------- the source


def test_fetch_saves_events_in_the_window(factory: sessionmaker[Session]) -> None:
    web = fred_web(10, 192)
    reports = run_sources(factory, [fred(10, 192)], web.client(), now=clock(NOW))
    # Older than a week before NOW: CPI 2026-02-12, JOLTS 2026-02-03, CPI 2025-01-15.
    assert (reports[0].status, reports[0].new) == ("ok", 3)
    with factory() as db:
        got = [(e.name, e.scheduled_at, e.importance, e.sources) for e in events(db)]
    assert got == [
        (
            "Job Openings and Labor Turnover Survey (JOLTS)",
            datetime(2026, 3, 10, 14, 0),
            MEDIUM,
            ["fred"],
        ),
        ("Consumer Price Index (CPI)", datetime(2026, 3, 11, 12, 30), HIGH, ["fred"]),
        ("Consumer Price Index (CPI)", datetime(2026, 7, 15, 12, 30), HIGH, ["fred"]),
    ]
    again = run_sources(factory, [fred(10, 192)], web.client(), force=True, now=clock(NOW))
    assert (again[0].new, again[0].updated) == (0, 0)


def test_no_key_skips_the_source_not_the_run(factory: sessionmaker[Session]) -> None:
    web = Web()
    other = Fixed(Batch(events=[EventDraft("e1", "Something", NOW)]))
    reports = run_sources(factory, [fred(10, key=""), other], web.client(), now=clock(NOW))
    assert [r.status for r in reports] == ["skipped", "ok"]
    assert "HUB_TRADING_FRED_API_KEY" in (reports[0].error or "")
    assert web.requests == []  # not a single request went out
    with factory() as db:
        assert [r.source for r in db.scalars(select(FetchRun))] == ["fixed"]


def test_config_reads_the_key_and_keeps_it_out_of_repr() -> None:
    config = TradingConfig.from_env({"HUB_TRADING_FRED_API_KEY": f" {KEY} "})
    assert config.fred_api_key == KEY
    assert KEY not in repr(config)
    (source,) = [s for s in all_sources(config) if s.name == "fred"]
    assert isinstance(source, FredSource) and source.api_key == KEY
    assert KEY not in repr(source)
    names = {s.name for s in enabled_sources(TradingConfig())}
    assert "fred" in names and "bls" not in names  # BLS answers 403: off by default
    on = TradingConfig.from_env({"HUB_TRADING_SOURCES_ENABLED": "bls"})
    assert "bls" in {s.name for s in enabled_sources(on)}


def test_key_goes_only_to_fred_requests(factory: sessionmaker[Session]) -> None:
    web = fred_web(10)
    web.add("https://api.stlouisfed.org/robots.txt", "User-agent: *\nDisallow:\n")
    run_sources(factory, [fred(10)], web.client(), now=clock(NOW))
    data = [r for r in web.requests if r.url.path == "/fred/release/dates"]
    robots = [r for r in web.requests if r.url.path == "/robots.txt"]
    assert len(data) == 1 and data[0].url.params["api_key"] == KEY
    assert data[0].url.host == "api.stlouisfed.org"
    assert robots and all("api_key" not in str(r.url) for r in robots)


def test_key_never_lands_in_errors_cache_or_logs(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    def leaky(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, content=f"bad request {request.url}".encode())

    web = Web()
    web.routes[fred_url(10)] = leaky
    web.add(fred_url(53), fixture("fred_release_53.json"), ETag='"e1"')
    caplog.set_level(logging.DEBUG)
    failed = run_sources(factory, [fred(10)], web.client(retries=0), now=clock(NOW))
    assert failed[0].status == "failed"
    assert failed[0].error == "HTTP 500 from api.stlouisfed.org"
    worked = run_sources(factory, [fred(53)], web.client(), force=True, now=clock(NOW))
    assert worked[0].status == "ok"
    with factory() as db:
        texts = [str(r.error) for r in db.scalars(select(FetchRun))]
        texts += [c.url for c in db.scalars(select(HttpCache))]
        texts += [e.url for e in db.scalars(select(CalendarEvent))]
    assert RELEASE_DATES.format(release_id=53) in texts  # cached by the bare URL
    assert caplog.records, "httpx should have logged the requests"
    texts += [r.getMessage() for r in caplog.records]
    assert not [t for t in texts if KEY in t]
    assert any("api_key=REDACTED" in r.getMessage() for r in caplog.records)


def test_a_malformed_key_fails_without_echoing_it(factory: sessionmaker[Session]) -> None:
    bad = "not-a-key&x=1"
    web = Web()
    reports = run_sources(factory, [fred(10, key=bad)], web.client(), now=clock(NOW))
    assert reports[0].status == "failed"
    assert bad not in (reports[0].error or "")
    assert web.requests == []


def test_redact() -> None:
    assert redact(f"GET https://h/x?a=1&api_key={KEY}&b=2") == (
        "GET https://h/x?a=1&api_key=REDACTED&b=2"
    )
    assert redact(f"apikey={KEY} token=abc") == "apikey=REDACTED token=REDACTED"
    assert redact("nothing secret here") == "nothing secret here"


# -------------------------------------------------------------------- dedupe with BEA


def bea_and_fred_web() -> Web:
    web = fred_web(53, 54)
    web.add(BEA_URL, fixture("bea.ics"))
    return web


@pytest.mark.parametrize("fred_first", [False, True])
def test_gdp_and_pce_from_bea_and_fred_are_one_event(
    factory: sessionmaker[Session], fred_first: bool
) -> None:
    bea = IcsCalendarSource("bea", BEA_URL)
    order: list[Source] = [fred(53, 54), bea] if fred_first else [bea, fred(53, 54)]
    run_sources(factory, order, bea_and_fred_web().client(), now=clock(NOW))
    first, second = ("fred", "bea") if fred_first else ("bea", "fred")
    with factory() as db:
        got = {(e.scheduled_at, e.source, tuple(e.sources)) for e in events(db)}
    assert got == {
        (datetime(2026, 2, 26, 13, 30), first, (first, second)),  # GDP
        (datetime(2026, 3, 13, 12, 30), first, (first, second)),  # PCE (after DST)
        (datetime(2026, 3, 20, 14, 0), "bea", ("bea",)),  # tourism: BEA only
        (datetime(2026, 3, 26, 12, 30), "fred", ("fred",)),  # GDP: FRED only
    }
    # A second round changes nothing and creates nothing.
    again = run_sources(factory, order, bea_and_fred_web().client(), force=True, now=clock(NOW))
    assert [(r.new, r.updated) for r in again] == [(0, 0), (0, 0)]


def test_different_releases_at_the_same_time_stay_apart(session: Session) -> None:
    at = datetime(2026, 3, 11, 12, 30)
    save_events(session, "bea", [EventDraft("a", "Personal Income and Outlays", at)], NOW)
    save_events(session, "fred", [EventDraft("b", "Consumer Price Index (CPI)", at)], NOW)
    save_events(session, "fred", [EventDraft("c", "Something unknown", at)], NOW)
    save_events(session, "bea", [EventDraft("d", "Something unknown", at)], NOW)
    assert len(events(session)) == 4
