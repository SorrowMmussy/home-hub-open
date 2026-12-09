"""The three company sources of sleeve D: what is new about the tracked companies.

They implement the spider's own :class:`~homehub_trading.sources.base.Source` protocol and use
the same polite client (robots.txt, host intervals, conditional requests, redaction), but they
are NOT in ``all_sources()``: the contrarian events job runs them and keeps their stories in
its own table. The spider, its sources and its tables are not touched.

- :class:`CompanyFilings` (``company-filings``): each tracked company's ``submissions`` file at
  the SEC, turned into one story per filing that matters to a holder. Needs the SEC contact.
- :class:`CompanyGdelt` (``company-gdelt``): GDELT queries with company names in quotes, a few
  companies a run, rotating by the clock. Keeps out of the spider's way.
- :class:`CompanyNews` (``company-news``, optional, keyed): the price provider's news endpoint.

Every fetch answers a :class:`CompanyBatch`: a spider ``Batch`` (``news`` holds the drafts)
that also says which companies each story is for.

UNTRUSTED DATA: titles, summaries, names and links come from third parties. They are plain
text, only ever parsed as data; nothing here runs them or reads them as instructions. API keys
travel as secret query parameters only: never in a URL that is kept, an error or a story.
"""

import json
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any
from urllib.parse import urlencode

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from homehub_trading import crawl_log
from homehub_trading.contrarian.prices import US, canon_symbol, market_of
from homehub_trading.http import FetchError, PoliteClient, redact
from homehub_trading.models import CrawlEvent
from homehub_trading.parsers import ParseError
from homehub_trading.sources.base import Batch, Kind, NewsDraft, Source, SourceSkipped
from homehub_trading.sources.edgar import ARCHIVE, SUBMISSIONS, EdgarSource, MissingContact
from homehub_trading.sources.gdelt import API as GDELT_API
from homehub_trading.sources.gdelt import HOST_INTERVAL as GDELT_INTERVAL
from homehub_trading.sources.gdelt import parse_gdelt
from homehub_trading.text import parse_feed_date, to_utc_naive

GDELT_HOST = "api.gdeltproject.org"
# Seconds between two requests to a host, for the client the events job builds.
HOST_INTERVALS: dict[str, float] = {
    GDELT_HOST: GDELT_INTERVAL,
    "data.sec.gov": 1.0,
    "www.sec.gov": 1.0,
}
ERROR_MAX = 200  # characters of an error text kept per company


# ----------------------------------------------------------------------- shared types


@dataclass(frozen=True)
class Target:
    """A tracked company as a company source needs it."""

    id: int
    symbol: str
    name: str  # the name to quote in a news query (the core name, e.g. "Northwind Tools")
    cik: int | None = None
    exchange: str = ""


@dataclass(frozen=True)
class CompanyStory:
    """One story and the tracked companies it is for."""

    draft: NewsDraft  # url, title, summary, published_at as the spider's drafts
    origin: str  # "filing" | "gdelt" | "provider"
    company_ids: tuple[int, ...]  # filing: the filer; gdelt: the names asked; provider: the one
    accession: str = ""  # filings only
    form: str = ""  # filings only, e.g. "8-K", "10-Q", "NT 10-K", "SC 13D", "4"
    items: tuple[str, ...] = ()  # 8-K item numbers


@dataclass
class CompanyBatch(Batch):
    """A spider ``Batch`` (``news`` holds the same drafts) that also carries the stories."""

    stories: list[CompanyStory] = field(default_factory=list)
    requests: int = 0  # requests this fetch made, robots.txt and retries included
    note: str = ""  # e.g. "rate limited (429): company queries ended for this run"
    errors: dict[int, str] = field(default_factory=dict)  # company id -> short error text

    def add(self, story: CompanyStory) -> None:
        self.stories.append(story)
        self.news.append(story.draft)


