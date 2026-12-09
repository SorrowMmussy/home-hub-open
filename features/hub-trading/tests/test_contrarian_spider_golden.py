"""the spider does not know sleeve D. With no company tracked and with 60, a spider run
makes the same requests (method, address, conditional headers, User-Agent), stores the same rows
and ``/api/trading/news``, ``/sources`` and ``/crawl/sweep`` answer the same, also after the
contrarian events job has linked the spider's stories and left its caches and cursors, and on
the spider's next run after that."""

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
from fastapi.testclient import TestClient
from homehub.app import create_app
from homehub.core.db import make_engine, make_session_factory
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from homehub_trading.config import TradingConfig
from homehub_trading.contrarian import newsroom, store
from homehub_trading.contrarian.jobs import Scanner
from homehub_trading.contrarian.models import CompanyNews
from homehub_trading.models import NewsItem
from homehub_trading.runner import run_recorded
from homehub_trading.settings import ContrarianSettings, SignalsSettings
from homehub_trading.sources import enabled_sources
from homehub_trading.sources.feeds import FeedSource
from tests.conftest import PASSWORD, TRADING, USERNAME, FakeRunner, make_settings, prepare_database
from tests.dfakes import CONTACT, Clock, FakeProvider, PathWeb
from tests.helpers import Web, fixture

FEEDS = {
    "alpha": ("https://alpha.example.com/rss", "feed_alpha.rss.xml"),
    "beta": ("https://beta.example.com/rss", "feed_beta.rss.xml"),
    "gamma": ("https://gamma.example.org/atom", "feed_gamma.atom.xml"),
}
ROUTES = ("/api/trading/news", "/api/trading/sources", "/api/trading/crawl/sweep")
TIME = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:\d\d)?")
RANDOM = re.compile(r'"(run_id|duration_ms)":("[0-9a-f]+"|\d+)')  # a uuid, a stopwatch


@dataclass
class Install:
    factory: sessionmaker[Session]
    client: TestClient
    folder: Path


def install(folder: Path, tracked: int) -> Install:
    """A fresh Hub database with ``tracked`` companies on the owner's watchlist (one of them
    is in the feeds' headlines), and the app on it."""
    folder.mkdir(parents=True)
    settings = make_settings(folder)
    prepare_database(settings)
    factory = make_session_factory(make_engine(settings))
    with factory() as db:
        for n in range(tracked):
            symbol, name = ("NVDA", "Nvidia Corp") if n == 0 else (f"TK{n:02d}", f"Tracked {n} Inc")
            store.upsert_company(
                db,
                symbol=symbol,
                exchange="Nasdaq",
                cik=5000 + n,
                name=name,
                core_name=name.removesuffix(" Corp").removesuffix(" Inc"),
                tracking="owner",
                in_universe=True,
            )
        db.commit()
    app = create_app(settings, eps=[TRADING])
    app.state.trading_runner = FakeRunner()
    client = TestClient(app)
    client.__enter__()
    r = client.post("/api/auth/login", json={"username": USERNAME, "password": PASSWORD})
    assert r.status_code == 200
    return Install(factory, client, folder)


# The request headers that say what the spider asks and who asks: compared on both installs.
HEADERS = ("if-none-match", "if-modified-since", "user-agent", "accept")
Request = tuple[str, str, tuple[tuple[str, str], ...]]


def spider(target: Install) -> list[Request]:
    """One spider run of the enabled sources plus three fixture feeds (they send validators,
    so the next run asks conditionally); what it asked."""
    web = Web()
    for n, (url, name) in enumerate(FEEDS.values()):
        validators = {"ETag": f'"feed-{n}"', "Last-Modified": "Fri, 20 Nov 2026 12:00:00 GMT"}
        web.routes[url] = httpx.Response(200, content=fixture(name), headers=validators)
    sources = [
        *enabled_sources(TradingConfig()),
        *(FeedSource(n, u) for n, (u, _) in FEEDS.items()),
    ]
    run_recorded(target.factory, sources, web.client(), force=True)
    return [
        (r.method, str(r.url), tuple((h, r.headers[h]) for h in HEADERS if h in r.headers))
        for r in web.requests
    ]


def contrarian_events(target: Install) -> None:
    """The contrarian events job right after the spider (it links the spider's stories)."""
    now = datetime.now(tz=None).replace(microsecond=0)
    scanner = Scanner(
        target.factory,
        SignalsSettings(data_dir=target.folder / "data", sec_contact=CONTACT),
        ContrarianSettings.from_env({}),
        now=Clock(now + timedelta(minutes=1)),
        client=PathWeb().client(),
        provider=FakeProvider(),
    )
    try:
        assert scanner.events().status in ("ok", "partial")
    finally:
        scanner.close()


def answers(target: Install) -> dict[str, Any]:
    out = {}
    for route in ROUTES:
        r = target.client.get(route)
        assert r.status_code == 200, route
        out[route] = RANDOM.sub(r'"\1":0', TIME.sub("T", r.text))
    return out


# Columns that are a wall-clock time of the run itself, so they differ between two installs.
RUN_TIMES = frozenset({"fetched_at"})


def spider_rows(target: Install) -> list[dict[str, object]]:
    """Every row of the spider's news table, every column but the fetch time."""
    table = NewsItem.__table__
    with target.factory() as db:
        rows = db.execute(select(table).order_by(NewsItem.id)).mappings().all()
        return [{k: v for k, v in row.items() if k not in RUN_TIMES} for row in rows]


def test_ac04_the_spider_is_the_same_with_0_and_with_60_tracked_companies(
    tmp_path: Path,
) -> None:
    empty, busy = install(tmp_path / "zero", 0), install(tmp_path / "sixty", 60)
    try:
        asked = spider(empty), spider(busy)
        assert asked[0] == asked[1] and len(asked[0]) > 40
        assert all(any(h == "user-agent" for h, _ in r[2]) for r in asked[0])
        contrarian_events(busy)
        with busy.factory() as db:  # the events job did link the spider's Nvidia story ...
            linked = db.scalar(select(func.count()).select_from(CompanyNews))
            nvda = store.find_company(db, symbol="NVDA")
            assert nvda is not None and linked and newsroom.company_news(db, nvda.id)
            assert store.get_cursor(db, "news:last_id")  # ... and left its cursors
        # ... and the spider's rows and answers are the same as on the install with none
        rows = spider_rows(empty)
        assert rows == spider_rows(busy) and rows
        assert {"sources", "category", "tags", "tickers", "importance"} <= set(rows[0])
        assert {"dedupe_hash", "title_key", "url_key"} <= set(rows[0])
        assert answers(empty) == answers(busy)
        # the spider's next run, after the events job, asks the same, conditionally ...
        again = spider(empty), spider(busy)
        assert again[0] == again[1]
        validators = {h for r in again[0] for h, _ in r[2]} & {"if-none-match", "if-modified-since"}
        assert validators == {"if-none-match", "if-modified-since"}
        # ... and stores and answers the same
        assert spider_rows(empty) == spider_rows(busy)
        assert answers(empty) == answers(busy)
    finally:
        empty.client.__exit__(None, None, None)
        busy.client.__exit__(None, None, None)
