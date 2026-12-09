"""Point-in-time fundamentals and earnings days from SEC EDGAR (free, needs a contact e-mail).

What is fetched, one JSON per company, cached on disk (default 7 days):
- ``companyfacts/CIK##########.json``: every XBRL fact the company ever filed. 5-20 MB for a big
  filer, so the :class:`PoliteClient` needs ``max_body=40_000_000``.
- ``submissions/CIK##########.json``: the filing index; 8-K filings with item 2.02 ("results of
  operations") give the earnings days.

Point in time (no lookahead): every fact row carries the date of the filing that reported it.
Each (period end, filing date) becomes one :class:`FiscalYear` / :class:`Balance` version holding
what that filing said; concepts it did not report are carried forward from the previous version
of the same period, so a version is complete as of its filing date. A 10-K re-reports the two
prior years: when the numbers differ that is a restatement, visible only from that 10-K's date.
Periods are identified by their ``end`` date (the ``fy`` field is the filing's year, wrong for
comparatives).

Tags (us-gaap, USD): flows come from 10-K/20-F/40-F rows lasting 350-380 days; per filing the
first tag of each list in :data:`FLOWS` that has a value wins (companies switch tags, e.g.
SalesRevenueNet -> RevenueFromContractWithCustomer... with ASC 606 in 2018). Balance items are
instants from 10-K and 10-Q (:data:`BALANCES`); shares from the dei cover page
(EntityCommonStockSharesOutstanding, attached to the balance of the same filing), else
CommonStockSharesOutstanding.

Sleeve D (contrarian) also needs, in the same point-in-time way: year-to-date and quarterly
flows from 10-Q rows (:class:`Interim`, 60-290 days long; the same 10-Q carries the same span
of the year before), pre-tax income, tax expense, discontinued operations, diluted weighted
shares, short-term investments and the one-off tags (``fundamentals.ONE_OFF_TAGS``). The
:class:`Filing` list names each annual or quarterly report by accession number.

Known gaps: XBRL starts 2009-2011 (by filer size), so a 5-year history exists only from ~2014.
Banks and insurers report no "revenue" or "operating income" under these tags (None). Total debt
is an approximation (see :func:`_debt`; leases and other borrowings are not included). Earnings
days come from ``filings.recent`` only (the last ~1000 filings); a 2.02 8-K is sometimes not an
earnings release (preliminary results, investor days).
"""

import json
import logging
import math
import os
import tempfile
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from homehub_trading.data.calendar import NY, is_trading_day, next_trading_day, session_close
from homehub_trading.data.fundamentals import (
    ONE_OFF_TAGS,
    Balance,
    Filing,
    FiscalYear,
    Fundamentals,
    Interim,
)
from homehub_trading.http import FetchError, PoliteClient
from homehub_trading.models import utcnow
from homehub_trading.parsers import ParseError
from homehub_trading.sources.edgar import SUBMISSIONS, EdgarSource

COMPANYFACTS = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"
URLS = {"companyfacts": COMPANYFACTS, "submissions": SUBMISSIONS}
ANNUAL_FORMS = frozenset({"10-K", "10-K/A", "20-F", "20-F/A", "40-F", "40-F/A"})
BALANCE_FORMS = ANNUAL_FORMS | {"10-Q", "10-Q/A"}
ANNUAL_DAYS = range(350, 381)  # 52/53-week years included
INTERIM_FORMS = frozenset({"10-Q", "10-Q/A"})
INTERIM_DAYS = range(60, 291)  # one quarter up to nine months, 52/53-week calendars included
EARNINGS_FORMS = frozenset({"8-K", "8-K/A"})