@dataclass(frozen=True)
class SpiderState:
    """What ``company-gdelt`` needs to know about the spider, read from its run log."""

    running: bool
    last_gdelt_request: datetime | None  # naive UTC


def _short(error: Exception) -> str:
    """An error as a short, one-line text with any key hidden."""
    return redact(" ".join(str(error).split()))[:ERROR_MAX]


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _web_url(value: Any) -> str:
    """A link is kept only when it is a plain web address."""
    url = _text(value)
    return url if re.match(r"https?://[^\s/]+", url, re.IGNORECASE) else ""


# ---------------------------------------------------------------------------- filings

NO_CONTACT = "SEC contact not set: no filings (HUB_TRADING_SEC_CONTACT)"
LOOKBACK = timedelta(days=7)
FORM4_PAGE = "https://www.sec.gov/edgar/browse/?CIK={cik}&owner=only"
FILING_FOLDER = "https://www.sec.gov/Archives/edgar/data/{cik}/{accession}/"

# Every 8-K item, in plain words (the SEC's Form 8-K, sections 1 to 9).
ITEMS: dict[str, str] = {
    "1.01": "material agreement",
    "1.02": "material agreement ended",
    "1.03": "bankruptcy or receivership",
    "1.04": "mine safety notice",
    "1.05": "cybersecurity incident",
    "2.01": "acquisition or disposal completed",
    "2.02": "results of operations",
    "2.03": "new debt or obligation",
    "2.04": "debt repayment triggered early",
    "2.05": "restructuring costs",
    "2.06": "impairment",
    "3.01": "delisting or listing-rule notice",
    "3.02": "unregistered share sale",
    "3.03": "shareholder rights changed",
    "4.01": "auditor change",
    "4.02": "non-reliance on financials",
    "5.01": "change of control",
    "5.02": "officer or director change",
    "5.03": "bylaws or fiscal year change",
    "5.04": "employee plan trading blackout",
    "5.05": "code of ethics change or waiver",
    "5.06": "shell company status change",
    "5.07": "shareholder vote",
    "5.08": "shareholder director nominations",
    "6.01": "asset-backed securities: informational material",
    "6.02": "asset-backed securities: change of servicer or trustee",
    "6.03": "asset-backed securities: change in credit support",
    "6.04": "asset-backed securities: missed distribution",
    "6.05": "asset-backed securities: updated disclosure",
    "6.06": "asset-backed securities: static pool data",
    "7.01": "Regulation FD disclosure",
    "8.01": "other events",
    "9.01": "financial statements and exhibits",
}
EXHIBITS = "9.01"  # rides along with almost every 8-K: named only when it is the only item
PERIOD_FORMS = {
    "10-Q": "quarterly report",
    "10-K": "annual report",
    "20-F": "annual report of a foreign issuer",
    "40-F": "annual report of a Canadian issuer",
}
LATE_FORMS = ("NT 10-Q", "NT 10-K")
SHELF_FORMS = ("S-3", "S-3ASR", "S-3MEF")  # the offerings tags.FORM_RULES names
ACTIVIST_FORMS = ("SC 13D", "SC 13D/A")
INSIDER_FORMS = ("4", "4/A")
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_ACCESSION = re.compile(r"\d{10}-\d{2}-\d{6}")
_DOCUMENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._\-]*(/[A-Za-z0-9][A-Za-z0-9._\-]*)*")
_ITEM = re.compile(r"\d\.\d\d")
_SCHEDULE = re.compile(r"^SCHEDULE\s+", re.IGNORECASE)


def normal_form(raw: Any) -> str:
    """The SEC's form type, tidied: one space between words, ``SCHEDULE 13D`` (the newer
    spelling) as ``SC 13D``."""
    form = " ".join(str(raw or "").split()).upper()
    return _SCHEDULE.sub("SC ", form)


