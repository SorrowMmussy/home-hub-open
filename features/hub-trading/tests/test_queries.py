"""Query helpers for the future strategy (ET days, DST, importance and category filters)."""

from datetime import UTC, date, datetime, timedelta

from sqlalchemy.orm import Session

from homehub_trading import queries
from homehub_trading.models import HIGH, LOW, MEDIUM, CalendarEvent, NewsItem
from homehub_trading.text import ET, dedupe_keys, et_to_utc


def event(db: Session, name: str, at: datetime, importance: int) -> None:
    db.add(
        CalendarEvent(
            source="t",
            external_id=name + at.isoformat(),
            name=name,
            category="macro",
            scheduled_at=at,
            importance=importance,
            url="",
        )
    )
    db.commit()


def item(db: Session, title: str, at: datetime, category: str, importance: int) -> None:
    h, t, u = dedupe_keys(title, f"https://x.example/{title}")
    db.add(
        NewsItem(
            source="t",
            sources=["t"],
            external_id=title,
            url=f"https://x.example/{title}",
            title=title,
            summary="",
            published_at=at,
            fetched_at=at,
            category=category,
            tags=[],
            tickers=[],
            importance=importance,
            dedupe_hash=h,
            title_key=t,
            url_key=u,
        )
    )
    db.commit()


def test_high_impact_day_uses_the_new_york_day(session: Session) -> None:
    # 8:30 pm ET on Mar 10 is 00:30 UTC on Mar 11: it belongs to Mar 10 in New York.
    late = et_to_utc(date(2026, 3, 10), datetime.min.time().replace(hour=20, minute=30))
    assert late == datetime(2026, 3, 11, 0, 30)
    event(session, "Late high event", late, HIGH)
    event(session, "CPI", datetime(2026, 3, 11, 12, 30), HIGH)  # 8:30 EDT
    event(session, "Minor", datetime(2026, 3, 12, 14, 0), LOW)
    assert [e.name for e in queries.high_impact_events(session, date(2026, 3, 10))] == [
        "Late high event"
    ]
    assert [e.name for e in queries.high_impact_events(session, date(2026, 3, 11))] == ["CPI"]
    assert queries.is_high_impact_day(session, date(2026, 3, 11))
    assert not queries.is_high_impact_day(session, date(2026, 3, 12))  # only a LOW event


def test_next_high_impact_event(session: Session) -> None:
    event(session, "Past", datetime(2026, 3, 1, 13, 30), HIGH)
    event(session, "Medium", datetime(2026, 3, 5, 13, 30), MEDIUM)
    event(session, "FOMC", datetime(2026, 3, 18, 18, 0), HIGH)
    event(session, "Later", datetime(2026, 4, 1, 12, 30), HIGH)
    found = queries.next_high_impact_event(session, datetime(2026, 3, 2))
    assert found is not None and found.name == "FOMC"
    aware = datetime(2026, 3, 18, 14, 0, tzinfo=ET)  # 2 pm ET, aware
    found = queries.next_high_impact_event(session, aware)
    assert found is not None and found.name == "FOMC"
    assert queries.next_high_impact_event(session, datetime(2026, 5, 1)) is None


def test_news_since_filters(session: Session) -> None:
    t0 = datetime(2026, 3, 18, 18, 0)
    item(session, "old", t0 - timedelta(hours=2), "fed", HIGH)
    item(session, "fed-high", t0 + timedelta(minutes=5), "fed", HIGH)
    item(session, "macro-medium", t0 + timedelta(minutes=10), "macro", MEDIUM)
    item(session, "general-low", t0 + timedelta(minutes=20), "general", LOW)
    since = queries.news_since(session, t0)
    assert [n.title for n in since] == ["general-low", "macro-medium", "fed-high"]
    assert [n.title for n in queries.news_since(session, t0, min_importance=MEDIUM)] == [
        "macro-medium",
        "fed-high",
    ]
    assert [n.title for n in queries.news_since(session, t0, categories=["fed"])] == ["fed-high"]
    aware = t0.replace(tzinfo=UTC) - timedelta(hours=3)
    assert len(queries.news_since(session, aware, limit=2)) == 2
