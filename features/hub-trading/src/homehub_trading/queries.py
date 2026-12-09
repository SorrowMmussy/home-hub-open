"""Read helpers for a future strategy. Pure functions over a DB session; no network.

All datetimes going in may be aware or naive UTC; all coming out are naive UTC (convert with
:func:`homehub_trading.text.utc_to_et`). "Day" always means a New York (ET) calendar day.
"""

from collections.abc import Iterable, Sequence
from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from homehub_trading.models import HIGH, LOW, CalendarEvent, NewsItem
from homehub_trading.text import et_day_bounds, to_utc_naive


def events_between(
    db: Session, start: datetime, end: datetime, min_importance: int = LOW
) -> Sequence[CalendarEvent]:
    """Events with ``start <= scheduled_at < end``, earliest first."""
    return db.scalars(
        select(CalendarEvent)
        .where(
            CalendarEvent.scheduled_at >= to_utc_naive(start),
            CalendarEvent.scheduled_at < to_utc_naive(end),
            CalendarEvent.importance >= min_importance,
        )
        .order_by(CalendarEvent.scheduled_at, CalendarEvent.id)
    ).all()


def high_impact_events(db: Session, day: date) -> Sequence[CalendarEvent]:
    """High-importance events on the New York calendar day ``day``."""
    start, end = et_day_bounds(day)
    return events_between(db, start, end, HIGH)


def is_high_impact_day(db: Session, day: date) -> bool:
    """True when at least one high-importance event is scheduled on ``day`` (ET)."""
    return bool(high_impact_events(db, day))


def next_high_impact_event(db: Session, now: datetime) -> CalendarEvent | None:
    """The first high-importance event at or after ``now``."""
    return db.scalar(
        select(CalendarEvent)
        .where(CalendarEvent.scheduled_at >= to_utc_naive(now), CalendarEvent.importance >= HIGH)
        .order_by(CalendarEvent.scheduled_at, CalendarEvent.id)
        .limit(1)
    )


def news_since(
    db: Session,
    ts: datetime,
    categories: Iterable[str] | None = None,
    min_importance: int = LOW,
    limit: int = 500,
) -> Sequence[NewsItem]:
    """News published at or after ``ts``, newest first."""
    q = select(NewsItem).where(
        NewsItem.published_at >= to_utc_naive(ts), NewsItem.importance >= min_importance
    )
    cats = list(categories or [])
    if cats:
        q = q.where(NewsItem.category.in_(cats))
    return db.scalars(
        q.order_by(NewsItem.published_at.desc(), NewsItem.id.desc()).limit(limit)
    ).all()
