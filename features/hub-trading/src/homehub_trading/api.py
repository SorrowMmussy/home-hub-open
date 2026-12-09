"""The trading router, mounted at ``/api/trading``. Every route needs the core login.

Read-only, except ``POST /spider/run`` which starts one manual spider run in the background
(rate limited, one at a time). There are no trading, broker or order routes.
"""

import threading
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, status
from homehub.core.deps import DbSession, current_user
from homehub.core.ratelimit import RateLimiter
from sqlalchemy import String, cast, or_, select

from homehub_trading import crawl_log, queries
from homehub_trading.config import TradingConfig
from homehub_trading.health import source_health
from homehub_trading.models import (
    IMPORTANCE_NAMES,
    IMPORTANCE_VALUES,
    CalendarEvent,
    CrawlEvent,
    NewsItem,
    utcnow,
)
from homehub_trading.schemas import (
    CrawlEventOut,
    CrawlLiveOut,
    CrawlRunOut,
    CrawlSweepOut,
    EventOut,
    NewsOut,
    RunStarted,
    SourceOut,
    SweepSourceOut,
)
from homehub_trading.sources import all_sources
from homehub_trading.text import et_to_utc, utc_to_et

Importance = Literal["low", "medium", "high"]
Category = Literal["macro", "fed", "earnings", "company", "geopolitics", "general"]
Runner = Callable[[bool], object]

MANUAL_RUNS_PER_WINDOW = 1
MANUAL_RUN_WINDOW_SECONDS = 60

router = APIRouter(prefix="/api/trading", tags=["trading"], dependencies=[Depends(current_user)])


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC)


def news_out(n: NewsItem) -> NewsOut:
    return NewsOut(
        id=n.id,
        title=n.title,
        summary=n.summary,
        url=n.url,
        source=n.source,
        sources=n.sources,
        published_at=_utc(n.published_at),
        category=n.category,
        tags=n.tags,
        tickers=n.tickers,
        importance=IMPORTANCE_NAMES.get(n.importance, "low"),
    )


def event_out(e: CalendarEvent) -> EventOut:
    return EventOut(
        id=e.id,
        name=e.name,
        country=e.country,
        category=e.category,
        scheduled_at=_utc(e.scheduled_at),
        scheduled_at_et=utc_to_et(e.scheduled_at),
        importance=IMPORTANCE_NAMES.get(e.importance, "low"),
        previous=e.previous,
        forecast=e.forecast,
        actual=e.actual,
        source=e.source,
        sources=e.sources or [e.source],
        url=e.url,
    )


def _like(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


@router.get("/news", response_model=list[NewsOut])
def list_news(
    db: DbSession,
    since: datetime | None = None,
    category: Annotated[list[Category] | None, Query()] = None,
    tag: Annotated[str | None, Query(max_length=40, pattern=r"^[a-z0-9.-]+$")] = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
    min_importance: Importance = "low",
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[NewsOut]:
    start = since or (utcnow() - timedelta(hours=24))
    if start.tzinfo is not None:
        start = start.astimezone(UTC).replace(tzinfo=None)
    stmt = select(NewsItem).where(
        NewsItem.published_at >= start,
        NewsItem.importance >= IMPORTANCE_VALUES[min_importance],
    )
    if category:
        stmt = stmt.where(NewsItem.category.in_(category))
    if tag:
        stmt = stmt.where(cast(NewsItem.tags, String).like(_like(f'"{tag}"'), escape="\\"))
    if q:
        pattern = _like(q)
        stmt = stmt.where(
            or_(
                NewsItem.title.ilike(pattern, escape="\\"),
                NewsItem.summary.ilike(pattern, escape="\\"),
            )
        )
    rows = db.scalars(
        stmt.order_by(NewsItem.published_at.desc(), NewsItem.id.desc()).limit(limit)
    ).all()
    return [news_out(n) for n in rows]


@router.get("/calendar", response_model=list[EventOut])
def list_calendar(
    db: DbSession,
    from_: Annotated[date | None, Query(alias="from")] = None,
    to: date | None = None,
    min_importance: Importance = "low",
) -> list[EventOut]:
    """Events from the start of ``from`` to the end of ``to`` (New York days, inclusive).
    Defaults: today (ET) and 7 days later."""
    first = from_ or utc_to_et(utcnow()).date()
    last = to or first + timedelta(days=7)
    if last < first:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "'to' is before 'from'")
    if (last - first).days > 400:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "range is over 400 days")
    start = et_to_utc(first, datetime.min.time())
    end = et_to_utc(last + timedelta(days=1), datetime.min.time())
    rows = queries.events_between(db, start, end, IMPORTANCE_VALUES[min_importance])
    return [event_out(e) for e in rows]


