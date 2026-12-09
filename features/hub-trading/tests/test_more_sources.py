"""The wider source list: Census, ECB, EIA and CFTC schedules, EDGAR top 50 + insider filings,
official feeds and the rules for the new categories. All fixtures are hand-written; no network.
"""

from datetime import date, datetime, time, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from homehub_trading import rules
from homehub_trading.config import DEFAULT_FEEDS, TradingConfig
from homehub_trading.models import HIGH, LOW, MEDIUM, CalendarEvent, NewsItem
from homehub_trading.parsers import ParseError
from homehub_trading.sources import OFFICIAL_FEEDS, all_sources, enabled_sources
from homehub_trading.sources.edgar import TOP_COMPANIES, EdgarSource, parse_submissions
from homehub_trading.sources.feeds import FeedSource
from homehub_trading.sources.fred import RELEASES, release_events
from homehub_trading.sources.schedules import (
    CENSUS_CALENDAR,
    CFTC_COT_SCHEDULE,
    ECB_CALENDAR,
    EIA_WPSR_SCHEDULE,
    CensusSource,
    CftcCotSource,
    EcbMeetingsSource,
    EiaPetroleumSource,
    cot_events,
    ecb_events,
    parse_census,
    parse_cot_schedule,
    parse_ecb_meetings,
    parse_wpsr_exceptions,
    wpsr_events,
)
from homehub_trading.spider import run_sources
from homehub_trading.store import save_events
from tests.helpers import Web, fixture

NOW = datetime(2026, 11, 24, 12, 0)  # a Tuesday


def text(name: str) -> str:
    return fixture(name).decode()


def events(db: Session) -> list[CalendarEvent]:
    return list(db.scalars(select(CalendarEvent).order_by(CalendarEvent.scheduled_at)))


def news(db: Session) -> list[NewsItem]:
    return list(db.scalars(select(NewsItem).order_by(NewsItem.published_at.desc())))


# ------------------------------------------------------------------------------- Census


def test_census_calendar_rows_times_and_links() -> None:
    drafts = parse_census(text("census_calendar.html"))
    assert [(d.name, d.scheduled_at) for d in drafts] == [
        (
            "Advance Monthly Sales for Retail and Food Services, February 2026",
            datetime(2026, 3, 16, 12, 30),  # 8:30 EDT
        ),
        (
            "Advance Report on Durable Goods: Manufacturers' Shipments, Inventories, and Orders,"
            " December 2026",
            datetime(2027, 1, 27, 13, 30),  # 8:30 EST
        ),
        (
            "New Residential Construction (Building Permits, Housing Starts, and Housing"
            " Completions), February 2026",
            datetime(2026, 3, 17, 12, 30),
        ),
        ("New Residential Sales, February 2026", datetime(2026, 3, 24, 14, 0)),  # no script text
    ]  # the header row and the row without a date are skipped
    assert drafts[0].url == "https://www.census.gov/retail/sales.html"
    assert drafts[3].url == CENSUS_CALENDAR
    assert drafts[0].external_id == (
        "census-advance-monthly-sales-for-retail-and-food-services-february-2026"
    )
    with pytest.raises(ParseError):
        parse_census("<html>maintenance</html>")


def test_census_retail_sales_merge_with_fred(session: Session) -> None:
    retail = next(r for r in RELEASES if r.release_id == 9)
    save_events(session, "fred", release_events(retail, [date(2026, 3, 16)]), NOW)
    save_events(session, "census", parse_census(text("census_calendar.html")), NOW)
    rows = {e.name: e for e in events(session)}
    assert len(rows) == 4
    merged = rows[retail.name]
    assert merged.sources == ["fred", "census"] and merged.importance == MEDIUM
    durable = next(e for n, e in rows.items() if "Durable Goods" in n)
    assert (durable.importance, durable.category) == (MEDIUM, "growth")


def test_census_source_keeps_the_window(factory: sessionmaker[Session]) -> None:
    web = Web()
    web.add(CENSUS_CALENDAR, fixture("census_calendar.html"))
    now = datetime(2026, 3, 20, 12, 0)
    reports = run_sources(factory, [CensusSource()], web.client(), now=lambda: now)
    assert (reports[0].status, reports[0].new) == ("ok", 4)
    late = datetime(2026, 6, 1, 12, 0)  # the March rows are history now
    assert len(CensusSource().fetch(web.client(), late).events) == 1


# ---------------------------------------------------------------------------------- ECB


