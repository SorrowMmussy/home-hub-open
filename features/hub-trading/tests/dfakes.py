"""Fakes for the sleeve D job tests: a tiny SEC, a price provider and a clock. All synthetic."""

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

import httpx

from homehub_trading.data.bars import DailyBar, Split
from homehub_trading.data.edgar import PRETAX
from homehub_trading.data.fundamentals import Fundamentals
from homehub_trading.http import MemoryCache, PoliteClient
from tests.helpers import FakeClock

CONTACT = "scanner@example.org"
FLOW_TAGS = {
    "revenue": "Revenues",
    "net_income": "NetIncomeLoss",
    "operating_income": "OperatingIncomeLoss",
    "operating_cash_flow": "NetCashProvidedByUsedInOperatingActivities",
    "capex": "PaymentsToAcquirePropertyPlantAndEquipment",
    "depreciation": "DepreciationDepletionAndAmortization",
    "pretax_income": PRETAX[0],
    "tax_expense": "IncomeTaxExpenseBenefit",
    "discontinued": "IncomeLossFromDiscontinuedOperationsNetOfTax",
}
BALANCE_TAGS = {
    "equity": "StockholdersEquity",
    "cash": "CashAndCashEquivalentsAtCarryingValue",
    "total_debt": "LongTermDebt",
}


def to_companyfacts(f: Fundamentals, name: str = "") -> bytes:
    """A companyfacts JSON that parses back into ``f`` (the fields the fixtures use)."""
    filed_as = {(x.filed, x.period_end): x for x in f.filings}
    usd: dict[str, list[dict[str, Any]]] = {}
    shares: dict[str, list[dict[str, Any]]] = {}

    def meta(filed: date, fallback_form: str) -> dict[str, Any]:
        filing = next((x for (d, _), x in filed_as.items() if d == filed), None)
        return {
            "filed": filed.isoformat(),
            "form": filing.form if filing else fallback_form,
            "accn": filing.accession if filing else "",
        }

    for periods, form in ((f.year_versions, "10-K"), (f.interim_versions, "10-Q")):
        for p in periods:
            start = getattr(p, "start", None) or date(p.end.year, 1, 1)
            base = {"start": start.isoformat(), "end": p.end.isoformat(), **meta(p.filed, form)}
            for name_, tag in FLOW_TAGS.items():
                value = getattr(p, name_)
                if value is not None:
                    usd.setdefault(tag, []).append({**base, "val": value})
            for tag, value in p.one_offs:
                usd.setdefault(tag, []).append({**base, "val": value})
            if p.diluted_shares is not None:
                shares.setdefault("WeightedAverageNumberOfDilutedSharesOutstanding", []).append(
                    {**base, "val": p.diluted_shares}
                )
    for b in f.balance_versions:
        base = {"end": b.end.isoformat(), **meta(b.filed, "10-K")}
        for name_, tag in BALANCE_TAGS.items():
            value = getattr(b, name_)
            if value is not None:
                usd.setdefault(tag, []).append({**base, "val": value})
        if b.shares is not None:
            shares.setdefault("CommonStockSharesOutstanding", []).append({**base, "val": b.shares})
    gaap = {tag: {"units": {"USD": rows}} for tag, rows in usd.items()}
    gaap.update({tag: {"units": {"shares": rows}} for tag, rows in shares.items()})
    return json.dumps(
        {"cik": f.cik, "entityName": name or f.symbol, "facts": {"us-gaap": gaap}}
    ).encode()


FILING_COLUMNS = (
    "accessionNumber",
    "acceptanceDateTime",
    "filingDate",
    "primaryDocument",
    "items",
    "reportDate",
)


def filing(
    form: str,
    accession: str,
    accepted: str,
    document: str = "doc.htm",
    items: str = "",
    report: str = "",
) -> dict[str, str]:
    """One row of a company's recent filings, as ``submissions`` lists it. ``accepted`` is the
    SEC's acceptance time (``2026-11-20T21:30:00.000Z``); the filing date is its day."""
    return {
        "form": form,
        "accessionNumber": accession,
        "acceptanceDateTime": accepted,
        "filingDate": accepted[:10],
        "primaryDocument": document,
        "items": items,
        "reportDate": report,
    }


