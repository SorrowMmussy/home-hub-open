"""The universe: a dated S&P 500 member snapshot plus ``universe.yaml``.

Snapshot source: Wikipedia, "List of S&P 500 companies" (the ``constituents`` table: ticker,
name, GICS sector and sub-industry, CIK). S&P's own list is not free. ``universe update`` saves
``<data dir>/universe/sp500-YYYY-MM-DD.csv``; the newest one is used. Wikimedia's robot policy
wants a contact (an e-mail or a URL) in a bot's User-Agent and answers 403 without one: the
operator's own, from ``HUB_TRADING_BOT_CONTACT`` (:func:`wikipedia_user_agent`). None is made up.

Survivorship bias: a backtest over today's members only contains companies that survived and
grew into the index. Every backtest that uses the snapshot says so in its warnings.

``universe.yaml``: packaged defaults (``homehub_trading/defaults/universe.yaml``), overridden
by ``<data dir>/config/universe.yaml`` when it exists.
"""

import csv
import io
import re
from dataclasses import dataclass, field
from datetime import date
from html.parser import HTMLParser
from importlib import resources
from pathlib import Path
from typing import Any

import yaml

from homehub_trading.data.protocol import DataError, Instrument
from homehub_trading.http import USER_AGENT

WIKIPEDIA_URL = "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"
WIKIPEDIA_HOST = "en.wikipedia.org"
NO_BOT_CONTACT = (
    "the S&P 500 list comes from Wikipedia, which asks every bot for a contact in its "
    "User-Agent: set HUB_TRADING_BOT_CONTACT to your e-mail address or a URL about this bot. "
    "The us-wide universe (sleeve D's default) needs no list and works without it."
)
_EMAIL = re.compile(r"[^\s@<>()\"';]+@[^\s@<>()\"';]+\.[A-Za-z]{2,}")
_URL = re.compile(r"https?://[^\s<>()\"';]+\.[^\s<>()\"';]+")


class MissingBotContact(DataError):
    """``HUB_TRADING_BOT_CONTACT`` is not set (or is neither an e-mail nor a URL)."""


def wikipedia_user_agent(contact: str) -> str:
    """The User-Agent Wikimedia asks of a bot: name/version (contact). The contact is the
    operator's own setting; without a valid one nothing is sent."""
    value = contact.strip()
    if not value:
        raise MissingBotContact(NO_BOT_CONTACT)
    if not (_EMAIL.fullmatch(value) or _URL.fullmatch(value)):
        raise MissingBotContact(
            "HUB_TRADING_BOT_CONTACT must be an e-mail address or an http(s) URL"
        )
    return f"{USER_AGENT} ({value})"


SNAPSHOT_COLUMNS = ("symbol", "name", "sector", "sub_industry", "cik", "date_added")


@dataclass(frozen=True)
class Member:
    symbol: str
    name: str
    sector: str
    sub_industry: str = ""
    cik: int = 0
    date_added: str = ""