def test_ecb_meetings_only_decision_days() -> None:
    days = parse_ecb_meetings(text("ecb_calendar.html"))
    assert days == [date(2026, 12, 17), date(2027, 6, 10)]  # no day 1, no non-monetary, no Feb 31
    with pytest.raises(ParseError):
        parse_ecb_meetings("<dl><dt>25/11/2026</dt><dd>non-monetary policy meeting</dd></dl>")


def test_ecb_events_are_frankfurt_time_dst_safe() -> None:
    by_id = {e.external_id: e for e in ecb_events([date(2026, 12, 17), date(2027, 6, 10)])}
    assert by_id["ecb-2026-12-17-decision"].scheduled_at == datetime(2026, 12, 17, 13, 15)  # CET
    assert by_id["ecb-2026-12-17-press"].scheduled_at == datetime(2026, 12, 17, 13, 45)
    assert by_id["ecb-2027-06-10-decision"].scheduled_at == datetime(2027, 6, 10, 12, 15)  # CEST
    assert {e.country for e in by_id.values()} == {"EU"}
    for e in by_id.values():
        assert rules.event_importance(e.name) == (MEDIUM, "central-banks")


def test_ecb_source(factory: sessionmaker[Session]) -> None:
    web = Web()
    web.add(ECB_CALENDAR, fixture("ecb_calendar.html"))
    reports = run_sources(factory, [EcbMeetingsSource()], web.client(), now=lambda: NOW)
    assert (reports[0].status, reports[0].new) == ("ok", 4)
    with factory() as db:
        assert {e.country for e in events(db)} == {"EU"}


# ---------------------------------------------------------------------------------- EIA


def test_wpsr_exceptions() -> None:
    assert parse_wpsr_exceptions(text("eia_wpsr_schedule.html")) == {
        date(2026, 11, 6): (date(2026, 11, 12), time(12, 0)),
        date(2026, 12, 25): (date(2026, 12, 31), time(12, 0)),
    }  # the header and the broken row are skipped
    with pytest.raises(ParseError):
        parse_wpsr_exceptions("<html>Access denied</html>")


def test_wpsr_is_wednesday_1030_unless_moved() -> None:
    out = wpsr_events(NOW, parse_wpsr_exceptions(text("eia_wpsr_schedule.html")))
    by_id = {e.external_id: e for e in out}
    assert list(by_id) == [
        f"eia-wpsr-{d}"
        for d in (
            *("2026-11-13", "2026-11-20", "2026-11-27", "2026-12-04", "2026-12-11"),
            *("2026-12-18", "2026-12-25", "2027-01-01", "2027-01-08", "2027-01-15"),
        )
    ]  # a week back, 60 days ahead
    usual = by_id["eia-wpsr-2026-11-20"]
    assert usual.scheduled_at == datetime(2026, 11, 25, 15, 30)  # Wed 10:30 EST
    assert usual.name == "EIA Weekly Petroleum Status Report (crude oil inventories)"
    moved = by_id["eia-wpsr-2026-12-25"]
    assert moved.scheduled_at == datetime(2026, 12, 31, 17, 0)  # Thu 12:00 EST
    assert moved.name.endswith("(moved by a holiday)")
    assert rules.event_importance(usual.name) == (MEDIUM, "energy")
    summer = wpsr_events(datetime(2026, 7, 1, 12, 0), {})
    assert summer[1].scheduled_at == datetime(2026, 7, 1, 14, 30)  # Wed 10:30 EDT


def test_eia_source_updates_a_moved_week(factory: sessionmaker[Session]) -> None:
    web = Web()
    web.add(EIA_WPSR_SCHEDULE, "<table><tr><td>Weekly Petroleum Status Report</td></tr></table>")
    source = EiaPetroleumSource()
    first = run_sources(factory, [source], web.client(), now=lambda: NOW)
    assert (first[0].status, first[0].new) == ("ok", 10)
    web.add(EIA_WPSR_SCHEDULE, fixture("eia_wpsr_schedule.html"))
    later = NOW + timedelta(hours=7)
    second = run_sources(factory, [source], web.client(), now=lambda: later)
    assert (second[0].new, second[0].updated) == (0, 1)  # same event, new time
    web.add(EIA_WPSR_SCHEDULE, "<html>maintenance</html>")
    third = run_sources(factory, [source], web.client(), now=lambda: later, force=True)
    assert third[0].status == "failed"  # never guess a schedule from a broken page


# --------------------------------------------------------------------------------- CFTC