FLOWS: dict[str, tuple[str, ...]] = {
    "revenue": (
        "Revenues",
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        "RevenueFromContractWithCustomerIncludingAssessedTax",
        "SalesRevenueNet",
        "SalesRevenueGoodsNet",
        "SalesRevenueServicesNet",
        "RevenuesNetOfInterestExpense",
    ),
    "net_income": ("NetIncomeLoss", "ProfitLoss"),
    "operating_income": ("OperatingIncomeLoss",),
    "operating_cash_flow": (
        "NetCashProvidedByUsedInOperatingActivities",
        "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations",
    ),
    "capex": ("PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"),
    "depreciation": (
        "DepreciationDepletionAndAmortization",
        "DepreciationAndAmortization",
        "DepreciationAmortizationAndAccretionNet",
        "Depreciation",
    ),
}
BALANCES: dict[str, tuple[str, ...]] = {
    "equity": (
        "StockholdersEquity",
        "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
    ),
    "cash": (
        "CashAndCashEquivalentsAtCarryingValue",
        "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
        "Cash",
    ),
    "current_assets": ("AssetsCurrent",),
    "current_liabilities": ("LiabilitiesCurrent",),
    "ppe_net": ("PropertyPlantAndEquipmentNet",),
}
# EBIT when a filer does not tag OperatingIncomeLoss: pre-tax income + interest expense.
PRETAX = (
    "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
    "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments",
)
# Read next to FLOWS for sleeve D (kept apart so the lists sleeve B documents stay as they are).
MORE_FLOWS: dict[str, tuple[str, ...]] = {
    "pretax_income": PRETAX,
    "tax_expense": ("IncomeTaxExpenseBenefit",),
    "discontinued": ("IncomeLossFromDiscontinuedOperationsNetOfTax",),
}
DILUTED_SHARES = "WeightedAverageNumberOfDilutedSharesOutstanding"
MORE_BALANCES: dict[str, tuple[str, ...]] = {
    "short_term_investments": (
        "ShortTermInvestments",
        "MarketableSecuritiesCurrent",
        "AvailableForSaleSecuritiesDebtSecuritiesCurrent",
        "OtherShortTermInvestments",
    ),
    "cash_and_short_term": ("CashCashEquivalentsAndShortTermInvestments",),
}
_ONE_OFF = "one_off:"  # prefix of the per-tag columns while versions are merged
INTEREST = ("InterestExpense", "InterestExpenseNonoperating", "InterestExpenseDebt")

# Debt tags differ a lot between filers (checked on real filings 2026-11-25: Coca-Cola reports
# LongTermDebtAndCapitalLeaseObligations*, Oracle LongTermNotesPayable + NotesPayableCurrent).
DEBT_TOTAL = (  # long-term debt including its current part
    "DebtLongtermAndShorttermCombinedAmount",  # also holds short-term borrowings
    "LongTermDebtAndCapitalLeaseObligationsIncludingCurrentMaturities",
    "LongTermDebt",
)
DEBT_NONCURRENT = (
    "LongTermDebtNoncurrent",
    "LongTermDebtAndCapitalLeaseObligations",
    "LongTermNotesPayable",
)
DEBT_CURRENT = (
    "LongTermDebtCurrent",
    "LongTermDebtAndCapitalLeaseObligationsCurrent",
    "NotesPayableCurrent",
    "DebtCurrent",  # holds short-term borrowings and commercial paper too
)
DEBT_SHORT = ("ShortTermBorrowings", "CommercialPaper", "OtherShortTermBorrowings")
DEBT = (*DEBT_TOTAL, *DEBT_NONCURRENT, *DEBT_CURRENT, *DEBT_SHORT)

log = logging.getLogger(__name__)

Key = tuple[date, date]  # (period end, filing date)
Table = dict[Key, float]
SpanKey = tuple[date, date, date]  # (period end, period start, filing date)


@dataclass(frozen=True, slots=True)
class _Row:
    end: date
    filed: date
    val: float
    accn: str
    form: str
    start: date | None


def _row(raw: object) -> _Row | None:
    """One fact row, or None when it is malformed."""
    if not isinstance(raw, dict):
        return None
    val = raw.get("val")
    if isinstance(val, bool) or not isinstance(val, int | float) or not math.isfinite(val):
        return None
    try:
        end, filed = date.fromisoformat(raw["end"]), date.fromisoformat(raw["filed"])
        start = date.fromisoformat(raw["start"]) if raw.get("start") is not None else None
    except (KeyError, TypeError, ValueError):
        return None
    return _Row(
        end, filed, float(val), str(raw.get("accn") or ""), str(raw.get("form") or ""), start
    )


