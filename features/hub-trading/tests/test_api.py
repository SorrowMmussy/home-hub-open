"""The /api/trading routes: login required, filters, ET times, sources, manual runs."""

from datetime import datetime, timedelta

from fastapi import FastAPI
from fastapi.testclient import TestClient
from homehub.core.ratelimit import RateLimiter
from sqlalchemy.orm import Session

from homehub_trading.models import HIGH, LOW, MEDIUM, CalendarEvent, FetchRun, utcnow
from homehub_trading.sources.base import NewsDraft
from homehub_trading.store import save_news
from tests.conftest import FakeRunner

ROUTES = [
    ("GET", "/api/trading/news"),
    ("GET", "/api/trading/calendar"),
    ("GET", "/api/trading/sources"),
    ("GET", "/api/trading/crawl/latest"),
    ("GET", "/api/trading/crawl/live"),
    ("GET", "/api/trading/crawl/sweep"),
    ("POST", "/api/trading/spider/run"),
]


def test_every_route_needs_login(anon: TestClient, runner: FakeRunner) -> None:
    for method, path in ROUTES:
        assert anon.request(method, path).status_code == 401, path
    assert runner.calls == []


def test_every_trading_route_is_listed_here(app: FastAPI) -> None:
    """Sleeve D's routes are listed in ``tests/test_contrarian_api.py``."""
    paths = {
        p
        for p in app.openapi()["paths"]
        if p.startswith("/api/trading") and not p.startswith("/api/trading/contrarian/")
    }
    assert paths == {p for _, p in ROUTES}


def seed_news(session: Session) -> None:
    now = utcnow()
    save_news(
        session,
        "alpha",
        [
            NewsDraft("1", "https://x.example/1", "FOMC holds rates", "Powell speaks", now),
            NewsDraft("2", "https://x.example/2", "Tariffs on steel rise", "", now),
            NewsDraft("3", "https://x.example/3", "Local 100% news_story", "", now),
            NewsDraft("4", "https://x.example/4", "Old CPI story", "", now - timedelta(days=3)),
        ],
        now,
    )
    session.commit()


def test_news_filters(client: TestClient, session: Session) -> None:
    seed_news(session)
    r = client.get("/api/trading/news")
    assert r.status_code == 200
    assert [n["title"] for n in r.json()] == [
        "Local 100% news_story",
        "Tariffs on steel rise",
        "FOMC holds rates",
    ]  # the 3-day-old story is outside the default 24 h
    fomc = r.json()[2]
    assert fomc["importance"] == "high" and fomc["category"] == "fed"
    assert fomc["published_at"].endswith("Z") or fomc["published_at"].endswith("+00:00")

    def titles(**params: object) -> list[str]:
        res = client.get("/api/trading/news", params=params)
        assert res.status_code == 200, res.text
        return [n["title"] for n in res.json()]

    assert titles(category="geopolitics") == ["Tariffs on steel rise"]
    assert titles(tag="fomc") == ["FOMC holds rates"]
    assert titles(tag="fom") == []  # whole tags only
    assert titles(q="powell") == ["FOMC holds rates"]
    assert titles(q="100%") == ["Local 100% news_story"]  # LIKE wildcards are escaped
    assert titles(q="_") == ["Local 100% news_story"]
    assert titles(min_importance="high") == ["FOMC holds rates"]
    assert len(titles(since=(utcnow() - timedelta(days=5)).isoformat())) == 4
    assert titles(limit=1) == ["Local 100% news_story"]
    assert client.get("/api/trading/news", params={"limit": 0}).status_code == 422
    assert client.get("/api/trading/news", params={"category": "nope"}).status_code == 422
    assert client.get("/api/trading/news", params={"tag": "a'; drop"}).status_code == 422


def add_event(session: Session, name: str, at: datetime, importance: int) -> None:
    session.add(
        CalendarEvent(
            source="t",
            external_id=name,
            name=name,
            category="macro",
            scheduled_at=at,
            importance=importance,
            url="",
        )
    )
    session.commit()


def test_calendar_range_importance_and_et(client: TestClient, session: Session) -> None:
    add_event(session, "CPI", datetime(2026, 3, 11, 12, 30), HIGH)  # 8:30 EDT
    add_event(session, "Auction", datetime(2026, 3, 10, 17, 0), LOW)
    add_event(session, "Late", datetime(2026, 3, 13, 0, 30), MEDIUM)  # Mar 12, 8:30 pm ET
    r = client.get("/api/trading/calendar", params={"from": "2026-03-10", "to": "2026-03-12"})
    assert r.status_code == 200
    body = r.json()
    assert [e["name"] for e in body] == ["Auction", "CPI", "Late"]
    cpi = body[1]
    assert cpi["scheduled_at_et"].startswith("2026-03-11T08:30:00-04:00")
    assert cpi["scheduled_at"].startswith("2026-03-11T12:30:00")
    assert cpi["importance"] == "high"
    r = client.get(
        "/api/trading/calendar",
        params={"from": "2026-03-10", "to": "2026-03-11", "min_importance": "medium"},
    )
    assert [e["name"] for e in r.json()] == ["CPI"]
    bad = client.get("/api/trading/calendar", params={"from": "2026-03-10", "to": "2026-03-01"})
    assert bad.status_code == 422


def test_sources_health(client: TestClient, session: Session) -> None:
    t = datetime(2026, 11, 24, 12)
    session.add_all(
        [
            FetchRun(
                source="bls",
                started_at=t,
                finished_at=t,
                ok=False,
                error="HTTP 403 from www.bls.gov",
            ),
            FetchRun(source="bea", started_at=t, finished_at=t, ok=True, items_new=12),
        ]
    )
    session.commit()
    r = client.get("/api/trading/sources")
    assert r.status_code == 200
    rows = {s["name"]: s for s in r.json()}
    assert rows["bls"]["ok"] is False and rows["bls"]["error"] == "HTTP 403 from www.bls.gov"
    assert rows["bls"]["last_ok_at"] is None
    assert rows["bea"]["ok"] is True and rows["bea"]["items_new"] == 12
    assert rows["edgar"]["enabled"] is False and rows["edgar"]["ok"] is None
    assert rows["gdelt"]["min_interval_seconds"] == 900


def test_manual_run_is_rate_limited(client: TestClient, app: FastAPI, runner: FakeRunner) -> None:
    app.state.trading_run_limiter = RateLimiter(1, 60)
    r = client.post("/api/trading/spider/run")
    assert r.status_code == 202 and r.json() == {"started": True, "force": False}
    assert runner.calls == [False]
    again = client.post("/api/trading/spider/run", params={"force": "true"})
    assert again.status_code == 429
    assert int(again.headers["Retry-After"]) >= 1
    assert runner.calls == [False]


def test_manual_run_force_and_failures_release_the_lock(client: TestClient, app: FastAPI) -> None:
    calls: list[bool] = []

    def broken(force: bool) -> object:
        calls.append(force)
        raise RuntimeError("boom")

    app.state.trading_runner = broken
    app.state.trading_run_limiter = RateLimiter(10, 60)
    with TestClient(app, raise_server_exceptions=False) as c:
        c.cookies = client.cookies
        assert c.post("/api/trading/spider/run", params={"force": "true"}).status_code in (202, 500)
        app.state.trading_runner = FakeRunner()
        assert c.post("/api/trading/spider/run").status_code == 202  # lock was released
    assert calls == [True]
