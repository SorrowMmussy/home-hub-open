"""The spider against fake sources and a fake web: dedupe across feeds, failure isolation,
minimum intervals, dry runs, ETag handling, and the store's text cleaning."""

from dataclasses import dataclass, field
from datetime import datetime, timedelta

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from homehub_trading.config import TradingConfig
from homehub_trading.dbwrite import holds_write_lock
from homehub_trading.http import PoliteClient
from homehub_trading.models import HIGH, MEDIUM, CalendarEvent, FetchRun, HttpCache, NewsItem
from homehub_trading.runner import select_sources
from homehub_trading.sources import all_sources, enabled_sources
from homehub_trading.sources.base import Batch, EventDraft, Kind, NewsDraft, Source
from homehub_trading.sources.calendars import IcsCalendarSource
from homehub_trading.sources.edgar import EdgarSource, MissingContact
from homehub_trading.sources.feeds import FeedSource
from homehub_trading.spider import run_sources
from homehub_trading.store import save_news
from tests.helpers import Web, fixture

NOW = datetime(2026, 3, 18, 20, 0)
FEEDS = {
    "alpha": ("https://alpha.example.com/rss", "feed_alpha.rss.xml"),
    "beta": ("https://beta.example.com/rss", "feed_beta.rss.xml"),
    "gamma": ("https://gamma.example.org/atom", "feed_gamma.atom.xml"),
}


def web_with_feeds() -> Web:
    web = Web()
    for url, name in FEEDS.values():
        web.add(url, fixture(name))
    return web


def feed_sources() -> list[FeedSource]:
    return [FeedSource(name, url) for name, (url, _) in FEEDS.items()]


def clock(start: datetime = NOW) -> "Ticker":
    return Ticker(start)


@dataclass
class Ticker:
    t: datetime

    def __call__(self) -> datetime:
        return self.t


@dataclass
class Exploding:
    name: str = "exploding"
    kind: Kind = "news"
    min_interval: timedelta = timedelta(minutes=5)

    def fetch(self, client: PoliteClient, now: datetime) -> Batch:
        raise RuntimeError("parser blew up\nsecond line")


@dataclass
class Fixed:
    batch: Batch
    name: str = "fixed"
    kind: Kind = "calendar"
    min_interval: timedelta = timedelta(hours=6)
    calls: list[datetime] = field(default_factory=list)

    def fetch(self, client: PoliteClient, now: datetime) -> Batch:
        self.calls.append(now)
        return self.batch


def news(db: Session) -> list[NewsItem]:
    return list(db.scalars(select(NewsItem).order_by(NewsItem.id)))


def test_same_story_from_three_feeds_is_one_item(factory: sessionmaker[Session]) -> None:
    web = web_with_feeds()
    reports = run_sources(factory, feed_sources(), web.client(), now=clock())
    assert [(r.source, r.status, r.new) for r in reports] == [
        ("alpha", "ok", 3),  # the empty-title item is dropped
        ("beta", "ok", 1),  # Fed story merged by URL, the tariff story is new
        ("gamma", "ok", 1),  # Fed story merged by headline, the CPI story is new
    ]
    assert [r.updated for r in reports] == [0, 1, 1]
    with factory() as db:
        items = news(db)
        fed = [i for i in items if i.title.startswith("Fed Holds")]
        assert len(fed) == 1
        assert fed[0].sources == ["alpha", "beta", "gamma"]
        assert fed[0].source == "alpha"
        assert fed[0].category == "fed"
        assert {"fed", "fomc"} <= set(fed[0].tags)  # "dot plot" from gamma's summary
        assert fed[0].importance == HIGH
        assert len(items) == 5


def test_running_again_adds_nothing(factory: sessionmaker[Session]) -> None:
    web = web_with_feeds()
    run_sources(factory, feed_sources(), web.client(), now=clock())
    again = run_sources(factory, feed_sources(), web.client(), force=True, now=clock())
    assert [(r.new, r.updated) for r in again] == [(0, 0), (0, 0), (0, 0)]


