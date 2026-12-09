"""Text and time helpers: HTML stripping, normalization, dedupe keys, UTC/ET conversion.

Everything that goes in here is untrusted third-party text. The helpers only ever turn it into
shorter plain text; nothing is interpreted.
"""

import hashlib
import html
import re
from datetime import UTC, date, datetime, time, timedelta
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")

_SKIP_TAGS = {"script", "style", "noscript", "template"}
_BLOCK_TAGS = {"p", "br", "div", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6"}
_SPACES = re.compile(r"\s+")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
# Query parameters that only track the reader and never change the story.
_TRACKING = re.compile(r"^(utm_.*|mod|cmpid|ref|src|source|__source|feedtype|siteid|yptr|fbclid)$")


class _Stripper(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _SKIP_TAGS:
            self._skip += 1
        elif tag in _BLOCK_TAGS:
            self.parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIP_TAGS and self._skip:
            self._skip -= 1
        elif tag in _BLOCK_TAGS:
            self.parts.append(" ")

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self.parts.append(data)


def plain_text(value: str | None, limit: int) -> str:
    """HTML (or plain text) to one line of plain text, at most ``limit`` characters."""
    if not value:
        return ""
    stripper = _Stripper()
    stripper.feed(value)
    stripper.close()
    text = html.unescape("".join(stripper.parts))  # double-escaped feeds
    text = _SPACES.sub(" ", _CONTROL.sub("", text)).strip()
    if len(text) > limit:
        text = text[: limit - 1].rstrip() + "…"
    return text


def normalize_title(title: str) -> str:
    """Lower case, letters and digits only: 'Fed Holds Rates!' == 'fed holds rates'."""
    return " ".join(re.findall(r"[a-z0-9]+", title.lower()))


def canonical_url(url: str) -> str:
    """Drop scheme, ``www.``, fragment, trailing slash and tracking parameters."""
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return url.strip().lower()
    host = (parts.hostname or "").lower().removeprefix("www.")
    query = urlencode(
        sorted((k, v) for k, v in parse_qsl(parts.query) if not _TRACKING.match(k.lower()))
    )
    path = parts.path.rstrip("/") or "/"
    return urlunsplit(("", host, path, query, "")).lstrip("/")


def sha(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def dedupe_keys(title: str, url: str) -> tuple[str, str, str]:
    """``(dedupe_hash, title_key, url_key)`` for a story."""
    title_n, url_n = normalize_title(title), canonical_url(url)
    return sha(title_n + "\n" + url_n), sha(title_n), sha(url_n)


# ------------------------------------------------------------------------------------- time


def to_utc_naive(value: datetime) -> datetime:
    """Aware datetime -> naive UTC. A naive input is taken to be UTC already."""
    if value.tzinfo is None:
        return value
    return value.astimezone(UTC).replace(tzinfo=None)


def et_to_utc(day: date, at: time) -> datetime:
    """A wall-clock time in New York on ``day`` -> naive UTC (handles EST/EDT)."""
    return to_utc_naive(datetime.combine(day, at, tzinfo=ET))


def utc_to_et(value: datetime) -> datetime:
    """Naive UTC -> aware New York time."""
    return value.replace(tzinfo=UTC).astimezone(ET)


def et_day_bounds(day: date) -> tuple[datetime, datetime]:
    """Start and end (exclusive) of a New York calendar day, as naive UTC."""
    return et_to_utc(day, time(0)), et_to_utc(day + timedelta(days=1), time(0))


def parse_feed_date(value: str | None) -> datetime | None:
    """RFC 822 (RSS), ISO 8601 (Atom) or 'YYYY-MM-DD HH:MM:SS' (taken as UTC) -> naive UTC."""
    if not value:
        return None
    value = value.strip()
    try:
        return to_utc_naive(parsedate_to_datetime(value))
    except (TypeError, ValueError, IndexError):
        pass
    try:
        return to_utc_naive(datetime.fromisoformat(value.replace("Z", "+00:00")))
    except ValueError:
        return None


def parse_12h(value: str) -> time | None:
    """'01:00 PM' / '1:00 PM' / '11:30 AM' -> time."""
    m = re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*([AaPp])\.?\s*[Mm]\.?\s*", value or "")
    if not m:
        return None
    hour, minute = int(m.group(1)) % 12, int(m.group(2))
    if m.group(3).lower() == "p":
        hour += 12
    return time(hour, minute) if minute < 60 else None
