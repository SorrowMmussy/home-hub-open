"""Parsing every format the sources speak, from hand-written synthetic fixtures."""

from datetime import date, datetime

import pytest

from homehub_trading.parsers import ParseError, parse_feed, parse_ics
from homehub_trading.sources.calendars import fomc_events, parse_fomc, parse_treasury
from homehub_trading.sources.edgar import parse_submissions
from homehub_trading.sources.gdelt import clean_title, parse_gdelt
from tests.helpers import fixture


def test_rss() -> None:
    entries = parse_feed(fixture("feed_alpha.rss.xml"))
    assert len(entries) == 4
    fed = entries[0]
    assert fed.title == "Fed Holds Rates Steady in an Example Story"
    assert fed.external_id == "alpha-1001"
    assert fed.url.startswith("https://news.example.com/2026/03/18/fed-holds-rates.html?")
    assert "<b>Federal Reserve</b>" in fed.summary  # raw; the store strips HTML
    assert fed.published_at == datetime(2026, 3, 18, 18, 5)
    assert entries[1].published_at == datetime(2026, 3, 19, 1, 30)  # -0400 -> UTC
    assert entries[2].external_id == "https://alpha.example.com/wrap-1"  # no guid: the link
    assert entries[3].title == ""


def test_rss_with_non_rfc_date() -> None:
    entries = parse_feed(fixture("feed_beta.rss.xml"))
    assert entries[1].published_at == datetime(2026, 3, 18, 15, 0)


def test_atom() -> None:
    entries = parse_feed(fixture("feed_gamma.atom.xml"))
    assert [e.url for e in entries] == [
        "https://gamma.example.org/fed-steady",  # the alternate link, not rel=self
        "https://gamma.example.org/cpi-feb",
    ]
    assert entries[0].external_id == "urn:example:gamma:501"
    assert entries[0].published_at == datetime(2026, 3, 18, 18, 10)
    assert entries[1].published_at == datetime(2026, 3, 11, 12, 31)  # <updated> fallback
    assert entries[1].summary == "Consumer prices rose more than expected."


def test_feed_rejects_entity_bombs_and_garbage() -> None:
    with pytest.raises(ParseError):
        parse_feed(fixture("evil.xml"))
    with pytest.raises(ParseError):
        parse_feed(b"<html><body>not a feed</body></html>")
    with pytest.raises(ParseError):
        parse_feed(b"\x00\x01 not xml")


def test_ics_with_tzid_folding_alarms_and_dst() -> None:
    events = {e.uid: e for e in parse_ics(fixture("bls.ics").decode())}
    # 2026-03-11 is after the DST switch (EDT, UTC-4); 2026-03-06 is before it (EST, UTC-5).
    assert events["synthetic-cpi-2026-03"].start == datetime(2026, 3, 11, 12, 30)
    assert events["synthetic-cpi-2026-03"].summary == "Consumer Price Index for February 2026"
    assert events["synthetic-cpi-2026-03"].url == "https://bls.example.gov/cpi"
    assert events["synthetic-empsit-2026-03"].start == datetime(2026, 3, 6, 13, 30)
    assert events["synthetic-empsit-2026-03"].summary == "Employment Situation for February 2026"
    assert events["synthetic-jolts-2026-11"].start == datetime(2026, 11, 3, 15, 0)  # EST again
    ppi = events["synthetic-ppi-2026-11"]
    assert ppi.all_day and ppi.start == datetime(2026, 11, 13)
    assert len(events) == 5


def test_ics_utc_escapes_and_floating_time() -> None:
    events = parse_ics(fixture("bea.ics").decode())
    assert events[0].summary == (
        "Gross Domestic Product, 4th Quarter and Year 2025 (Advance Estimate)"
    )
    assert events[0].start == datetime(2026, 2, 26, 13, 30)
    assert events[1].start == datetime(2026, 3, 13, 12, 30)
    assert events[2].start == datetime(2026, 3, 20, 14, 0)  # floating, X-WR-TIMEZONE = NY (EDT)


def test_ics_rejects_other_files() -> None:
    with pytest.raises(ParseError):
        parse_ics("<html>403 Access Denied</html>")