def _rows(facts: Mapping[str, Any], taxonomy: str, concept: str, unit: str) -> Iterator[_Row]:
    try:
        raw = facts[taxonomy][concept]["units"][unit]
    except (KeyError, TypeError):
        return
    for item in raw if isinstance(raw, list) else ():
        if (row := _row(item)) is not None:
            yield row


def _annual(r: _Row) -> bool:
    return r.form in ANNUAL_FORMS and r.start is not None and (r.end - r.start).days in ANNUAL_DAYS


def _interim(r: _Row) -> bool:
    return (
        r.form in INTERIM_FORMS and r.start is not None and (r.end - r.start).days in INTERIM_DAYS
    )


def _instant(r: _Row) -> bool:
    return r.form in BALANCE_FORMS and r.start is None


def _table(rows: Iterator[_Row], keep: Callable[[_Row], bool]) -> Table:
    """(period end, filed) -> value of the rows ``keep`` accepts (first row of a filing wins)."""
    out: Table = {}
    for r in rows:
        if keep(r):
            out.setdefault((r.end, r.filed), r.val)
    return out


def _span_table(rows: Iterator[_Row]) -> dict[SpanKey, float]:
    """(period end, period start, filed) -> value of the 10-Q rows that last 60-290 days."""
    out: dict[SpanKey, float] = {}
    for r in rows:
        if _interim(r) and r.start is not None:
            out.setdefault((r.end, r.start, r.filed), r.val)
    return out


def _debt(parts: Mapping[str, float]) -> float:
    """Total debt from the debt tags one filing reported for one period end (approximation).

    A total tag wins (long-term debt with its current part); otherwise noncurrent + current.
    Short-term borrowings and commercial paper are added unless the tag already holds them
    (DebtLongtermAndShorttermCombinedAmount, DebtCurrent).
    """

    def first(names: tuple[str, ...]) -> tuple[str, float] | None:
        return next(((n, parts[n]) for n in names if n in parts), None)

    short = sum(parts.get(n, 0.0) for n in DEBT_SHORT)
    total = first(DEBT_TOTAL)
    if total is not None:
        name, value = total
        return value if name == "DebtLongtermAndShorttermCombinedAmount" else value + short
    noncurrent = first(DEBT_NONCURRENT)
    current = first(DEBT_CURRENT)
    value = (noncurrent[1] if noncurrent else 0.0) + (current[1] if current else 0.0)
    return value if current is not None and current[0] == "DebtCurrent" else value + short


def _merged(facts: Mapping[str, Any], concepts: tuple[str, ...]) -> Table:
    out: Table = {}
    for c in concepts:
        for k, v in _table(_rows(facts, "us-gaap", c, "USD"), _annual).items():
            out.setdefault(k, v)
    return out


def _known(table: Table, end: date, filed: date) -> float | None:
    """The latest value for period ``end`` filed on or before ``filed``."""
    best = [(f, v) for (e, f), v in table.items() if e == end and f <= filed]
    return max(best)[1] if best else None


def _ebit_fallback(facts: Mapping[str, Any], years: list[FiscalYear]) -> list[FiscalYear]:
    """Fill a missing operating income with pre-tax income + interest expense (same filing or
    an earlier one: point in time)."""
    if all(y.operating_income is not None for y in years):
        return years
    pretax, interest = _merged(facts, PRETAX), _merged(facts, INTEREST)
    out = []
    for y in years:
        if y.operating_income is None and (p := _known(pretax, y.end, y.filed)) is not None:
            y = replace(y, operating_income=p + (_known(interest, y.end, y.filed) or 0.0))
        out.append(y)
    return out