def form_kind(form: str) -> str | None:
    """Which kind of story a form is, or ``None`` for a form that is not news to a holder."""
    base = form.removesuffix("/A")
    if base == "8-K":
        return "current"
    if base in PERIOD_FORMS:
        return "period"
    if base == "6-K":
        return "foreign"
    if base in LATE_FORMS:
        return "late"
    if base in SHELF_FORMS:  # not S-3D, a dividend reinvestment plan
        return "shelf"
    if form.startswith("424B"):
        return "prospectus"
    if form in ACTIVIST_FORMS:
        return "activist"
    if form in INSIDER_FORMS:
        return "insider"
    return None


def _day(value: str) -> date | None:
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def _day_words(day: date) -> str:
    return f"{day.day} {_MONTHS[day.month - 1]} {day.year}"


def filing_title(label: str, form: str, kind: str, items: Sequence[str], report: str) -> str:
    """The headline of a filing, written by rule. ``label`` is "Name (SYMBOL)"."""
    if kind == "current":
        named = [ITEMS[x] for x in items if x in ITEMS and x != EXHIBITS]
        if not named and EXHIBITS in items:
            named = [ITEMS[EXHIBITS]]
        return f"{label} {form}: {', '.join(named) or 'filing'}"
    if kind == "period":
        period = _day(report)
        if period is not None:
            return f"{label} {form} for the period to {_day_words(period)}"
        return f"{label} {form}: {PERIOD_FORMS[form.removesuffix('/A')]}"
    what = {
        "foreign": "report of a foreign issuer",
        "late": "late filing notice",
        "shelf": "securities offering registered",
        "prospectus": "offering prospectus filed",
        "activist": "activist stake updated" if form.endswith("/A") else "activist stake reported",
    }[kind]
    return f"{label} {form}: {what}"


def parse_filings(body: bytes, target: Target, since: datetime) -> list[CompanyStory]:
    """A company's ``submissions`` JSON -> its stories of the filings accepted since ``since``
    (naive UTC), newest first, then one story per day of insider Form 4 filings."""
    cik = target.cik or 0
    try:
        data = json.loads(body)
        recent = data["filings"]["recent"]
        forms = recent["form"]
        if not isinstance(recent, dict) or not isinstance(forms, list):
            raise TypeError
    except (ValueError, KeyError, TypeError):
        raise ParseError(f"EDGAR answered unexpected JSON for {target.symbol}") from None

    def cell(column: str, i: int) -> str:
        values = recent.get(column)
        if not isinstance(values, list) or i >= len(values) or values[i] is None:
            return ""
        return str(values[i]).strip()

    name = " ".join(str(data.get("name") or "").split())[:200] or target.name or target.symbol
    label = f"{name} ({target.symbol})"
    out: list[CompanyStory] = []
    insider_days: dict[str, datetime] = {}  # filing day -> first acceptance time seen
    for i, raw in enumerate(forms):
        form = normal_form(raw)
        kind = form_kind(form)
        if kind is None:
            continue
        filed = _day(cell("filingDate", i))
        accepted = parse_feed_date(cell("acceptanceDateTime", i))
        if accepted is None and filed is not None:
            accepted = datetime(filed.year, filed.month, filed.day)
        if accepted is None or accepted < since:
            continue
        if kind == "insider":
            day = (filed or accepted.date()).isoformat()
            insider_days[day] = min(accepted, insider_days.get(day, accepted))
            continue
        accession = cell("accessionNumber", i)
        if not _ACCESSION.fullmatch(accession):
            continue
        folder = accession.replace("-", "")
        document = cell("primaryDocument", i)
        if _DOCUMENT.fullmatch(document):
            url = ARCHIVE.format(cik=cik, accession=folder, document=document)
        else:
            url = FILING_FOLDER.format(cik=cik, accession=folder)
        items: tuple[str, ...] = ()
        if kind == "current":
            items = tuple(x for x in (p.strip() for p in cell("items", i).split(",")) if x)
            items = tuple(x for x in items if _ITEM.fullmatch(x))
        tags: tuple[str, ...] = ("sec-filing",)
        if kind == "current":
            tags = ("sec-8k", "earnings") if "2.02" in items else ("sec-8k",)
        draft = NewsDraft(
            external_id=accession,
            url=url,
            title=filing_title(label, form, kind, items, cell("reportDate", i)),
            summary="Items " + ", ".join(items) if items else "",
            published_at=accepted,
            default_category="company",
            tags=tags,
            tickers=(target.symbol,),
        )
        out.append(CompanyStory(draft, "filing", (target.id,), accession, form, items))
    for day, accepted in sorted(insider_days.items(), reverse=True):
        draft = NewsDraft(
            external_id=f"form4-{cik}-{day}",
            url=FORM4_PAGE.format(cik=cik),
            title=f"{label}: insider Form 4 filings on {day}",
            summary="",
            published_at=accepted,
            default_category="insider",
            tags=("insider", "sec-form4"),
            tickers=(target.symbol,),
        )
        out.append(CompanyStory(draft, "filing", (target.id,), form="4"))
    return out


