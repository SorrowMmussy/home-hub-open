"""Save drafts: clean the untrusted text, tag it, merge duplicates, upsert events.

Dedupe: a story is the same story when it has the same canonical URL (tracking parameters,
scheme and ``www.`` ignored) or the same normalized headline within ``TITLE_WINDOW``. Then the
existing row gains the new source instead of a new row being created.

Calendar events are upserted by ``(source, external_id)``. A new event that has the same
release family (:func:`rules.event_family`) and the same time as an event from another source
is that event: the existing row gains the source in ``sources`` and keeps its fields.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from homehub_trading import rules
from homehub_trading.dbwrite import SessionCache
from homehub_trading.models import (
    SUMMARY_MAX,
    TITLE_MAX,
    URL_MAX,
    CalendarEvent,
    HttpCache,
    NewsItem,
)
from homehub_trading.sources.base import EventDraft, NewsDraft
from homehub_trading.text import dedupe_keys, normalize_title, plain_text

TITLE_WINDOW = timedelta(hours=72)
MIN_TITLE_FOR_MATCH = 25  # short generic headlines ("Markets wrap") never merge on title alone
FUTURE_SLACK = timedelta(hours=1)  # a feed date far in the future is clamped to fetched_at


@dataclass
class Counts:
    new: int = 0
    updated: int = 0


def _merge(values: list[str], extra: Iterable[str]) -> list[str]:
    out = list(values)
    for v in extra:
        if v not in out:
            out.append(v)
    return out


def _find_duplicate(
    db: Session, dedupe_hash: str, url_key: str, title_key: str, title: str, at: datetime
) -> NewsItem | None:
    found = db.scalar(select(NewsItem).where(NewsItem.dedupe_hash == dedupe_hash))
    if found is None:
        found = db.scalar(select(NewsItem).where(NewsItem.url_key == url_key).limit(1))
    if found is None and len(normalize_title(title)) >= MIN_TITLE_FOR_MATCH:
        found = db.scalar(
            select(NewsItem)
            .where(
                NewsItem.title_key == title_key,
                NewsItem.published_at >= at - TITLE_WINDOW,
                NewsItem.published_at <= at + TITLE_WINDOW,
            )
            .limit(1)
        )
    return found


def save_news(db: Session, source: str, drafts: Iterable[NewsDraft], now: datetime) -> Counts:
    counts = Counts()
    for d in drafts:
        title = plain_text(d.title, TITLE_MAX)
        url = d.url.strip()
        if not title or not url.startswith(("https://", "http://")) or len(url) > URL_MAX:
            continue
        summary = plain_text(d.summary, SUMMARY_MAX)
        if summary == title:
            summary = ""
        published = d.published_at or now
        if published > now + FUTURE_SLACK:
            published = now
        c = rules.classify(f"{title}. {summary}", d.default_category, d.tags)
        tags = c.tags
        tickers = _merge(c.tickers, d.tickers)
        dedupe_hash, title_key, url_key = dedupe_keys(title, url)
        item = _find_duplicate(db, dedupe_hash, url_key, title_key, title, published)
        if item is None:
            db.add(
                NewsItem(
                    source=source,
                    sources=[source],
                    external_id=d.external_id[:300] or url[:300],
                    url=url,
                    title=title,
                    summary=summary,
                    published_at=published,
                    fetched_at=now,
                    category=c.category,
                    tags=tags,
                    tickers=tickers,
                    importance=c.importance,
                    dedupe_hash=dedupe_hash,
                    title_key=title_key,
                    url_key=url_key,
                )
            )
            db.flush()
            counts.new += 1
            continue
        changed = False
        if source not in item.sources:
            item.sources = [*item.sources, source]
            changed = True
        if not item.summary and summary:
            item.summary = summary
            changed = True
        for attr, extra in (("tags", tags), ("tickers", tickers)):
            merged = _merge(getattr(item, attr), extra)
            if merged != getattr(item, attr):
                setattr(item, attr, merged)
                changed = True
        if c.importance > item.importance:
            item.importance = c.importance
            changed = True
        if changed:
            counts.updated += 1
    return counts


def _same_release(db: Session, source: str, name: str, at: datetime) -> CalendarEvent | None:
    """An event of another source for the same release (same family, same moment)."""
    family = rules.event_family(name)
    if not family:
        return None
    candidates = db.scalars(
        select(CalendarEvent)
        .where(CalendarEvent.scheduled_at == at, CalendarEvent.source != source)
        .order_by(CalendarEvent.id)
    )
    return next((e for e in candidates if rules.event_family(e.name) == family), None)


def save_events(db: Session, source: str, drafts: Iterable[EventDraft], now: datetime) -> Counts:
    counts = Counts()
    seen: set[str] = set()
    for d in drafts:
        if d.external_id in seen:
            continue
        seen.add(d.external_id)
        importance, category = rules.event_importance(d.name)
        values = {
            "name": plain_text(d.name, 300),
            "country": d.country[:2].upper(),
            "category": d.category or category,
            "scheduled_at": d.scheduled_at,
            "importance": d.importance or importance,
            "url": d.url[:URL_MAX],
        }
        # Numbers are only overwritten when the source knows them.
        for key in ("previous", "forecast", "actual"):
            value = getattr(d, key)
            if value is not None:
                values[key] = plain_text(value, 40)
        event = db.scalar(
            select(CalendarEvent).where(
                CalendarEvent.source == source, CalendarEvent.external_id == d.external_id
            )
        )
        if event is None:
            same = _same_release(db, source, d.name, d.scheduled_at)
            if same is not None:
                if source not in same.sources:
                    same.sources = [*same.sources, source]
                    same.updated_at = now
                    counts.updated += 1
                continue
            db.add(
                CalendarEvent(
                    source=source,
                    sources=[source],
                    external_id=d.external_id,
                    updated_at=now,
                    **values,
                )
            )
            db.flush()
            counts.new += 1
            continue
        changed = {k: v for k, v in values.items() if getattr(event, k) != v}
        if changed:
            for k, v in changed.items():
                setattr(event, k, v)
            event.updated_at = now
            counts.updated += 1
    return counts


class DbCache(SessionCache):
    """The HTTP cache (ETags, robots.txt) in ``trading_http_cache``, inside a session.

    Entries stay in memory until the spider commits the source's data, so no request runs
    inside a write transaction the cache opened; when a source fails, its new ETag is dropped
    with its data and the next run fetches the full document again.
    """

    def __init__(self, db: Session) -> None:
        super().__init__(db, HttpCache)