def _carry_long_term_debt(debt_parts: dict[Key, dict[str, float]]) -> None:
    """A 10-Q that tags only the current part of the debt (Oracle does) gets the long-term part
    of the newest earlier balance that was filed by then (point in time) and ended at most 400
    days before.

    Every filed version of an earlier balance is a candidate, not only its newest one: next
    year's 10-K re-reports the year-end, and that later filing must not hide the original from
    the quarters in between.
    """
    known: list[tuple[date, date, str, float]] = []  # end, filed, tag, value
    for end, filed in sorted(debt_parts, key=lambda k: (k[0], k[1])):
        parts = debt_parts[(end, filed)]
        noncurrent = next(((n, parts[n]) for n in DEBT_NONCURRENT if n in parts), None)
        if noncurrent is not None:
            known.append((end, filed, noncurrent[0], noncurrent[1]))
            continue
        if any(n in parts for n in DEBT_TOTAL):
            continue
        usable = [k for k in known if k[1] <= filed and (end - k[0]).days <= 400]
        if usable:
            _, _, tag, value = max(usable, key=lambda k: (k[0], k[1]))
            parts.setdefault(tag, value)


def _versions[K: tuple[date, ...]](
    tables: Mapping[str, list[dict[K, float]]],
) -> dict[K, dict[str, float | None]]:
    """Per (period..., filed): each field from the first table that has it, else carried forward
    from the previous version of the same period. Versions that change nothing are dropped.

    The last element of a key is the filing date; everything before it names the period.
    """
    keys = sorted({k for tabs in tables.values() for t in tabs for k in t})
    out: dict[K, dict[str, float | None]] = {}
    last: dict[tuple[date, ...], dict[str, float | None]] = {}
    for key in keys:
        before = last.get(key[:-1], {})
        merged = {
            name: next((t[key] for t in tabs if key in t), before.get(name))
            for name, tabs in tables.items()
        }
        if merged != before:
            out[key] = last[key[:-1]] = merged
    return out


def _flow_fields(values: Mapping[str, float | None]) -> dict[str, Any]:
    """Split the merged columns of one version into dataclass fields and the one-off tags."""
    fields: dict[str, Any] = {k: v for k, v in values.items() if not k.startswith(_ONE_OFF)}
    fields["one_offs"] = tuple(
        (k.removeprefix(_ONE_OFF), v)
        for k, v in values.items()
        if k.startswith(_ONE_OFF) and v is not None
    )
    return fields


def _filings(facts: Mapping[str, Any], concepts: tuple[str, ...]) -> list[Filing]:
    """One entry per annual or quarterly report: its form, date and newest period end."""
    found: dict[str, tuple[date, date, str]] = {}  # accession -> (filed, period end, form)
    for concept in concepts:
        for r in _rows(facts, "us-gaap", concept, "USD"):
            if not r.accn or r.form not in BALANCE_FORMS or r.end > r.filed:
                continue
            filed, end, _ = found.get(r.accn, (r.filed, date.min, r.form))
            found[r.accn] = (filed, max(end, r.end), r.form)
    return sorted(Filing(filed, end, accn, form) for accn, (filed, end, form) in found.items())