class _TableParser(HTMLParser):
    """Rows (lists of cell text) of the table with ``id="constituents"``."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: list[list[str]] = []
        self._depth = 0  # >0 while inside the table (nested tables count)
        self._cell: list[str] | None = None
        self._row: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "table":
            if self._depth or dict(attrs).get("id") == "constituents":
                self._depth += 1
        elif self._depth == 1 and tag == "tr":
            self._row = []
        elif self._depth == 1 and tag in ("td", "th") and self._row is not None:
            self._cell = []

    def handle_endtag(self, tag: str) -> None:
        if tag == "table" and self._depth:
            self._depth -= 1
        elif self._depth == 1 and tag in ("td", "th") and self._cell is not None:
            if self._row is not None:
                self._row.append(" ".join("".join(self._cell).split()))
            self._cell = None
        elif self._depth == 1 and tag == "tr" and self._row is not None:
            self.rows.append(self._row)
            self._row = None

    def handle_data(self, data: str) -> None:
        if self._cell is not None:
            self._cell.append(data)


def parse_wikipedia_sp500(html: str) -> list[Member]:
    parser = _TableParser()
    parser.feed(html)
    if not parser.rows:
        raise DataError("Wikipedia page has no constituents table")
    header = [h.lower() for h in parser.rows[0]]
    try:
        ix = {
            "symbol": header.index("symbol"),
            "name": header.index("security"),
            "sector": next(i for i, h in enumerate(header) if "sector" in h),
            "sub": next(i for i, h in enumerate(header) if "sub-industry" in h),
            "cik": header.index("cik"),
            "added": next(i for i, h in enumerate(header) if "date added" in h),
        }
    except (ValueError, StopIteration):
        raise DataError("Wikipedia constituents table changed its columns") from None
    out: list[Member] = []
    for row in parser.rows[1:]:
        if len(row) <= max(ix.values()):
            continue
        symbol = row[ix["symbol"]].strip().upper()
        if not symbol or not all(c.isalnum() or c == "." for c in symbol):
            continue
        cik = row[ix["cik"]].strip()
        out.append(
            Member(
                symbol=symbol,
                name=row[ix["name"]].strip(),
                sector=row[ix["sector"]].strip(),
                sub_industry=row[ix["sub"]].strip(),
                cik=int(cik) if cik.isdigit() else 0,
                date_added=row[ix["added"]].strip()[:10],
            )
        )
    if len(out) < 400:
        raise DataError(f"Wikipedia constituents table has only {len(out)} rows")
    return out


def write_snapshot(members: list[Member], folder: Path, day: date) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"sp500-{day.isoformat()}.csv"
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(SNAPSHOT_COLUMNS)
    for m in members:
        w.writerow([m.symbol, m.name, m.sector, m.sub_industry, m.cik, m.date_added])
    tmp = path.with_suffix(".tmp")
    tmp.write_text(buf.getvalue(), encoding="utf-8")
    tmp.replace(path)
    return path


def latest_snapshot(folder: Path) -> Path | None:
    files = sorted(folder.glob("sp500-*.csv"))
    return files[-1] if files else None


def read_snapshot(path: Path) -> list[Member]:
    out = []
    with path.open(encoding="utf-8") as f:
        for row in csv.DictReader(f):
            cik = (row.get("cik") or "0").strip()
            out.append(
                Member(
                    symbol=row["symbol"],
                    name=row.get("name", ""),
                    sector=row.get("sector", ""),
                    sub_industry=row.get("sub_industry", ""),
                    cik=int(cik) if cik.isdigit() else 0,
                    date_added=row.get("date_added", ""),
                )
            )
    return out


@dataclass(frozen=True)
class SleeveAMap:
    """Sleeve A: which US ETF the rule looks at and which UCITS ETF the owner buys."""

    us: tuple[str, str] = ("SPY", "CSPX")
    ex_us: tuple[str, str] = ("VEU", "EXUS")
    tbills: tuple[str, str] = ("BIL", "IB01")
    bonds: tuple[str, str] = ("AGG", "AGGG")

    def trade_for(self, signal_symbol: str) -> str:
        for sig, trade in (self.us, self.ex_us, self.tbills, self.bonds):
            if sig == signal_symbol:
                return trade
        return signal_symbol


@dataclass(frozen=True)
class UniverseConfig:
    use_sp500: bool = True
    extra: tuple[str, ...] = ()
    exclude: frozenset[str] = frozenset()
    benchmark: str = "SPY"
    market_filter: str = "SPY"
    sleeve_a: SleeveAMap = field(default_factory=SleeveAMap)
    instruments: dict[str, Instrument] = field(default_factory=dict)
    watchlist_max: int = 80
    watchlist_extra: tuple[str, ...] = ()
    magic_exclude_sectors: frozenset[str] = frozenset({"Financials", "Utilities"})

    def instrument(self, symbol: str) -> Instrument:
        return self.instruments.get(symbol) or Instrument(symbol)


def _pair(raw: Any, default: tuple[str, str]) -> tuple[str, str]:
    if not isinstance(raw, dict):
        return default
    return (str(raw.get("signal", default[0])).upper(), str(raw.get("trade", default[1])).upper())


def _symbols(raw: Any) -> tuple[str, ...]:
    """A YAML list of tickers; a single ticker without brackets is a list of one."""
    if raw is None:
        return ()
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, list | tuple):
        raise DataError("universe.yaml: ticker lists must be lists")
    return tuple(str(s).strip().upper() for s in raw if str(s).strip())


def parse_universe_yaml(text: str) -> UniverseConfig:
    try:
        return _parse_universe(text)
    except (AttributeError, TypeError, ValueError) as e:
        raise DataError(f"universe.yaml has an unexpected shape: {e}") from None


def _parse_universe(text: str) -> UniverseConfig:
    try:
        raw = yaml.safe_load(text) or {}
    except yaml.YAMLError as e:
        raise DataError(f"universe.yaml is not valid YAML: {e}") from None
    if not isinstance(raw, dict):
        raise DataError("universe.yaml must be a mapping")
    a = raw.get("sleeve_a") or {}
    d = SleeveAMap()
    instruments: dict[str, Instrument] = {}
    for sym, spec in (raw.get("instruments") or {}).items():
        spec = spec or {}
        instruments[str(sym).upper()] = Instrument(
            symbol=str(sym).upper(),
            exchange=str(spec.get("exchange", "SMART")),
            currency=str(spec.get("currency", "USD")),
            sec_type=spec.get("sec_type", "STK"),
            primary_exchange=str(spec.get("primary_exchange", "")),
            name=str(spec.get("name", "")),
        )
    hunter = raw.get("hunter") or {}
    return UniverseConfig(
        use_sp500=bool(raw.get("sp500", True)),
        extra=_symbols(raw.get("extra")),
        exclude=frozenset(_symbols(raw.get("exclude"))),
        benchmark=str(raw.get("benchmark", "SPY")).upper(),
        market_filter=str(raw.get("market_filter", "SPY")).upper(),
        sleeve_a=SleeveAMap(
            us=_pair(a.get("us"), d.us),
            ex_us=_pair(a.get("ex_us"), d.ex_us),
            tbills=_pair(a.get("tbills"), d.tbills),
            bonds=_pair(a.get("bonds"), d.bonds),
        ),
        instruments=instruments,
        watchlist_max=min(int(hunter.get("watchlist_max", 80)), 80),
        watchlist_extra=_symbols(hunter.get("extra")),
        magic_exclude_sectors=frozenset(
            raw.get("magic_exclude_sectors") or ("Financials", "Utilities")
        ),
    )


def load_universe_config(config_dir: Path) -> UniverseConfig:
    override = config_dir / "universe.yaml"
    if override.is_file():
        return parse_universe_yaml(override.read_text(encoding="utf-8"))
    text = resources.files("homehub_trading.defaults").joinpath("universe.yaml").read_text()
    return parse_universe_yaml(text)


@dataclass(frozen=True)
class Universe:
    config: UniverseConfig
    members: tuple[Member, ...]
    snapshot: Path | None

    @property
    def stocks(self) -> list[str]:
        syms = [m.symbol for m in self.members] + list(self.config.extra)
        seen: dict[str, None] = {}
        for s in syms:
            if s not in self.config.exclude:
                seen[s] = None
        return list(seen)

    def member(self, symbol: str) -> Member | None:
        for m in self.members:
            if m.symbol == symbol:
                return m
        return None

    def etfs(self) -> list[str]:
        a = self.config.sleeve_a
        return [a.us[0], a.ex_us[0], a.tbills[0], a.bonds[0]]

    def trade_etfs(self) -> list[str]:
        a = self.config.sleeve_a
        return [a.us[1], a.ex_us[1], a.tbills[1], a.bonds[1]]


def load_universe(data_dir: Path) -> Universe:
    config = load_universe_config(data_dir / "config")
    snap = latest_snapshot(data_dir / "universe") if config.use_sp500 else None
    members = tuple(read_snapshot(snap)) if snap else ()
    return Universe(config, members, snap)
