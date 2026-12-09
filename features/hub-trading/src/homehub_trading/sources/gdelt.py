"""GDELT DOC 2.0 API: recent English-language articles on market-moving topics.

GDELT asks for at most one request every 5 seconds (we use 6 s for its host) and answers
errors as plain text, sometimes with HTTP 200.
"""

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from urllib.parse import urlencode

from homehub_trading.http import PoliteClient
from homehub_trading.parsers import ParseError
from homehub_trading.sources.base import Batch, Kind, NewsDraft

API = "https://api.gdeltproject.org/api/v2/doc/doc"
HOST_INTERVAL = 6.0
DEFAULT_QUERY = (
    '("S&P 500" OR "stock market" OR "Federal Reserve" OR tariffs OR recession OR inflation) '
    "sourcelang:english"
)


def clean_title(title: str) -> str:
    """GDELT titles come tokenized ("U . S . 4 - year plan | Site Name"); tidy them up and drop
    a trailing " | Site Name" so syndicated copies of one story merge on the headline."""
    t = re.sub(r"\s+([,.:;!?%\u2019'])", r"\1", title.strip())
    t = re.sub(r"(\w) - (\w)", r"\1-\2", t)
    head, sep, _tail = t.rpartition(" | ")
    return head.strip() if sep and len(head) >= 20 else t


def parse_gdelt(body: bytes) -> list[NewsDraft]:
    text = body.decode("utf-8-sig", errors="replace").strip()
    if not text:
        return []
    try:
        data = json.loads(text)
    except ValueError:
        raise ParseError("GDELT did not answer JSON: " + text[:120]) from None
    if not isinstance(data, dict):
        raise ParseError("GDELT answered unexpected JSON")
    out: list[NewsDraft] = []
    for a in data.get("articles") or []:
        if not isinstance(a, dict) or not a.get("url") or not a.get("title"):
            continue
        seen = str(a.get("seendate") or "")
        try:
            published: datetime | None = datetime.strptime(seen, "%Y%m%dT%H%M%SZ")
        except ValueError:
            published = None
        domain = str(a.get("domain") or "")
        out.append(
            NewsDraft(
                external_id=str(a["url"]),
                url=str(a["url"]),
                title=clean_title(str(a["title"])),
                summary=f"via {domain}" if domain else "",
                published_at=published,
            )
        )
    return out


@dataclass
class GdeltSource:
    name: str = "gdelt"
    query: str = DEFAULT_QUERY
    timespan: str = "1h"
    max_records: int = 75
    kind: Kind = "news"
    min_interval: timedelta = field(default=timedelta(minutes=15))

    def url(self) -> str:
        params = {
            "query": self.query,
            "mode": "artlist",
            "format": "json",
            "maxrecords": str(self.max_records),
            "timespan": self.timespan,
            "sort": "datedesc",
        }
        return API + "?" + urlencode(params)

    def fetch(self, client: PoliteClient, now: datetime) -> Batch:
        r = client.get(self.url(), conditional=False)
        return Batch(news=parse_gdelt(r.body))