def test_fomc_page() -> None:
    meetings = parse_fomc(fixture("fomc.html").decode())
    assert [(m.last_day, m.sep, m.minutes_released) for m in meetings] == [
        (date(2027, 1, 27), False, None),
        (date(2027, 3, 17), True, None),
        (date(2026, 5, 1), False, date(2026, 5, 20)),  # "Apr/May 30-1"
        (date(2026, 12, 9), True, None),  # the notation vote is skipped
    ]


def test_fomc_events_times() -> None:
    meetings = parse_fomc(fixture("fomc.html").decode())
    events = {e.external_id: e for e in fomc_events(meetings)}
    dec = "fomc-2026-12-09"
    assert events[f"{dec}-decision"].scheduled_at == datetime(2026, 12, 9, 19, 0)  # 2 pm EST
    assert events[f"{dec}-press"].scheduled_at == datetime(2026, 12, 9, 19, 30)
    assert f"{dec}-sep" in events
    assert events[f"{dec}-minutes"].name == "FOMC minutes (expected)"
    assert events[f"{dec}-minutes"].scheduled_at == datetime(2026, 12, 30, 19, 0)
    may = "fomc-2026-05-01"
    assert events[f"{may}-decision"].scheduled_at == datetime(2026, 5, 1, 18, 0)  # 2 pm EDT
    assert f"{may}-sep" not in events
    assert events[f"{may}-minutes"].name == "FOMC minutes"
    assert events[f"{may}-minutes"].scheduled_at == datetime(2026, 5, 20, 18, 0)


def test_fomc_page_without_meetings_is_an_error() -> None:
    with pytest.raises(ParseError):
        parse_fomc("<html>maintenance</html>")


def test_treasury_json() -> None:
    events = parse_treasury(fixture("treasury_upcoming.json"))
    assert [(e.name, e.scheduled_at) for e in events] == [
        ("Treasury 10-Year Note auction ($39B)", datetime(2026, 3, 10, 17, 0)),  # 1 pm EDT
        ("Treasury 13-Week Bill auction", datetime(2026, 11, 23, 16, 30)),  # default 11:30 EST
        ("Treasury 2-Year FRN auction", datetime(2026, 11, 24, 18, 0)),
    ]
    assert events[0].external_id == "91282CZZ1-2026-03-10"
    with pytest.raises(ParseError):
        parse_treasury(b"<html>")
    with pytest.raises(ParseError):
        parse_treasury(b'{"not": "a list"}')


def test_gdelt_json() -> None:
    drafts = parse_gdelt(fixture("gdelt_artlist.json"))
    assert [d.title for d in drafts] == [
        "S&P 500 closes at a record as tech rallies",
        "Recession fears grow as tariffs bite",
        "Treasury yields slip",
    ]
    assert drafts[0].published_at == datetime(2026, 11, 24, 20, 15)
    assert drafts[0].summary == "via wire.example.net"
    assert drafts[2].published_at is None
    assert parse_gdelt(b"") == []
    assert parse_gdelt(b"{}") == []
    with pytest.raises(ParseError):
        parse_gdelt(b"Please limit requests to one every 5 seconds")


def test_gdelt_titles_are_tidied() -> None:
    assert clean_title("Ohio board approves 4 - year plan | Example Star - Gazette") == (
        "Ohio board approves 4-year plan"
    )
    assert clean_title("Why U . S . drills sell , makers say") == (
        "Why U. S. drills sell, makers say"
    )
    assert clean_title("Short | Site") == "Short | Site"


def test_edgar_submissions_json() -> None:
    drafts = parse_submissions(
        fixture("edgar_submissions.json"), "AAPL", 999999, datetime(2026, 11, 13)
    )
    assert [d.title for d in drafts] == [
        "Example Devices Inc. (AAPL) 8-K: results of operations",
        "Example Devices Inc. (AAPL) 8-K: officer or director change",
    ]
    first = drafts[0]
    assert first.url == (
        "https://www.sec.gov/Archives/edgar/data/999999/000099999926000101/ex-20261120.htm"
    )
    assert first.published_at == datetime(2026, 11, 20, 21, 30, 40)
    assert first.default_category == "earnings"
    assert list(first.tickers) == ["AAPL"]
    assert "sec-8k" in first.tags
    assert drafts[1].default_category == "company"
    with pytest.raises(ParseError):
        parse_submissions(b"[]", "AAPL", 1, datetime(2026, 1, 1))