@dataclass
class CompanyFilings:
    """The tracked companies' own filings: one conditional request a company and run, so an
    unchanged file answers 304. Without the SEC contact no request is made."""

    targets: Sequence[Target]
    contact: str = field(default="", repr=False)
    name: str = "company-filings"
    kind: Kind = "news"
    min_interval: timedelta = field(default=timedelta(minutes=30))

    def fetch(self, client: PoliteClient, now: datetime) -> CompanyBatch:
        try:
            headers = {"User-Agent": EdgarSource(contact=self.contact).user_agent()}
        except MissingContact:
            raise SourceSkipped(NO_CONTACT) from None
        batch = CompanyBatch()
        began = client.requests
        asked = unchanged = 0
        last: Exception | None = None
        for target in sorted(self.targets, key=lambda t: t.id):
            if target.cik is None or target.cik <= 0:
                continue
            asked += 1
            try:
                r = client.get(SUBMISSIONS.format(cik=target.cik), headers=headers)
                if r.not_modified:
                    unchanged += 1
                    continue
                stories = parse_filings(r.body, target, now - LOOKBACK)
            except (FetchError, ParseError) as e:
                batch.errors[target.id] = _short(e)
                last = e
                continue
            for story in stories:
                batch.add(story)
        if last is not None and len(batch.errors) == asked:
            raise last  # nothing answered: the source failed, not one company
        batch.requests = client.requests - began
        batch.not_modified = asked > 0 and unchanged == asked
        return batch


# ------------------------------------------------------------------------------ gdelt

PER_QUERY = 4  # company names a query
QUERIES = 3  # queries a run
SLOT = timedelta(minutes=15)
TIMESPAN = "2h"
MAX_RECORDS = 75
SPIDER_GAP = timedelta(seconds=30)  # stay this far behind the spider's last GDELT request
MIN_NAME = 3  # GDELT refuses a quoted phrase that is too short
SPIDER_RUNNING = "the spider is running: company queries wait"
SPIDER_JUST_ASKED = "the spider asked GDELT less than 30 s ago: company queries wait"
RATE_LIMITED = "rate limited (429): company queries ended for this run"
_HTTP_429 = re.compile(r"^HTTP 429\b")
_EPOCH = datetime(1970, 1, 1)


