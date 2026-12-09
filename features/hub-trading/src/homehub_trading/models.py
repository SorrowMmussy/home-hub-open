"""Trading tables. All of them use the ``trading_`` prefix.

SECURITY: every text column filled by the spider (titles, summaries, URLs, event names, error
texts) comes from the internet and is UNTRUSTED DATA. It is stored as plain text, never
executed, never rendered as HTML and never followed as an instruction. Any future LLM step
(summaries, "explain this headline", ...) must pass it to the model clearly marked as data
to be analysed, never as part of the prompt's instructions.
"""

from datetime import UTC, datetime
from typing import Any, ClassVar

from sqlalchemy import JSON, Boolean, DateTime, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# Importance is stored as a small integer so it can be compared in SQL.
LOW, MEDIUM, HIGH = 1, 2, 3
IMPORTANCE_NAMES = {LOW: "low", MEDIUM: "medium", HIGH: "high"}
IMPORTANCE_VALUES = {v: k for k, v in IMPORTANCE_NAMES.items()}

NEWS_CATEGORIES = ("macro", "fed", "earnings", "company", "geopolitics", "general")

TITLE_MAX = 500
SUMMARY_MAX = 2000
URL_MAX = 1000
ERROR_MAX = 1000


def utcnow() -> datetime:
    """Current UTC time as a naive datetime (SQLite does not keep time zones).

    Every datetime in these tables is naive UTC.
    """
    return datetime.now(UTC).replace(tzinfo=None)


class Base(DeclarativeBase):
    """The module's own declarative base, so its metadata never mixes with the core's."""

    type_annotation_map: ClassVar[dict[Any, Any]] = {dict[str, Any]: JSON, list[str]: JSON}


class NewsItem(Base):
    """One story. The same story seen in several feeds is one row with several ``sources``.

    UNTRUSTED DATA: ``title``, ``summary`` and ``url`` are third-party text (see module doc).
    """

    __tablename__ = "trading_news_items"
    __table_args__ = (Index("ix_trading_news_items_published_at", "published_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source: Mapped[str] = mapped_column(String(40))  # the source that saw it first
    sources: Mapped[list[str]] = mapped_column(default=lambda: [])  # every source that carried it
    external_id: Mapped[str] = mapped_column(String(300))
    url: Mapped[str] = mapped_column(String(URL_MAX))
    title: Mapped[str] = mapped_column(String(TITLE_MAX))
    summary: Mapped[str] = mapped_column(Text, default="")  # plain text, <= SUMMARY_MAX
    published_at: Mapped[datetime] = mapped_column(DateTime)
    fetched_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    category: Mapped[str] = mapped_column(String(20), index=True)
    tags: Mapped[list[str]] = mapped_column(default=lambda: [])
    tickers: Mapped[list[str]] = mapped_column(default=lambda: [])
    importance: Mapped[int] = mapped_column(Integer, default=LOW, index=True)
    # SHA-256 of the normalized title + canonical URL: the exact-duplicate key.
    dedupe_hash: Mapped[str] = mapped_column(String(64), unique=True)
    # SHA-256 of the normalized title / canonical URL alone: used to merge the same story
    # coming from different feeds (same link with other tracking, or same headline).
    title_key: Mapped[str] = mapped_column(String(64), index=True)
    url_key: Mapped[str] = mapped_column(String(64), index=True)


class CalendarEvent(Base):
    """A scheduled release or meeting. ``name`` and ``url`` are third-party text.

    The same release from two sources (GDP from BEA and FRED) is one row: ``source`` saw it
    first, ``sources`` lists every source that carries it.
    """

    __tablename__ = "trading_calendar_events"
    __table_args__ = (UniqueConstraint("source", "external_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source: Mapped[str] = mapped_column(String(40))
    sources: Mapped[list[str]] = mapped_column(default=lambda: [])
    external_id: Mapped[str] = mapped_column(String(200))
    name: Mapped[str] = mapped_column(String(300))
    country: Mapped[str] = mapped_column(String(2), default="US")
    category: Mapped[str] = mapped_column(String(20))
    scheduled_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    importance: Mapped[int] = mapped_column(Integer, default=LOW, index=True)
    previous: Mapped[str | None] = mapped_column(String(40), nullable=True)
    forecast: Mapped[str | None] = mapped_column(String(40), nullable=True)
    actual: Mapped[str | None] = mapped_column(String(40), nullable=True)
    url: Mapped[str] = mapped_column(String(URL_MAX), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class FetchRun(Base):
    """One attempt to fetch one source. Powers the source health table."""

    __tablename__ = "trading_fetch_runs"
    __table_args__ = (Index("ix_trading_fetch_runs_source_started", "source", "started_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source: Mapped[str] = mapped_column(String(40))
    started_at: Mapped[datetime] = mapped_column(DateTime)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    ok: Mapped[bool] = mapped_column(Boolean, default=False)
    items_new: Mapped[int] = mapped_column(Integer, default=0)
    items_updated: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(String(ERROR_MAX), nullable=True)


class HttpCache(Base):
    """Validators (ETag / Last-Modified) per URL, and cached robots.txt bodies."""

    __tablename__ = "trading_http_cache"

    url: Mapped[str] = mapped_column(String(URL_MAX), primary_key=True)
    etag: Mapped[str | None] = mapped_column(String(300), nullable=True)
    last_modified: Mapped[str | None] = mapped_column(String(100), nullable=True)
    body: Mapped[str | None] = mapped_column(Text, nullable=True)  # robots.txt only
    status: Mapped[int] = mapped_column(Integer, default=200)
    fetched_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


CRAWL_KINDS = ("run-start", "source-start", "request", "source-end", "run-end")
REASON_MAX = 300


class CrawlEvent(Base):
    """One step of a spider run, for the live crawl view (``/api/trading/crawl``).

    ``kind`` is one of :data:`CRAWL_KINDS`. ``request`` rows describe one HTTP attempt:
    ``host`` and ``path`` only, NEVER the query string or fragment (keys live there).
    ``source-end`` rows carry the source's outcome and item counts. The newest 50 runs are
    kept. UNTRUSTED DATA: ``reason`` may quote third-party text (error messages); it is plain
    text, never executed and never an instruction.
    """

    __tablename__ = "trading_crawl_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[str] = mapped_column(String(32), index=True)
    ts: Mapped[datetime] = mapped_column(DateTime)
    kind: Mapped[str] = mapped_column(String(16))
    source: Mapped[str] = mapped_column(String(40), default="")
    host: Mapped[str | None] = mapped_column(String(255), nullable=True)
    path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    outcome: Mapped[str | None] = mapped_column(String(20), nullable=True)
    reason: Mapped[str | None] = mapped_column(String(REASON_MAX), nullable=True)
    items_new: Mapped[int] = mapped_column(Integer, default=0)
    items_updated: Mapped[int] = mapped_column(Integer, default=0)
    items_seen: Mapped[int] = mapped_column(Integer, default=0)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    planned: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