def parse_companyfacts(body: bytes, symbol: str) -> Fundamentals:
    """companyfacts JSON -> every filed version of the annual flows and the balance sheet."""
    try:
        data = json.loads(body)
    except ValueError:
        raise ParseError(f"EDGAR companyfacts for {symbol} is not JSON") from None
    if not isinstance(data, dict) or not isinstance(data.get("facts"), dict):
        raise ParseError(f"EDGAR answered JSON that is not companyfacts for {symbol}")
    facts: dict[str, Any] = data["facts"]
    try:
        cik = int(data.get("cik") or 0)
    except (TypeError, ValueError):
        cik = 0

    usd = {**FLOWS, **MORE_FLOWS, **{_ONE_OFF + tag: (tag,) for tag in ONE_OFF_TAGS}}
    flows = {
        f: [_table(_rows(facts, "us-gaap", c, "USD"), _annual) for c in cs] for f, cs in usd.items()
    }
    flows["diluted_shares"] = [_table(_rows(facts, "us-gaap", DILUTED_SHARES, "shares"), _annual)]
    years = [
        FiscalYear(end, filed, **_flow_fields(v)) for (end, filed), v in _versions(flows).items()
    ]
    years = _ebit_fallback(facts, years)

    spans = {
        f: [_span_table(_rows(facts, "us-gaap", c, "USD")) for c in cs] for f, cs in usd.items()
    }
    spans["diluted_shares"] = [_span_table(_rows(facts, "us-gaap", DILUTED_SHARES, "shares"))]
    interims = [
        Interim(end, filed, start=start, **_flow_fields(v))
        for (end, start, filed), v in _versions(spans).items()
    ]

    balance: dict[str, list[Table]] = {
        f: [_table(_rows(facts, "us-gaap", c, "USD"), _instant) for c in cs]
        for f, cs in {**BALANCES, **MORE_BALANCES}.items()
    }
    debt_parts: dict[Key, dict[str, float]] = {}
    filing_end: dict[str, date] = {}  # accession -> latest balance end it reports
    for concept in (*DEBT, *(c for cs in BALANCES.values() for c in cs)):
        for r in _rows(facts, "us-gaap", concept, "USD"):
            if _instant(r):
                if concept in DEBT:
                    debt_parts.setdefault((r.end, r.filed), {}).setdefault(concept, r.val)
                if r.accn and r.end > filing_end.get(r.accn, date.min):
                    filing_end[r.accn] = r.end
    _carry_long_term_debt(debt_parts)
    balance["total_debt"] = [{k: _debt(parts) for k, parts in debt_parts.items()}]
    cover: Table = {}  # dei shares sit on the cover date: move them to the filing's balance end
    for r in _rows(facts, "dei", "EntityCommonStockSharesOutstanding", "shares"):
        if _instant(r) and r.accn in filing_end:
            cover.setdefault((filing_end[r.accn], r.filed), r.val)
    gaap = _table(_rows(facts, "us-gaap", "CommonStockSharesOutstanding", "shares"), _instant)
    balance["shares"] = [cover, gaap]
    balances = [Balance(end, filed, **v) for (end, filed), v in _versions(balance).items()]
    reported = tuple(c for cs in (*usd.values(), *BALANCES.values()) for c in cs)
    return Fundamentals(symbol, cik, years, balances, interims, _filings(facts, reported))


# ---------------------------------------------------------------------------- earnings days


def _earnings_filings(body: bytes) -> Iterator[tuple[date, str]]:
    """(filing date, raw acceptance time) of every 8-K / 8-K/A with item 2.02."""
    try:
        recent = json.loads(body)["filings"]["recent"]
        forms, items, filed = recent["form"], recent["items"], recent["filingDate"]
        accepted = recent.get("acceptanceDateTime") or []
        if not all(isinstance(x, list) for x in (forms, items, filed, accepted)):
            raise TypeError
    except (ValueError, KeyError, TypeError, AttributeError):
        raise ParseError("EDGAR answered JSON that is not a submissions index") from None
    for i, form in enumerate(forms):
        if form not in EARNINGS_FORMS:
            continue
        try:
            if "2.02" not in {x.strip() for x in str(items[i]).split(",")}:
                continue
            day = date.fromisoformat(str(filed[i])[:10])
        except (IndexError, ValueError):
            continue
        yield day, str(accepted[i]) if i < len(accepted) else ""


def parse_earnings_dates(body: bytes) -> list[date]:
    """Filing dates of the earnings 8-Ks (item 2.02), sorted, unique."""
    return sorted({day for day, _ in _earnings_filings(body)})


def sec_accepted(value: str) -> datetime | None:
    """EDGAR ``acceptanceDateTime`` ("2026-11-02T21:30:23.000Z") -> aware UTC time.

    The "Z" is real UTC: checked 2026-11-25 on Apple's earnings 8-Ks, released at 16:30 New
    York, accepted 21:30Z in November (EST) and 20:30Z in July (EDT).
    """
    try:
        wall = datetime.fromisoformat(value.strip().removesuffix("Z")[:19])
    except ValueError:
        return None
    return wall.replace(tzinfo=UTC)