def rotation(
    targets: Sequence[Target],
    now: datetime,
    per_query: int = PER_QUERY,
    queries: int = QUERIES,
    slot: timedelta = SLOT,
) -> list[list[Target]]:
    """Which companies this time slot asks about: a pure function of the clock and the list.

    The targets, sorted by id, are cut into groups of ``per_query``; slot ``k`` takes
    ``queries`` groups in a row starting at ``(k * queries) % groups``. So 60 companies (15
    groups) are all covered every 5 slots = 75 minutes. With no more groups than ``queries``
    each group is asked once a slot."""
    if per_query < 1 or queries < 1 or slot <= timedelta(0):
        raise ValueError("per_query, queries and slot must be positive")
    ordered = sorted(targets, key=lambda t: t.id)
    groups = [ordered[i : i + per_query] for i in range(0, len(ordered), per_query)]
    if len(groups) <= queries:
        return groups
    start = (slot_number(now, slot) * queries) % len(groups)
    return [groups[(start + j) % len(groups)] for j in range(queries)]


def slot_number(now: datetime, slot: timedelta = SLOT) -> int:
    """The number of the clock slot ``now`` is in (slots counted from 1970, UTC)."""
    return int((to_utc_naive(now) - _EPOCH) // slot)


def slot_start(number: int, slot: timedelta = SLOT) -> datetime:
    """When slot ``number`` begins (UTC, naive)."""
    return _EPOCH + number * slot


def query_names(group: Sequence[Target]) -> list[tuple[int, str]]:
    """The (company id, name) pairs a query can ask for: a name with a double quote in it or
    shorter than 3 characters is left out."""
    out: list[tuple[int, str]] = []
    for target in group:
        name = " ".join(target.name.split())
        if len(name) >= MIN_NAME and '"' not in name:
            out.append((target.id, name))
    return out


def gdelt_query(names: Sequence[str]) -> str:
    """``("A" OR "B") sourcelang:english``. One name goes without brackets: GDELT accepts
    brackets only around OR-ed terms."""
    quoted = [f'"{name}"' for name in names]
    asked = quoted[0] if len(quoted) == 1 else "(" + " OR ".join(quoted) + ")"
    return f"{asked} sourcelang:english"


def gdelt_url(query: str) -> str:
    params = {
        "query": query,
        "mode": "artlist",
        "format": "json",
        "maxrecords": str(MAX_RECORDS),
        "timespan": TIMESPAN,
        "sort": "datedesc",
    }
    return GDELT_API + "?" + urlencode(params)


def spider_state(db: Session, now: datetime) -> SpiderState:
    """Read the spider's run log (read-only): is a run in progress, and when did the spider
    last ask GDELT."""
    run_id = crawl_log.latest_run_id(db)
    running = run_id is not None and crawl_log.is_running(db, run_id, now)
    last = db.scalar(
        select(func.max(CrawlEvent.ts)).where(
            CrawlEvent.kind == "request", CrawlEvent.host == GDELT_HOST
        )
    )
    return SpiderState(running, last)


@dataclass
class CompanyGdelt:
    """News about the tracked companies from GDELT: a few quoted names a query, a few queries
    a run, rotating by the clock (:func:`rotation`), each looking back 2 hours.

    It never asks while the spider runs or within 30 s of the spider's last GDELT request, and
    a 429 ends the run's queries (the stories already fetched are kept).

    ``ask_slot``: the number of the slot whose groups to ask (:func:`slot_number`), set by the
    events job so that a late run still asks the groups of the slot it missed; ``None`` = the
    slot ``now`` is in."""

    targets: Sequence[Target]
    spider_state: Callable[[], SpiderState]
    name: str = "company-gdelt"
    kind: Kind = "news"
    min_interval: timedelta = field(default=timedelta(minutes=15))
    per_query: int = PER_QUERY
    queries: int = QUERIES
    slot: timedelta = SLOT
    ask_slot: int | None = None

    def _wait(self, now: datetime) -> str:
        """Why not to ask GDELT now ("" = go ahead)."""
        state = self.spider_state()
        if state.running:
            return SPIDER_RUNNING
        last = state.last_gdelt_request
        if last is not None and now - last < SPIDER_GAP:
            return SPIDER_JUST_ASKED
        return ""

    def fetch(self, client: PoliteClient, now: datetime) -> CompanyBatch:
        wait = self._wait(now)
        if wait:
            raise SourceSkipped(wait)
        batch = CompanyBatch()
        notes: list[str] = []
        began = client.requests
        retries, client.retries = client.retries, 0  # a 429 is an answer here, not retried
        try:
            at = now if self.ask_slot is None else slot_start(self.ask_slot, self.slot)
            groups = rotation(self.targets, at, self.per_query, self.queries, self.slot)
            for number, group in enumerate(groups, start=1):
                asked = query_names(group)
                if not asked:
                    continue
                if client.requests > began and (wait := self._wait(now)):
                    notes.append(wait)  # the spider started meanwhile: leave GDELT to it
                    break
                url = gdelt_url(gdelt_query([name for _, name in asked]))
                try:
                    drafts = parse_gdelt(client.get(url, conditional=False).body)
                except FetchError as e:
                    if _HTTP_429.match(str(e)):
                        notes.append(RATE_LIMITED)
                        break
                    notes.append(f"query {number}: {_short(e)}")
                    continue
                except ParseError as e:
                    notes.append(f"query {number}: {_short(e)}")
                    continue
                ids = tuple(company_id for company_id, _ in asked)
                for draft in drafts:
                    if _web_url(draft.url):
                        batch.add(CompanyStory(draft, "gdelt", ids))
        finally:
            client.retries = retries
        batch.requests = client.requests - began
        batch.note = "; ".join(notes)
        return batch


# --------------------------------------------------------------------------- provider

EODHD_NEWS = "https://eodhd.com/api/news"
FINNHUB_NEWS = "https://finnhub.io/api/v1/company-news"
EODHD_NEWS_COST = 5  # API calls EODHD charges for one news request with one ticker
NEWS_LOOKBACK = timedelta(days=2)
NEWS_CAP = 10  # stories a company and run
PROVIDERS = {"eodhd": ("EODHD", "api_token"), "finnhub": ("Finnhub", "token")}
# The key or its quota is refused: asking for the next company would only repeat it.
_ACCOUNT_ERROR = re.compile(r"^HTTP (401|402|403|429)\b")


def _provider_rows(body: bytes, provider: str) -> list[dict[str, Any]]:
    try:
        data = json.loads(body)
    except ValueError:
        raise ParseError(f"{provider}: the answer is not JSON") from None
    if not isinstance(data, list):
        raise ParseError(f"{provider}: unexpected answer")
    return [row for row in data if isinstance(row, dict)]


def _unix(value: Any) -> datetime | None:
    """Unix seconds -> naive UTC; anything else -> None."""
    if isinstance(value, bool) or not isinstance(value, int | float) or value <= 0:
        return None
    try:
        return datetime.fromtimestamp(value, UTC).replace(tzinfo=None)
    except (OverflowError, OSError, ValueError):
        return None


def parse_provider_news(body: bytes, provider: str) -> list[NewsDraft]:
    """The provider's news answer -> drafts (no tickers yet). EODHD: ``date`` (ISO 8601),
    ``title``, ``content``, ``link``. Finnhub: ``datetime`` (Unix seconds), ``headline``,
    ``summary``, ``url``. Rows without a web link or a title are left out."""
    out: list[NewsDraft] = []
    for row in _provider_rows(body, provider):
        if provider == "eodhd":
            url, title = _web_url(row.get("link")), _text(row.get("title"))
            summary, published = _text(row.get("content")), parse_feed_date(_text(row.get("date")))
        else:
            url, title = _web_url(row.get("url")), _text(row.get("headline"))
            summary, published = _text(row.get("summary")), _unix(row.get("datetime"))
        if url and title:
            out.append(NewsDraft(url, url, title, summary, published, default_category="company"))
    return out


@dataclass
class CompanyNews:
    """The price provider's news for each tracked company (``eodhd`` or ``finnhub``): one
    request a company, the last 2 days, at most 10 stories each. Off unless a provider and its
    key are set. Finnhub serves North American companies: other listings are not asked."""

    targets: Sequence[Target]
    provider: str = ""
    key: str = field(default="", repr=False)
    name: str = "company-news"
    kind: Kind = "news"
    min_interval: timedelta = field(default=timedelta(minutes=60))

    def url(self, target: Target, now: datetime) -> str | None:
        """The request for one company (without the key), or ``None`` when the provider does
        not cover the listing."""
        symbol = canon_symbol(target.symbol)
        market = market_of(target.exchange)
        since, until = (now - NEWS_LOOKBACK).date().isoformat(), now.date().isoformat()
        if not symbol:
            return None
        if self.provider == "finnhub":
            if market != US:
                return None
            # Finnhub writes a share class with a dot (BRK.B), the SEC with a dash.
            params = {"symbol": symbol.replace("-", "."), "from": since, "to": until}
            return FINNHUB_NEWS + "?" + urlencode(params)
        params = {
            "s": f"{symbol}.{market}",
            "offset": "0",
            "limit": str(NEWS_CAP),
            "from": since,
            "to": until,
            "fmt": "json",
        }
        return EODHD_NEWS + "?" + urlencode(params)

    def _clean(self, draft: NewsDraft, target: Target) -> NewsDraft:
        """The draft with the company's ticker, and with the key cut out should a provider
        ever echo it."""
        key = self.key.strip()

        def safe(text: str) -> str:
            return text.replace(key, "REDACTED")

        return NewsDraft(
            external_id=safe(draft.external_id),
            url=safe(draft.url),
            title=safe(draft.title),
            summary=safe(draft.summary),
            published_at=draft.published_at,
            default_category=draft.default_category,
            tickers=(target.symbol,),
        )

    def fetch(self, client: PoliteClient, now: datetime) -> CompanyBatch:
        if self.provider not in PROVIDERS:
            raise SourceSkipped("company news: provider not known (eodhd or finnhub)")
        label, param = PROVIDERS[self.provider]
        if not self.key.strip():
            raise SourceSkipped(f"company news: {label} key not set")
        secret = {param: self.key.strip()}
        oldest = now - NEWS_LOOKBACK
        batch = CompanyBatch()
        began = client.requests
        asked = 0
        last: Exception | None = None
        for target in sorted(self.targets, key=lambda t: t.id):
            url = self.url(target, now)
            if url is None:
                continue
            asked += 1
            try:
                body = client.get(url, conditional=False, secret_params=secret).body
                drafts = parse_provider_news(body, self.provider)
            except (FetchError, ParseError) as e:
                batch.errors[target.id] = _short(e)
                last = e
                if _ACCOUNT_ERROR.match(str(e)):
                    batch.note = f"{_short(e)}: company news ended for this run"
                    break
                continue
            fresh = [d for d in drafts if d.published_at is None or d.published_at >= oldest]
            fresh.sort(key=lambda d: d.published_at or _EPOCH, reverse=True)
            for draft in fresh[:NEWS_CAP]:
                batch.add(CompanyStory(self._clean(draft, target), "provider", (target.id,)))
        if last is not None and len(batch.errors) == asked:
            raise last  # nothing answered: the source failed, not one company
        batch.requests = client.requests - began
        return batch


# --------------------------------------------------------------------------- registry


def company_sources(
    targets: Sequence[Target],
    *,
    sec_contact: str,
    spider_state: Callable[[], SpiderState],
    news_provider: str = "",
    news_key: str = "",
) -> list[Source]:
    """The company sources in the order the events job runs them: filings, GDELT, and the
    provider's news only when a provider is named."""
    sources: list[Source] = [
        CompanyFilings(targets, contact=sec_contact),
        CompanyGdelt(targets, spider_state),
    ]
    provider = news_provider.strip().lower()
    if provider:
        sources.append(CompanyNews(targets, provider=provider, key=news_key))
    return sources
