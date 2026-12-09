"""Run the sources: one at a time, each in its own transaction, failures isolated.

A source is skipped when it ran less than its ``min_interval`` ago (after a failure, at most
``FAILURE_RETRY`` ago), unless ``force`` is set. Every attempt is recorded in
``trading_fetch_runs``. No request runs inside a write transaction: the HTTP cache
writes when the source's data commits, and that short transaction takes the write lock up
front with retries (:mod:`homehub_trading.dbwrite`). One failing source never stops the
others. A source that raises
:class:`SourceSkipped` (missing key) is reported as skipped and records nothing.
"""

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from homehub_trading.dbwrite import retry_writes
from homehub_trading.http import MemoryCache, PoliteClient, redact
from homehub_trading.models import ERROR_MAX, FetchRun, utcnow
from homehub_trading.sources.base import Source, SourceSkipped
from homehub_trading.store import Counts, DbCache, save_events, save_news

log = logging.getLogger(__name__)
FAILURE_RETRY = timedelta(minutes=15)


@dataclass(frozen=True)
class SourceReport:
    source: str
    status: str  # "ok", "not-modified", "skipped", "failed"
    new: int = 0
    updated: int = 0
    fetched: int = 0  # drafts parsed (also filled in dry runs)
    error: str | None = None
    next_due: datetime | None = None


def last_run(db: Session, source: str) -> FetchRun | None:
    return db.scalar(
        select(FetchRun)
        .where(FetchRun.source == source)
        .order_by(FetchRun.started_at.desc(), FetchRun.id.desc())
        .limit(1)
    )


def next_due(db: Session, source: Source) -> datetime | None:
    """When ``source`` may run again (naive UTC), or None if it has never run."""
    run = last_run(db, source.name)
    if run is None:
        return None
    wait = source.min_interval if run.ok else min(source.min_interval, FAILURE_RETRY)
    return run.started_at + wait


def _error_text(exc: BaseException) -> str:
    text = str(exc).replace("\n", " ").strip() or type(exc).__name__
    return redact(text)[:ERROR_MAX]


def run_sources(
    session_factory: sessionmaker[Session],
    sources: Sequence[Source],
    client: PoliteClient,
    *,
    force: bool = False,
    dry_run: bool = False,
    now: Callable[[], datetime] = utcnow,
) -> list[SourceReport]:
    reports: list[SourceReport] = []
    for source in sources:
        with retry_writes(session_factory()) as db:
            due = next_due(db, source)
            started = now()
            if not force and due is not None and started < due:
                reports.append(SourceReport(source.name, "skipped", next_due=due))
                continue
            client.cache = MemoryCache() if dry_run else DbCache(db)
            try:
                batch = source.fetch(client, started)
                news = save_news(db, source.name, batch.news, started)
                events = save_events(db, source.name, batch.events, started)
                counts = Counts(news.new + events.new, news.updated + events.updated)
                status = "not-modified" if batch.not_modified else "ok"
                report = SourceReport(
                    source.name,
                    status,
                    counts.new,
                    counts.updated,
                    len(batch.news) + len(batch.events),
                )
            except SourceSkipped as exc:
                db.rollback()
                log.info("source %s skipped: %s", source.name, _error_text(exc))
                reports.append(SourceReport(source.name, "skipped", error=_error_text(exc)))
                continue
            except Exception as exc:  # one failing source never stops the others
                db.rollback()
                log.warning("source %s failed: %s", source.name, _error_text(exc))
                report = SourceReport(source.name, "failed", error=_error_text(exc))
            if dry_run:
                db.rollback()
                reports.append(report)
                continue
            db.add(
                FetchRun(
                    source=source.name,
                    started_at=started,
                    finished_at=now(),
                    ok=report.status != "failed",
                    items_new=report.new,
                    items_updated=report.updated,
                    error=report.error,
                )
            )
            db.commit()
            reports.append(report)
    return reports