def test_cot_schedule() -> None:
    days = parse_cot_schedule(text("cftc_cot_schedule.html"))
    assert days == [
        (date(2026, 6, 5), False),
        (date(2026, 6, 12), False),
        (date(2026, 11, 20), False),
        (date(2026, 11, 30), True),  # November 31 and "tbd" are dropped
        (date(2026, 12, 4), False),
    ]
    out = cot_events(days)
    assert out[0].scheduled_at == datetime(2026, 6, 5, 19, 30)  # 3:30 pm EDT
    assert out[2].scheduled_at == datetime(2026, 11, 20, 20, 30)  # 3:30 pm EST
    assert out[3].name == "CFTC Commitments of Traders report (delayed by a holiday)"
    assert rules.event_importance(out[3].name) == (LOW, "positioning")
    with pytest.raises(ParseError):
        parse_cot_schedule("<html>Release Schedule</html>")


def test_cot_source(factory: sessionmaker[Session]) -> None:
    web = Web()
    web.add(CFTC_COT_SCHEDULE, fixture("cftc_cot_schedule.html"))
    reports = run_sources(factory, [CftcCotSource()], web.client(), now=lambda: NOW)
    assert (reports[0].status, reports[0].new) == ("ok", 3)  # June is history


# -------------------------------------------------------------------------------- EDGAR


def test_edgar_watches_the_top_50_and_matches_the_ticker_rules() -> None:
    assert len(TOP_COMPANIES) == 50
    assert len(set(TOP_COMPANIES.values())) == 50
    assert set(TOP_COMPANIES) == set(rules.TICKERS)


def test_edgar_form4_is_one_item_per_company_and_day() -> None:
    drafts = parse_submissions(fixture("edgar_form4.json"), "AAPL", 999999, datetime(2026, 11, 13))
    assert [d.title for d in drafts] == [
        "Example Devices Inc. (AAPL) 8-K: other events",
        "Example Devices Inc. (AAPL): insider Form 4 filings on 2026-11-20",
        "Example Devices Inc. (AAPL): insider Form 4 filings on 2026-11-19",
    ]  # two Form 4s on the 20th are one item; form 144 and the old Form 4 are skipped
    insider = drafts[1]
    assert insider.external_id == "form4-999999-2026-11-20"
    assert insider.published_at == datetime(2026, 11, 20, 22, 40)  # the first of that day
    assert insider.url == (
        "https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=999999&type=4"
        "&dateb=20261120&owner=include&count=40"
    )
    assert list(insider.tags) == ["insider", "sec-form4"]


def test_edgar_insider_items_are_low_importance(factory: sessionmaker[Session]) -> None:
    web = Web()
    web.add("https://data.sec.gov/submissions/CIK0000999999.json", fixture("edgar_form4.json"))
    source = EdgarSource(contact="ops@example.com", companies={"AAPL": 999999})
    now = datetime(2026, 11, 21)
    reports = run_sources(factory, [source], web.client(), now=lambda: now)
    assert (reports[0].status, reports[0].new) == ("ok", 3)
    again = run_sources(factory, [source], web.client(), now=lambda: now, force=True)
    assert (again[0].new, again[0].updated) == (0, 0)
    with factory() as db:
        insider = [n for n in news(db) if "insider" in n.tags]
        assert len(insider) == 2
        assert {(n.category, n.importance) for n in insider} == {("insider", LOW)}
        assert insider[0].tickers == ["AAPL"]


# ------------------------------------------------------------------- feeds and registry


def test_central_bank_feed_items(factory: sessionmaker[Session]) -> None:
    web = Web()
    url = "https://cb.example.eu/rss/press.html"
    web.add(url, fixture("feed_centralbank.rss.xml"))
    source = FeedSource("ecb-press", url, "central-banks", ("central-banks", "ecb"))
    now = datetime(2026, 12, 17, 14, 0)
    reports = run_sources(factory, [source], web.client(), now=lambda: now)
    assert reports[0].new == 3
    with factory() as db:
        decision, speech, prices = news(db)
    assert (decision.category, decision.importance) == ("central-banks", MEDIUM)
    assert (speech.category, speech.importance) == ("central-banks", LOW)
    assert {"central-banks", "ecb"} <= set(speech.tags)
    assert speech.url == "https://cb.example.eu/press/key/2026/sp261216.html"  # a relative link
    assert (prices.category, prices.importance) == ("macro", HIGH)  # a real match wins


