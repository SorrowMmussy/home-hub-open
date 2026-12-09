"""The ``Source`` protocol every adapter implements, and the drafts they return.

An adapter only fetches and parses. It returns plain drafts; the store cleans, tags, dedupes and
saves them. Adapters never touch the database and never raise for "nothing new".
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Literal, Protocol

from homehub_trading.http import PoliteClient

Kind = Literal["news", "calendar"]

NEWS_INTERVAL = timedelta(minutes=5)
CALENDAR_INTERVAL = timedelta(hours=6)


@dataclass(frozen=True)
class NewsDraft:
    external_id: str
    url: str
    title: str
    summary: str
    published_at: datetime | None  # naive UTC; None -> fetched_at
    default_category: str = "general"
    tags: Sequence[str] = ()
    tickers: Sequence[str] = ()


@dataclass(frozen=True)
class EventDraft:
    external_id: str
    name: str
    scheduled_at: datetime  # naive UTC
    url: str = ""
    country: str = "US"
    importance: int | None = None  # None -> rules.event_importance(name)
    category: str | None = None
    previous: str | None = None
    forecast: str | None = None
    actual: str | None = None


@dataclass
class Batch:
    news: list[NewsDraft] = field(default_factory=list)
    events: list[EventDraft] = field(default_factory=list)
    not_modified: bool = False  # every URL answered 304


class SourceSkipped(Exception):
    """Raised by ``fetch`` before any request when the source cannot run (e.g. no API key).

    The spider reports the source as ``skipped`` with this message; it is not a failure and no
    fetch run is recorded. The message must not contain secrets.
    """


class Source(Protocol):
    """A small adapter for one site/API."""

    name: str  # unique, lower case; used in config, CLI and fetch runs
    kind: Kind
    min_interval: timedelta  # never fetched more often than this

    def fetch(self, client: PoliteClient, now: datetime) -> Batch:
        """Fetch and parse. ``now`` is naive UTC. Raise on failure; the spider records it."""
        ...