def earnings_reaction_day(accepted: datetime) -> date:
    """The trading day whose session first trades on a release accepted at ``accepted``.

    Aware datetimes are converted to New York time; naive ones are taken as UTC (the repo's
    convention). Before the close on a trading day -> that day; at/after the close (13:00 on
    early-close days) or on a closed day -> the next trading day.
    """
    t = (accepted if accepted.tzinfo else accepted.replace(tzinfo=UTC)).astimezone(NY)
    d = t.date()
    if is_trading_day(d) and t.time() < session_close(d):
        return d
    return next_trading_day(d)


def parse_earnings_reaction_days(body: bytes) -> list[date]:
    """Reaction days of the earnings 8-Ks, sorted, unique. Without an acceptance time the
    release is assumed after the close (next trading day): late rather than lookahead."""
    out = set()
    for day, raw in _earnings_filings(body):
        accepted = sec_accepted(raw) if raw else None
        out.add(earnings_reaction_day(accepted) if accepted else next_trading_day(day))
    return sorted(out)


# ------------------------------------------------------------------------------- the client


def write_atomic(path: Path, data: bytes) -> None:
    """Write a file through a temporary one, so a reader never sees half of it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


class EdgarFundamentals:
    """Fetches and caches companyfacts and submissions JSON; parses them on every call.

    Cache: ``cache_dir/edgar/{companyfacts,submissions}/CIK##########.json`` plus a
    ``.fetched`` sidecar with the fetch time (UTC ISO, from ``now``). A copy younger than
    ``max_age`` is used without a request. A failed fetch (network, HTTP, robots, bad JSON)
    falls back to the cached copy with a warning; without one it raises. The client's per-host
    interval (>= 1 s) keeps us far under the SEC's 10 requests/s.
    """

    def __init__(
        self,
        client: PoliteClient,
        contact: str,
        cache_dir: Path,
        max_age: timedelta = timedelta(days=7),
        now: Callable[[], datetime] = utcnow,
    ) -> None:
        self.client = client
        self.contact = contact
        self.cache_dir = Path(cache_dir)
        self.max_age = max_age
        self.now = now

    def get(self, symbol: str, cik: int) -> Fundamentals:
        facts = self._load("companyfacts", cik, lambda body: parse_companyfacts(body, symbol))
        facts.cik = facts.cik or cik
        return facts

    def earnings_days(self, symbol: str, cik: int) -> list[date]:
        """Reaction days (see :func:`earnings_reaction_day`) of the company's earnings 8-Ks."""
        return self._load("submissions", cik, parse_earnings_reaction_days)

    def path(self, kind: str, cik: int) -> Path:
        return self.cache_dir / "edgar" / kind / f"CIK{cik:010d}.json"

    def _fresh(self, stamp: Path) -> bool:
        try:
            fetched = datetime.fromisoformat(stamp.read_text().strip())
        except (OSError, ValueError):
            return False
        return timedelta(0) <= self.now() - fetched < self.max_age

    def _load[T](self, kind: str, cik: int, parse: Callable[[bytes], T]) -> T:
        headers = {"User-Agent": EdgarSource(contact=self.contact).user_agent()}  # MissingContact
        path = self.path(kind, cik)
        stamp = path.with_name(path.name + ".fetched")
        cached = path.read_bytes() if path.exists() else None
        if cached is not None and self._fresh(stamp):
            return parse(cached)
        url = URLS[kind].format(cik=cik)
        try:
            r = self.client.get(url, headers=headers, conditional=cached is not None)
            body = cached if r.not_modified else r.body
            if body is None:
                raise FetchError(f"EDGAR answered 304 for {kind} CIK {cik} with nothing cached")
            result = parse(body)
        except (FetchError, ParseError) as e:
            if cached is None:
                raise
            log.warning("EDGAR %s for CIK %s failed (%s); using the cached copy", kind, cik, e)
            return parse(cached)
        if not r.not_modified:
            write_atomic(path, body)
        write_atomic(stamp, self.now().isoformat().encode())
        return result
