"""Which companies sleeve D scans: ``us-wide``, ``sp500`` or ``custom``.

``us-wide`` is built from the SEC's own files, so no index licence is needed and it costs a
handful of requests: ``company_tickers_exchange.json`` (every listed filer with its exchange),
then one ``frames`` call per revenue tag and year (one call returns that concept for every
filer) to keep the companies near the revenue floor. Facts and profiles are then fetched for
those only. The exact floors (revenue of the last 12 months, market value, turnover, price,
industry) are judged later, from the facts and the prices: :func:`..screen.floors`.

Watched and held companies are scanned whatever the mode.
"""

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from homehub_trading.contrarian.filings import Sec
from homehub_trading.contrarian.params import UniverseParams
from homehub_trading.contrarian.prices import canon_symbol
from homehub_trading.data.edgar import FLOWS
from homehub_trading.data.universe import load_universe
from homehub_trading.http import FetchError
from homehub_trading.parsers import ParseError

PREFILTER = 0.8  # a company within 20 % of the revenue floor in a fiscal year is fetched
EVERY_EXCHANGE = ("NYSE", "Nasdaq", "CBOE", "OTC")  # all the SEC's ticker file knows
_SUFFIXES = re.compile(
    r"\b(incorporated|inc|corporation|corp|company|co|limited|ltd|plc|holdings|holding|group"
    r"|sa|nv|ag|se|lp|llc)\b\.?",
    re.I,
)
_PUNCTUATION = re.compile(r"[^\w\s&-]|_")
_DOT_COM = re.compile(r"(?<=\w)\.com\b", re.IGNORECASE)  # "Amazon.com, Inc." is "Amazon"


@dataclass(frozen=True)
class Listing:
    cik: int
    symbol: str
    name: str
    exchange: str


def core_name(name: str) -> str:
    """The legal name without its legal form, a ".com" and punctuation: "Northwind Tools, Inc."
    -> "Northwind Tools", "Amazon.com, Inc." -> "Amazon". Never empty for a non-empty name."""
    text = _PUNCTUATION.sub(" ", _DOT_COM.sub("", name).replace("/", " "))
    words = " ".join(_SUFFIXES.sub(" ", text).split()).strip(" &-")
    return words or " ".join(text.split())


def parse_tickers(body: bytes, exchanges: Iterable[str]) -> list[Listing]:
    """``company_tickers_exchange.json`` -> one listing per CIK on the wanted exchanges.

    A company with several share classes has several rows: the first one (the file lists the
    primary class first) is its ticker.
    """
    try:
        data = json.loads(body)
        fields, rows = list(data["fields"]), data["data"]
        at = {name: fields.index(name) for name in ("cik", "name", "ticker", "exchange")}
        if not isinstance(rows, list):
            raise TypeError
    except (ValueError, KeyError, TypeError):
        raise ParseError("the SEC's ticker file has an unexpected shape") from None
    wanted = {e.lower() for e in exchanges}
    out: dict[int, Listing] = {}
    for row in rows:
        try:
            cik, exchange = int(row[at["cik"]]), str(row[at["exchange"]] or "")
            symbol = canon_symbol(str(row[at["ticker"]] or ""))
        except (IndexError, TypeError, ValueError):
            continue
        if cik > 0 and symbol and exchange.lower() in wanted and cik not in out:
            out[cik] = Listing(cik, symbol, str(row[at["name"]] or "").strip(), exchange)
    return list(out.values())


def revenue_candidates(sec: Sec, floor: float, today: date) -> tuple[set[int], list[str]]:
    """The CIKs whose revenue in one of the last two calendar years is near the floor or above
    it, from the ``frames`` API (one call per revenue tag and year). Also returns the calls
    that failed: a missing frame only narrows the list for that tag."""
    best: dict[int, float] = {}
    failed: list[str] = []
    for year in (today.year - 1, today.year - 2):
        for tag in FLOWS["revenue"]:
            try:
                frame = sec.frame(tag, f"CY{year}")
            except (FetchError, ParseError) as e:
                failed.append(f"{tag} CY{year}: {e}")
                continue
            for cik, (_, value) in frame.items():
                best[cik] = max(best.get(cik, 0.0), value)
    return {cik for cik, value in best.items() if value >= PREFILTER * floor}, failed


def us_wide(sec: Sec, p: UniverseParams, today: date) -> tuple[list[Listing], list[str], set[int]]:
    """Listed 10-K filers near the revenue floor, the frames that could not be read, and the
    CIK of every company the ticker file lists on the wanted exchanges, whatever its revenue
    (a member that is no longer among them was delisted). Needs about 15 requests."""
    listings = parse_tickers(sec.tickers(), p.exchanges)
    if not listings:  # a broken file must not read as "every company was delisted"
        raise ParseError("the SEC's ticker file lists no company on the wanted exchanges")
    keep, failed = revenue_candidates(sec, p.revenue_floor, today)
    return [x for x in listings if x.cik in keep], failed, {x.cik for x in listings}


def every_listing(sec: Sec | None) -> list[Listing]:
    """Every company of the SEC's ticker file, whatever its exchange (one request). Nothing
    without the SEC contact."""
    return parse_tickers(sec.tickers(), EVERY_EXCHANGE) if sec is not None else []


def sp500(data_dir: Path, sec: Sec | None = None) -> list[Listing]:
    """The S&P 500 snapshot the module already keeps (``universe update``). The snapshot has
    no exchange column: the exchange comes from the SEC's ticker file. It is ``""`` (not
    known) for a company the file does not list, without the SEC contact, and when the file
    cannot be read."""
    members = [m for m in load_universe(data_dir).members if m.cik]
    try:
        every = every_listing(sec) if members else []
    except (FetchError, ParseError):
        every = []
    exchange = {x.cik: x.exchange for x in every}
    return [
        Listing(m.cik, canon_symbol(m.symbol), m.name, exchange.get(m.cik, "")) for m in members
    ]


def custom(data_dir: Path, sec: Sec | None) -> tuple[list[Listing], list[str]]:
    """``extra:`` of ``universe.yaml``. CIKs come from the S&P snapshot or the SEC's ticker
    file, exchanges from the ticker file (one request; ``""`` = not known, as in
    :func:`sp500`)."""
    universe = load_universe(data_dir)
    wanted = [canon_symbol(s) for s in universe.config.extra]
    members = {canon_symbol(m.symbol): m for m in universe.members if m.cik}
    missing = [s for s in wanted if s not in members]
    try:
        every = every_listing(sec) if wanted else []
    except (FetchError, ParseError):
        if missing:  # their CIKs are in that file only
            raise
        every = []
    exchange = {x.cik: x.exchange for x in every}
    known = {
        symbol: Listing(m.cik, symbol, m.name, exchange.get(m.cik, ""))
        for symbol, m in members.items()
    }
    known.update({x.symbol: x for x in every if x.symbol in missing})
    return [known[s] for s in wanted if s in known], [s for s in wanted if s not in known]


def resolve_mode(mode: str, whole_market: bool) -> str:
    """``auto`` is ``us-wide`` when one call returns the market's day, else ``sp500``."""
    if mode != "auto":
        return mode
    return "us-wide" if whole_market else "sp500"
