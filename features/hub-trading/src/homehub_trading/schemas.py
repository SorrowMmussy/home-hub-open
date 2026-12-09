"""API response models. Text fields carry untrusted third-party text (see models.py)."""

from datetime import datetime

from pydantic import BaseModel


class NewsOut(BaseModel):
    id: int
    title: str
    summary: str
    url: str
    source: str
    sources: list[str]
    published_at: datetime  # UTC
    category: str
    tags: list[str]
    tickers: list[str]
    importance: str


class EventOut(BaseModel):
    id: int
    name: str
    country: str
    category: str
    scheduled_at: datetime  # UTC
    scheduled_at_et: datetime  # the same moment in New York time
    importance: str
    previous: str | None
    forecast: str | None
    actual: str | None
    source: str
    sources: list[str]
    url: str


class SourceOut(BaseModel):
    name: str
    kind: str
    enabled: bool
    min_interval_seconds: int
    last_started_at: datetime | None
    last_finished_at: datetime | None
    ok: bool | None
    items_new: int | None
    items_updated: int | None
    error: str | None
    last_ok_at: datetime | None


class RunStarted(BaseModel):
    started: bool
    force: bool


class CrawlEventOut(BaseModel):
    """One crawl step. ``reason`` may quote third-party text (error messages)."""

    id: int
    run_id: str
    ts: datetime  # UTC
    kind: str  # run-start, source-start, request, source-end, run-end
    source: str
    host: str | None
    path: str | None  # never a query string
    status: int | None
    outcome: str | None
    reason: str | None
    items_new: int
    items_updated: int
    items_seen: int
    duration_ms: int | None


class CrawlRunOut(BaseModel):
    run_id: str
    started_at: datetime  # UTC
    finished_at: datetime | None
    running: bool
    force: bool
    sources: list[str]  # planned, in run order
    events: list[CrawlEventOut]


class CrawlLiveOut(BaseModel):
    run_id: str | None  # the newest run
    running: bool
    last_event_id: int
    events: list[CrawlEventOut]


class SweepSourceOut(BaseModel):
    """One source's most recent real fetch (anything but "skipped, not due yet")."""

    source: str
    run_id: str
    fetched_at: datetime  # UTC, when that fetch ended
    outcome: str  # ok, not-modified, failed, skipped (robots.txt, missing key)
    reason: str | None
    items_new: int
    items_updated: int
    items_seen: int
    last_ok_at: datetime | None  # the newest fetch that read content
    last_ok_items: int | None  # items seen in it
    events: list[CrawlEventOut]  # source-start, requests, source-end


class CrawlSweepOut(BaseModel):
    sources: list[SweepSourceOut]  # oldest fetch first