@router.get("/sources", response_model=list[SourceOut])
def list_sources(request: Request, db: DbSession) -> list[SourceOut]:
    config: TradingConfig = request.app.state.trading_config
    return source_health(db, config)


def crawl_event_out(e: CrawlEvent) -> CrawlEventOut:
    return CrawlEventOut(
        id=e.id,
        run_id=e.run_id,
        ts=_utc(e.ts),
        kind=e.kind,
        source=e.source,
        host=e.host,
        path=e.path,
        status=e.status,
        outcome=e.outcome,
        reason=e.reason,
        items_new=e.items_new,
        items_updated=e.items_updated,
        items_seen=e.items_seen,
        duration_ms=e.duration_ms,
    )


@router.get("/crawl/latest", response_model=CrawlRunOut | None)
def crawl_latest(db: DbSession) -> CrawlRunOut | None:
    """The newest spider run with all its events (``null`` before the first run)."""
    found = crawl_log.latest_run(db)
    if found is None:
        return None
    run_id, events, running = found
    start = next((e for e in events if e.kind == "run-start"), events[0])
    end = next((e for e in reversed(events) if e.kind == "run-end"), None)
    return CrawlRunOut(
        run_id=run_id,
        started_at=_utc(start.ts),
        finished_at=_utc(end.ts) if end else None,
        running=running,
        force=start.outcome == "forced",
        sources=list(start.planned or []),
        events=[crawl_event_out(e) for e in events],
    )


@router.get("/crawl/live", response_model=CrawlLiveOut)
def crawl_live(db: DbSession, after: Annotated[int, Query(ge=0)] = 0) -> CrawlLiveOut:
    """Events with an id above ``after`` (any run, oldest first, at most 500), for polling
    every 1-2 s during a run; plus the newest run and whether it is still going."""
    events = crawl_log.events_after(db, after)
    run_id = crawl_log.latest_run_id(db)
    return CrawlLiveOut(
        run_id=run_id,
        running=crawl_log.is_running(db, run_id) if run_id else False,
        last_event_id=events[-1].id if events else after,
        events=[crawl_event_out(e) for e in events],
    )


@router.get("/crawl/sweep", response_model=CrawlSweepOut)
def crawl_sweep(request: Request, db: DbSession) -> CrawlSweepOut:
    """The last full sweep: per source, its most recent real fetch (a source skipped as "not
    due" in the newest run still shows what it last read), oldest fetch first. Sources that
    are switched off are left out."""
    config: TradingConfig = request.app.state.trading_config
    off = {s.name for s in all_sources(config) if not config.is_enabled(s.name)}
    out: list[SweepSourceOut] = []
    for fetch in crawl_log.sweep(db):
        if fetch.source in off:
            continue
        end, ok = fetch.end, fetch.last_ok
        out.append(
            SweepSourceOut(
                source=fetch.source,
                run_id=end.run_id,
                fetched_at=_utc(end.ts),
                outcome=end.outcome or "failed",
                reason=end.reason,
                items_new=end.items_new,
                items_updated=end.items_updated,
                items_seen=end.items_seen,
                last_ok_at=_utc(ok.ts) if ok else None,
                last_ok_items=ok.items_seen if ok else None,
                events=[crawl_event_out(e) for e in fetch.events],
            )
        )
    return CrawlSweepOut(sources=out)


_run_lock = threading.Lock()
_manual_limiter = RateLimiter(MANUAL_RUNS_PER_WINDOW, MANUAL_RUN_WINDOW_SECONDS)


def _run_in_background(runner: Runner, force: bool) -> None:
    try:
        runner(force)
    finally:
        _run_lock.release()


@router.post("/spider/run", response_model=RunStarted, status_code=status.HTTP_202_ACCEPTED)
def run_spider(request: Request, background: BackgroundTasks, force: bool = False) -> RunStarted:
    """Start one spider run now. ``force`` ignores each source's minimum interval (the
    per-host rate limit and robots.txt still apply). At most one run per minute."""
    limiter: RateLimiter = getattr(request.app.state, "trading_run_limiter", _manual_limiter)
    if not _run_lock.acquire(blocking=False):
        raise HTTPException(status.HTTP_409_CONFLICT, "a spider run is already in progress")
    if not limiter.allow("manual"):
        _run_lock.release()
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "manual runs are rate limited",
            headers={"Retry-After": str(limiter.retry_after("manual"))},
        )
    runner: Runner = request.app.state.trading_runner
    background.add_task(_run_in_background, runner, force)
    return RunStarted(started=True, force=force)
