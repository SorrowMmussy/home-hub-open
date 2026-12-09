"""RSS / Atom headline feeds (the Fed's feeds and the public market-news list)."""

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from urllib.parse import urljoin

from homehub_trading.http import PoliteClient
from homehub_trading.parsers import parse_feed
from homehub_trading.sources.base import NEWS_INTERVAL, Batch, Kind, NewsDraft


@dataclass
class FeedSource:
    name: str
    url: str
    default_category: str = "general"
    tags: tuple[str, ...] = ()
    kind: Kind = "news"
    min_interval: timedelta = field(default=NEWS_INTERVAL)

    def fetch(self, client: PoliteClient, now: datetime) -> Batch:
        r = client.get(self.url)
        if r.not_modified:
            return Batch(not_modified=True)
        return Batch(
            news=[
                NewsDraft(
                    external_id=e.external_id,
                    url=urljoin(self.url, e.url.strip()),  # some feeds (EIA) use relative links
                    title=e.title,
                    summary=e.summary,
                    published_at=e.published_at,
                    default_category=self.default_category,
                    tags=self.tags,
                )
                for e in parse_feed(r.body)
                if e.title and e.url
            ]
        )