def test_registry_has_the_new_sources() -> None:
    config = TradingConfig()
    names = [s.name for s in all_sources(config)]
    assert len(names) == len(set(names))
    wanted = {"census", "ecb-meetings", "eia-petroleum", "cftc-cot", "ecb-press", "boe-news"}
    wanted |= {"boj-news", "boc-press", "snb-press", "eia-today", "wsj-markets", "cnbc-earnings"}
    assert wanted <= set(names) and wanted <= {s.name for s in enabled_sources(config)}
    by_name = {s.name: s for s in all_sources(config)}
    for name, url, _category, tags in OFFICIAL_FEEDS:
        assert url.startswith("https://") and tags
        assert by_name[name].min_interval >= timedelta(minutes=15)
    assert len({url for _, url in DEFAULT_FEEDS}) == len(DEFAULT_FEEDS)
    # HUB_TRADING_FEEDS replaces the headline list, not the official feeds.
    custom = TradingConfig.from_env({"HUB_TRADING_FEEDS": "one=https://one.example/rss"})
    assert {"one", "ecb-press"} <= {s.name for s in all_sources(custom)}
    assert "wsj-markets" not in {s.name for s in all_sources(custom)}


# -------------------------------------------------------------------------------- rules


@pytest.mark.parametrize(
    ("headline", "tags", "category", "importance"),
    [
        (
            "ECB cuts interest rates by 25 basis points",
            {"central-banks", "rates"},
            "central-banks",
            MEDIUM,
        ),
        (
            "Lagarde: the European Central Bank will stay the course",
            {"central-banks"},
            "central-banks",
            MEDIUM,
        ),
        ("Bank of Japan's Ueda hints at a hike", {"central-banks"}, "central-banks", MEDIUM),
        ("Fed and ECB diverge on policy", {"fed", "central-banks"}, "fed", MEDIUM),
        ("Powell says the central bank will be patient", {"fed"}, "fed", MEDIUM),
        ("Crude oil jumps as OPEC trims output", {"energy", "geopolitics"}, "energy", LOW),
        ("Gasoline stocks fall, EIA says", {"energy"}, "energy", LOW),
        ("Insider selling picks up at chipmakers", {"insider"}, "insider", LOW),
    ],
)
def test_new_tag_rules(headline: str, tags: set[str], category: str, importance: int) -> None:
    c = rules.classify(headline)
    assert (set(c.tags), c.category, c.importance) == (tags, category, importance)


def test_social_and_insider_tags_cap_importance_and_fix_the_category() -> None:
    loud = "Nvidia to the moon after CPI and the FOMC rate decision"
    assert rules.classify(loud).importance == HIGH
    social = rules.classify(loud, "social", ["social"])
    assert (social.category, social.importance) == ("social", LOW)
    assert social.tickers == ["NVDA"] and "cpi" in social.tags  # still searchable
    insider = rules.classify(
        "Example Devices Inc. (AAPL): insider Form 4 filings", "insider", ["insider"]
    )
    assert (insider.category, insider.importance) == ("insider", LOW)


def test_top_50_tickers_by_symbol_and_name() -> None:
    c = rules.classify("Home Depot and Caterpillar report; AMD, $T and McDonald's next, PLTR last")
    assert c.tickers == ["PLTR", "HD", "AMD", "MCD", "T", "CAT"]
    assert rules.classify("AT&T, Goldman Sachs and ServiceNow report").tickers == ["GS", "NOW", "T"]
    quiet = "The cat sat now; GE-style RTX 5090 cards, MS Office, PM shift, HD video, KO punch"
    assert rules.classify(quiet).tickers == []
    assert rules.classify("Intuitive Surgical and San Francisco").tickers == []
    assert rules.classify("COCA COLA CO 8-K; RTX Corp 8-K").tickers == ["KO", "RTX"]  # SEC names


@pytest.mark.parametrize(
    ("name", "importance", "category"),
    [
        (
            "University of Michigan consumer sentiment (Surveys of Consumers, final)",
            MEDIUM,
            "sentiment",
        ),
        ("ADP National Employment Report", MEDIUM, "jobs"),
        ("Industrial Production and Capacity Utilization (G.17)", LOW, "growth"),
        ("Empire State Manufacturing Survey", LOW, "growth"),
        ("Philadelphia Fed Manufacturing Business Outlook Survey", LOW, "growth"),
        ("New Residential Sales, February 2026", LOW, "housing"),
        (
            "New Residential Construction (Building Permits, Housing Starts), May 2026",
            LOW,
            "housing",
        ),
        ("U.S. International Trade in Goods and Services, November 2026", MEDIUM, "trade"),
        ("Construction Spending (Construction Put in Place), November 2026", LOW, "macro"),
    ],
)
def test_new_event_rules(name: str, importance: int, category: str) -> None:
    assert rules.event_importance(name) == (importance, category)


def test_new_fred_release_times() -> None:
    at = {r.release_id: r.at for r in RELEASES}
    assert (at[194], at[91], at[13]) == (time(8, 15), time(10, 0), time(9, 15))
    assert at[321] == at[351] == time(8, 30)
    for release in RELEASES:
        assert rules.event_importance(release.name) != (LOW, "macro"), release.name
