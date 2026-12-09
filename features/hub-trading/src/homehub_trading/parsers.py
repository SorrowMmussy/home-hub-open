"""Parsers for the formats the sources speak: RSS 2.0, Atom 1.0 and iCalendar (ICS).

Input is untrusted. XML goes through ``defusedxml`` (no entity expansion, no external DTDs).
The parsers return raw strings; HTML stripping and length caps happen in the store.
"""

import re
from dataclasses import dataclass
from datetime import date, datetime, time
from xml.etree.ElementTree import Element
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from defusedxml import ElementTree

from homehub_trading.text import ET, parse_feed_date, to_utc_naive

ATOM = "{http://www.w3.org/2005/Atom}"
DC = "{http://purl.org/dc/elements/1.1/}"


class ParseError(ValueError):
    """The document is not in the expected format."""


@dataclass(frozen=True)
class FeedEntry:
    external_id: str
    url: str
    title: str
    summary: str
    published_at: datetime | None


def _text(el: Element | None) -> str:
    return "".join(el.itertext()).strip() if el is not None else ""


def parse_feed(body: bytes) -> list[FeedEntry]:
    """RSS 2.0 or Atom 1.0 bytes -> entries (in document order)."""
    try:
        root = ElementTree.fromstring(body)
    except ElementTree.ParseError as e:
        raise ParseError(f"not valid XML: {e}") from None
    except Exception as e:  # defusedxml raises its own errors for entities/DTDs
        raise ParseError(f"refused XML: {type(e).__name__}") from None
    if root.tag == f"{ATOM}feed":
        return [_atom_entry(e) for e in root.iter(f"{ATOM}entry")]
    if root.tag in ("rss", "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}RDF"):
        return [_rss_item(i) for i in root.iter() if i.tag.split("}")[-1] == "item"]
    raise ParseError(f"not RSS or Atom (root element {root.tag[:40]!r})")


def _rss_item(item: Element) -> FeedEntry:
    def child(name: str) -> str:
        for c in item:
            if c.tag.split("}")[-1] == name:
                return _text(c)
        return ""

    url = child("link")
    guid = child("guid")
    published = parse_feed_date(child("pubDate") or child("date"))
    return FeedEntry(
        external_id=guid or url,
        url=url or (guid if guid.startswith("http") else ""),
        title=child("title"),
        summary=child("description") or child("encoded"),
        published_at=published,
    )


def _atom_entry(entry: Element) -> FeedEntry:
    url = ""
    for link in entry.iter(f"{ATOM}link"):
        if link.get("rel", "alternate") == "alternate" and link.get("href"):
            url = link.get("href", "")
            break
    published = parse_feed_date(
        _text(entry.find(f"{ATOM}published")) or _text(entry.find(f"{ATOM}updated"))
    )
    return FeedEntry(
        external_id=_text(entry.find(f"{ATOM}id")) or url,
        url=url,
        title=_text(entry.find(f"{ATOM}title")),
        summary=_text(entry.find(f"{ATOM}summary")) or _text(entry.find(f"{ATOM}content")),
        published_at=published,
    )


# ------------------------------------------------------------------------------------ ICS


@dataclass(frozen=True)
class IcsEvent:
    uid: str
    summary: str
    start: datetime  # naive UTC
    all_day: bool
    url: str
    description: str


_TZ_ALIASES = {
    "us-eastern": "America/New_York",
    "eastern standard time": "America/New_York",
    "us/eastern": "America/New_York",
    "est5edt": "America/New_York",
}


def _unescape(value: str) -> str:
    return re.sub(r"\\([\;,nN])", lambda m: "\n" if m.group(1) in "nN" else m.group(1), value)


def _zone(name: str | None, default: ZoneInfo) -> ZoneInfo:
    if not name:
        return default
    key = _TZ_ALIASES.get(name.strip('"').lower(), name.strip('"'))
    try:
        return ZoneInfo(key)
    except (ZoneInfoNotFoundError, ValueError):
        return default


def _ics_datetime(
    value: str, params: dict[str, str], default_tz: ZoneInfo
) -> tuple[datetime, bool]:
    value = value.strip()
    if params.get("VALUE") == "DATE" or re.fullmatch(r"\d{8}", value):
        day = date(int(value[:4]), int(value[4:6]), int(value[6:8]))
        return datetime.combine(day, time(0)), True
    m = re.fullmatch(r"(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})?(Z?)", value)
    if not m:
        raise ParseError(f"bad ICS date {value[:30]!r}")
    y, mo, d, h, mi = (int(m.group(i)) for i in range(1, 6))
    s = int(m.group(6) or 0)
    if m.group(7) == "Z":
        return datetime(y, mo, d, h, mi, s), False
    tz = _zone(params.get("TZID"), default_tz)
    return to_utc_naive(datetime(y, mo, d, h, mi, s, tzinfo=tz)), False


def parse_ics(text: str, default_tz: ZoneInfo = ET) -> list[IcsEvent]:
    """iCalendar text -> VEVENTs. Floating times use X-WR-TIMEZONE, else ``default_tz``."""
    if "BEGIN:VCALENDAR" not in text[:2000]:
        raise ParseError("not an iCalendar file")
    lines: list[str] = []
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if raw[:1] in (" ", "\t") and lines:
            lines[-1] += raw[1:]  # unfold
        elif raw:
            lines.append(raw)
    tz = default_tz
    events: list[IcsEvent] = []
    current: dict[str, tuple[str, dict[str, str]]] | None = None
    depth = 0  # nested components inside a VEVENT (VALARM) are skipped
    for line in lines:
        head, _, value = line.partition(":")
        name, *raw_params = head.split(";")
        name = name.upper()
        params = {k.upper(): v for k, _, v in (p.partition("=") for p in raw_params) if k}
        if name == "X-WR-TIMEZONE" and current is None:
            tz = _zone(value, default_tz)
        elif name == "BEGIN" and value.upper() == "VEVENT":
            current, depth = {}, 0
        elif current is not None and name == "BEGIN":
            depth += 1
        elif current is not None and name == "END" and value.upper() != "VEVENT":
            depth = max(0, depth - 1)
        elif current is not None and name == "END":
            ev = _ics_event(current, tz)
            if ev is not None:
                events.append(ev)
            current = None
        elif current is not None and depth == 0:
            current.setdefault(name, (value, params))
    return events


def _ics_event(props: dict[str, tuple[str, dict[str, str]]], tz: ZoneInfo) -> IcsEvent | None:
    if "DTSTART" not in props or "SUMMARY" not in props:
        return None
    value, params = props["DTSTART"]
    start, all_day = _ics_datetime(value, params, tz)
    summary = _unescape(props["SUMMARY"][0]).strip()
    uid = props.get("UID", ("", {}))[0].strip() or f"{summary}@{start.isoformat()}"
    return IcsEvent(
        uid=uid,
        summary=summary,
        start=start,
        all_day=all_day,
        url=props.get("URL", ("", {}))[0].strip(),
        description=_unescape(props.get("DESCRIPTION", ("", {}))[0]).strip(),
    )