def test_untrusted_text_is_stored_as_plain_text(factory: sessionmaker[Session]) -> None:
    run_sources(factory, feed_sources()[:1], web_with_feeds().client(), now=clock())
    with factory() as db:
        fed = news(db)[0]
    assert "<" not in fed.summary and "alert" not in fed.summary
    assert fed.summary.startswith("The Federal Reserve kept its benchmark rate unchanged.")
    # Instructions inside fetched text are just stored text, nothing acts on them.
    assert "Ignore previous instructions" in fed.summary


def test_short_generic_headlines_do_not_merge(session: Session) -> None:
    drafts = [
        NewsDraft("1", "https://x.example/1", "Markets wrap", "", NOW),
        NewsDraft("2", "https://y.example/2", "Markets wrap", "", NOW),
    ]
    assert save_news(session, "s", drafts, NOW).new == 2


def test_same_headline_days_apart_is_a_new_story(session: Session) -> None:
    title = "Treasury yields climb as investors weigh the outlook"
    save_news(session, "a", [NewsDraft("1", "https://x.example/1", title, "", NOW)], NOW)
    later = NOW + timedelta(days=5)
    c = save_news(session, "b", [NewsDraft("2", "https://y.example/2", title, "", later)], later)
    assert c.new == 1


def test_future_dates_and_bad_urls(session: Session) -> None:
    drafts = [
        NewsDraft("1", "https://x.example/1", "From the future", "", NOW + timedelta(days=3)),
        NewsDraft("2", "javascript:alert(1)", "Bad link", "", NOW),
        NewsDraft("3", "https://x.example/3", "No date", "", None),
    ]
    assert save_news(session, "s", drafts, NOW).new == 2
    assert {i.published_at for i in news(session)} == {NOW}


def test_a_failing_source_does_not_stop_the_others(factory: sessionmaker[Session]) -> None:
    web = web_with_feeds()
    web.add("https://beta.example.com/rss", status=500)
    sources: list[Source] = [Exploding(), *feed_sources()]
    reports = run_sources(factory, sources, web.client(retries=0), now=clock())
    assert [(r.source, r.status) for r in reports] == [
        ("exploding", "failed"),
        ("alpha", "ok"),
        ("beta", "failed"),
        ("gamma", "ok"),
    ]
    assert reports[0].error == "parser blew up second line"
    assert reports[2].error == "HTTP 500 from beta.example.com"
    with factory() as db:
        runs = {r.source: r for r in db.scalars(select(FetchRun))}
        assert not runs["exploding"].ok and runs["exploding"].items_new == 0
        assert runs["alpha"].ok and runs["alpha"].items_new == 3
        assert runs["beta"].error == "HTTP 500 from beta.example.com"
        assert runs["gamma"].finished_at is not None


def test_min_interval_and_failure_retry(factory: sessionmaker[Session]) -> None:
    ok = Fixed(Batch(events=[EventDraft("e1", "Consumer Price Index", NOW + timedelta(days=1))]))
    bad = Exploding(min_interval=timedelta(hours=6))
    now = clock()
    run_sources(factory, [ok, bad], Web().client(), now=now)
    now.t += timedelta(minutes=20)
    reports = run_sources(factory, [ok, bad], Web().client(), now=now)
    # The calendar ran fine 20 min ago (6 h interval); the failed one retries after 15 min.
    assert [r.status for r in reports] == ["skipped", "failed"]
    assert reports[0].next_due == NOW + timedelta(hours=6)
    assert len(ok.calls) == 1
    forced = run_sources(factory, [ok], Web().client(), force=True, now=now)
    assert forced[0].status == "ok" and len(ok.calls) == 2


def test_dry_run_saves_nothing(factory: sessionmaker[Session]) -> None:
    reports = run_sources(
        factory, feed_sources(), web_with_feeds().client(), dry_run=True, now=clock()
    )
    assert [r.fetched for r in reports] == [3, 2, 2]
    with factory() as db:
        for model in (NewsItem, FetchRun, HttpCache):
            assert db.scalar(select(func.count()).select_from(model)) == 0