def submissions(
    name: str,
    sic: int = 3559,
    country: str = "",
    former: Sequence[str] = (),
    form: str = "10-K",
    recent: Sequence[Mapping[str, str]] = (),
) -> bytes:
    """A ``submissions`` answer: the profile, and (optional) the recent filings, newest first.
    Without ``recent`` it lists two forms and nothing else, which is no news to anybody."""
    address: dict[str, Any] = {"stateOrCountry": "OH", "isForeignLocation": 0, "country": None}
    if country:
        address = {"stateOrCountry": None, "isForeignLocation": 1, "country": country}
    listed: dict[str, list[str]] = {"form": [*(r["form"] for r in recent), form, "8-K"]}
    if recent:
        for column in FILING_COLUMNS:
            listed[column] = [*(r.get(column, "") for r in recent), "", ""]
    return json.dumps(
        {
            "name": name,
            "sic": str(sic),
            "addresses": {"business": address},
            "formerNames": [{"name": n} for n in former],
            "filings": {"recent": listed},
        }
    ).encode()


Handler = Callable[[httpx.Request], httpx.Response]


@dataclass
class PathWeb:
    """A fake internet routed by host and path (query strings, where API keys travel, are
    ignored for routing and kept for the asserts). Unknown paths answer 404."""

    routes: dict[str, Handler | bytes | str] = field(default_factory=dict)
    requests: list[httpx.Request] = field(default_factory=list)

    def add(self, host_path: str, body: Handler | bytes | str) -> None:
        self.routes[host_path] = body

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        route = self.routes.get(f"{request.url.host}{request.url.path}")
        if route is None:
            return httpx.Response(404)
        if callable(route):
            return route(request)
        return httpx.Response(200, content=route.encode() if isinstance(route, str) else route)

    def paths(self, host: str | None = None) -> list[str]:
        return [
            r.url.path
            for r in self.requests
            if (host is None or r.url.host == host) and r.url.path != "/robots.txt"
        ]

    def hosts(self) -> set[str]:
        return {r.url.host for r in self.requests}

    def client(self, **kwargs: Any) -> PoliteClient:
        return PoliteClient(
            MemoryCache(),
            transport=httpx.MockTransport(self.handle),
            clock=FakeClock(),
            host_interval=1.0,
            max_body=60_000_000,
            **kwargs,
        )


class FakeProvider:
    """An in-memory end-of-day provider: as-traded bars and splits per symbol."""

    def __init__(
        self,
        bars: Mapping[str, Sequence[DailyBar]] | None = None,
        splits: Sequence[Split] = (),
        *,
        name: str = "fake",
        whole_market: bool = True,
        as_traded: bool = True,
        by_day: bool = False,
        history_days: int | None = None,
        ready_from: date | None = None,
    ) -> None:
        self.name = name
        self.whole_market = whole_market
        self.as_traded = as_traded
        self.by_day = by_day
        self.history_days = history_days
        self.bars: dict[str, list[DailyBar]] = {s: list(b) for s, b in (bars or {}).items()}
        self.all_splits = list(splits)
        self.ready_from = ready_from  # days after it are "not published yet"
        self.calls: list[tuple[str, ...]] = []

    def ready(self, exchange: str, day: date) -> bool:
        self.calls.append(("ready", exchange, day.isoformat()))
        return self.ready_from is None or day <= self.ready_from

    def day(self, exchange: str, day: date) -> dict[str, DailyBar]:
        self.calls.append(("day", exchange, day.isoformat()))
        return {s: b for s, bars in self.bars.items() for b in bars if b.day == day}

    def history(self, symbol: str, exchange: str, start: date, end: date) -> list[DailyBar]:
        self.calls.append(("history", symbol))
        return [b for b in self.bars.get(symbol, []) if start <= b.day <= end]

    def splits(
        self, exchange: str, start: date, end: date, symbol: str | None = None
    ) -> list[Split]:
        self.calls.append(("splits", symbol or exchange))
        return [
            s
            for s in self.all_splits
            if start <= s.day <= end and (symbol is None or s.symbol == symbol)
        ]


@dataclass
class Clock:
    """A settable ``now`` (naive UTC) for the jobs."""

    at: datetime

    def __call__(self) -> datetime:
        return self.at