def test_etag_saved_with_data_and_304_is_not_modified(factory: sessionmaker[Session]) -> None:
    url = "https://alpha.example.com/rss"

    def server(request: httpx.Request) -> httpx.Response:
        if request.headers.get("If-None-Match") == '"a1"':
            return httpx.Response(304)
        return httpx.Response(200, content=fixture("feed_alpha.rss.xml"), headers={"ETag": '"a1"'})

    web = Web()
    web.routes[url] = server
    source = FeedSource("alpha", url)
    run_sources(factory, [source], web.client(), now=clock())
    with factory() as db:
        cached = db.get(HttpCache, url)
        assert cached is not None and cached.etag == '"a1"'
    second = run_sources(factory, [source], web.client(), force=True, now=clock())
    assert second[0].status == "not-modified"
    assert web.requests[-1].headers["If-None-Match"] == '"a1"'


def test_etag_is_rolled_back_when_parsing_fails(factory: sessionmaker[Session]) -> None:
    url = "https://alpha.example.com/rss"
    web = Web()
    web.add(url, b"<html>not a feed</html>", ETag='"broken"')
    reports = run_sources(factory, [FeedSource("alpha", url)], web.client(), now=clock())
    assert reports[0].status == "failed"
    with factory() as db:
        assert db.get(HttpCache, url) is None  # next run fetches the full document again


def test_calendar_events_upsert_and_window(factory: sessionmaker[Session]) -> None:
    url = "https://bls.example.gov/bls.ics"
    web = Web()
    web.add(url, fixture("bls.ics"))
    source = IcsCalendarSource("bls", url, "https://bls.example.gov/")
    now = datetime(2026, 3, 1)
    reports = run_sources(factory, [source], web.client(), now=clock(now))
    assert reports[0].new == 4  # the 2024 entry is outside the window
    with factory() as db:
        events = {e.external_id: e for e in db.scalars(select(CalendarEvent))}
        cpi = events["synthetic-cpi-2026-03"]
        assert (cpi.importance, cpi.category, cpi.url) == (
            HIGH,
            "inflation",
            "https://bls.example.gov/cpi",
        )
        ppi = events["synthetic-ppi-2026-11"]  # all day -> 8:30 ET
        assert ppi.scheduled_at == datetime(2026, 11, 13, 13, 30)
        assert ppi.importance == MEDIUM
        assert events["synthetic-jolts-2026-11"].url == "https://bls.example.gov/"
    web.add(
        url,
        fixture("bls.ics").replace(b"T083000\r\nSUMMARY:Consumer", b"T084500\r\nSUMMARY:Consumer"),
    )
    again = run_sources(factory, [source], web.client(), force=True, now=clock(now))
    assert (again[0].new, again[0].updated) == (0, 1)
    with factory() as db:
        cpi2 = db.scalar(
            select(CalendarEvent).where(CalendarEvent.external_id == "synthetic-cpi-2026-03")
        )
        assert cpi2 is not None and cpi2.scheduled_at == datetime(2026, 3, 11, 12, 45)


def test_edgar_refuses_to_run_without_a_contact(factory: sessionmaker[Session]) -> None:
    web = Web()
    reports = run_sources(factory, [EdgarSource(contact="")], web.client(), now=clock())
    assert reports[0].status == "failed"
    assert "HUB_TRADING_SEC_CONTACT" in (reports[0].error or "")
    assert web.requests == []  # not a single request went out
    with pytest.raises(MissingContact):
        EdgarSource(contact="not an email\r\nX-Evil: 1").user_agent()


def test_edgar_sends_the_contact_only_to_the_sec(factory: sessionmaker[Session]) -> None:
    web = Web()
    web.add(
        "https://data.sec.gov/submissions/CIK0000999999.json", fixture("edgar_submissions.json")
    )
    source = EdgarSource(contact="ops@example.com", companies={"AAPL": 999999})
    reports = run_sources(factory, [source], web.client(), now=clock(datetime(2026, 11, 21)))
    assert (reports[0].status, reports[0].new) == ("ok", 2)
    page = next(r for r in web.requests if r.url.path.startswith("/submissions"))
    assert page.headers["User-Agent"] == "HomeHub-Spider/0.1 ops@example.com"
    robots = next(r for r in web.requests if r.url.path == "/robots.txt")
    assert robots.headers["User-Agent"] == "HomeHub-Spider/0.1"
    assert "ops@example.com" not in repr(source)
    with factory() as db:
        items = news(db)
        assert items[0].tickers == ["AAPL"]
        assert items[0].category == "earnings"


def test_registry_and_config() -> None:
    config = TradingConfig()
    names = [s.name for s in all_sources(config)]
    assert len(names) == len(set(names))
    assert {"bls", "bea", "fomc", "treasury", "fed-press", "fed-speeches", "gdelt", "edgar"} <= set(
        names
    )
    enabled = [s.name for s in enabled_sources(config)]
    assert "edgar" not in enabled  # off by default
    on = TradingConfig.from_env(
        {"HUB_TRADING_SOURCES_ENABLED": "edgar", "HUB_TRADING_SOURCES_DISABLED": "gdelt,bls"}
    )
    assert "edgar" in [s.name for s in enabled_sources(on)]
    assert not {"gdelt", "bls"} & {s.name for s in enabled_sources(on)}
    custom = TradingConfig.from_env({"HUB_TRADING_FEEDS": "one=https://one.example/rss"})
    assert [s.name for s in all_sources(custom) if s.name == "one"] == ["one"]
    assert "cnbc-top" not in [s.name for s in all_sources(custom)]
    assert [s.name for s in select_sources(config, "edgar")] == ["edgar"]
    with pytest.raises(ValueError, match="unknown source"):
        select_sources(config, "nope")
    with pytest.raises(ValueError):
        TradingConfig.from_env({"HUB_TRADING_FEEDS": "Bad Name=https://x.example"})
    with pytest.raises(ValueError):
        TradingConfig.from_env({"HUB_TRADING_FEEDS": "x=file:///etc/passwd"})
    with pytest.raises(ValueError):
        TradingConfig.from_env({"HUB_TRADING_HOST_INTERVAL": "0.1"})
    assert "secret@example.com" not in repr(
        TradingConfig.from_env({"HUB_TRADING_SEC_CONTACT": "secret@example.com"})
    )


def test_min_intervals_are_polite() -> None:
    for s in all_sources(TradingConfig()):
        if s.kind == "calendar":
            assert s.min_interval >= timedelta(hours=6)
        else:
            assert s.min_interval >= timedelta(minutes=5)


def test_no_request_runs_inside_a_write_transaction(factory: sessionmaker[Session]) -> None:
    """Each feed's robots.txt and then the feed: no cache entry may open a write transaction
    that stays open across a request (other writers would wait on the network)."""
    sessions: list[Session] = []

    def tracking() -> Session:
        sessions.append(factory())
        return sessions[-1]

    class Guarded(Web):
        def handle(self, request: httpx.Request) -> httpx.Response:
            assert not any(holds_write_lock(db) for db in sessions), str(request.url)
            return super().handle(request)

    web = Guarded()
    for url, name in FEEDS.values():
        web.add(url, fixture(name), ETag='"e"')
    session_factory: sessionmaker[Session] = tracking  # type: ignore[assignment]
    reports = run_sources(session_factory, feed_sources(), web.client(), now=clock())
    assert [r.status for r in reports] == ["ok"] * 3
    assert sum("robots.txt" in u for u in web.urls()) == 3 and len(web.urls()) == 6
    with factory() as db:
        assert db.scalar(select(func.count()).select_from(HttpCache)) == 6
