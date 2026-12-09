"""End-of-day prices for sleeve D: one interface, five adapters.

Bars are kept **as traded** in the module's :class:`~homehub_trading.data.cache.BarCache` under
the provider's name, and split events next to them; the split-adjusted series is built when it
is read. So a split is one new row and no stored bar is rewritten.

Adapters: ``manual`` (prices the owner typed), ``massive``, ``eodhd``, ``ibkr`` (reads the bars
``collect daily`` already cached: adjusted, no request of its own) and ``csv``. API keys travel
as secret query parameters: never in a stored URL, an error text or a log line.

Symbols are kept in the SEC's form (``BRK-B``); each adapter turns them into its own.
"""

import csv
import json
from collections.abc import Callable, Iterable, Mapping
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Protocol

from homehub_trading.contrarian.net import Fetcher
from homehub_trading.data.bars import DailyBar, Split, clean_bars, split_factor
from homehub_trading.data.cache import BarCache
from homehub_trading.data.calendar import NY, trading_days
from homehub_trading.data.csvfile import CSVProvider
from homehub_trading.data.protocol import DataError
from homehub_trading.http import FetchError

US = "US"
US_EXCHANGES = frozenset(
    {"NYSE", "NASDAQ", "NYSE AMERICAN", "AMEX", "ARCA", "BATS", "CBOE", "SMART"}
)
MIN_MARKET_ROWS = 500  # fewer rows than this is not a whole trading day of the US market
MASSIVE = "https://api.massive.com"
EODHD = "https://eodhd.com/api"
PROVIDER_HOSTS = ("api.massive.com", "eodhd.com")
EODHD_BULK_COST = 100  # API calls one whole-exchange request costs


def canon_symbol(symbol: str) -> str:
    """The SEC's ticker form: upper case, a dash before the share class (``BRK-B``)."""
    return symbol.strip().upper().replace(".", "-").replace("/", "-")


def market_of(exchange: str) -> str:
    """The provider's market code of a listing: ``US`` for the US exchanges, else the exchange."""
    code = exchange.strip().upper()
    return US if code in US_EXCHANGES or not code else code


class EodProvider(Protocol):
    """Where daily bars and splits come from."""

    name: str
    whole_market: bool  # one call returns an exchange's day
    as_traded: bool  # closes are as traded and splits come separately
    by_day: bool  # a history is cheaper day by day (whole market) than symbol by symbol
    history_days: int | None  # how far back the plan reaches; None = as far as there is

    def ready(self, exchange: str, day: date) -> bool: ...

    def day(self, exchange: str, day: date) -> Mapping[str, DailyBar]: ...  # whole_market only

    def history(self, symbol: str, exchange: str, start: date, end: date) -> list[DailyBar]: ...

    def splits(
        self, exchange: str, start: date, end: date, symbol: str | None = None
    ) -> list[Split]:
        """Splits with an ex-date in the range: of the whole exchange, or of one symbol (what a
        history backfill needs: one call a symbol)."""
        ...


def make_bar(day: date, o: Any, h: Any, lo: Any, c: Any, v: Any) -> DailyBar | None:
    """A bar from a provider's row, or ``None`` when the row is not usable."""
    try:
        o, h, lo, c = float(o), float(h), float(lo), float(c)
        return DailyBar(day, o, max(h, o, c), min(lo, o, c), c, max(float(v or 0.0), 0.0))
    except (TypeError, ValueError):
        return None


def make_split(symbol: str, day: Any, ratio: float) -> Split | None:
    try:
        return Split(canon_symbol(symbol), date.fromisoformat(str(day)[:10]), ratio)
    except (TypeError, ValueError):
        return None


def _get_json(
    fetcher: Fetcher, url: str, secret: Mapping[str, str], name: str, cost: int = 1
) -> Any:
    """GET and decode JSON; ``BudgetSpent`` and ``FetchError`` pass through to the job."""
    body = fetcher.get(url, secret_params=secret, cost=cost).body
    try:
        return json.loads(body)
    except ValueError:
        raise DataError(f"{name}: the answer is not JSON") from None


def _rows(data: Any) -> list[dict[str, Any]]:
    return [r for r in data if isinstance(r, dict)] if isinstance(data, list) else []


# ------------------------------------------------------------------------------ manual


class ManualProvider:
    """The prices the owner typed (table ``manual_prices``). Always ready, never a request."""

    name = "manual"
    whole_market = False
    as_traded = True
    by_day = False
    history_days: int | None = None

    def __init__(self, typed: Callable[[str, str], Mapping[date, float]]) -> None:
        self.typed = typed  # (symbol, exchange) -> day -> price

    def ready(self, exchange: str, day: date) -> bool:
        return True

    def day(self, exchange: str, day: date) -> Mapping[str, DailyBar]:
        return {}

    def history(self, symbol: str, exchange: str, start: date, end: date) -> list[DailyBar]:
        prices = self.typed(symbol, exchange)
        return [
            DailyBar(d, p, p, p, p, 0.0) for d, p in sorted(prices.items()) if start <= d <= end
        ]

    def splits(
        self, exchange: str, start: date, end: date, symbol: str | None = None
    ) -> list[Split]:
        return []  # the owner records splits in the Hub database


def overlay_typed(bars: Iterable[DailyBar], typed: Mapping[date, float]) -> list[DailyBar]:
    """A typed price replaces the provider's bar of that day (and adds a day it did not have)."""
    by_day = {b.day: b for b in bars}
    for day, price in typed.items():
        volume = by_day[day].volume if day in by_day else 0.0
        by_day[day] = DailyBar(day, price, price, price, price, volume)
    return [by_day[d] for d in sorted(by_day)]


# ----------------------------------------------------------------------------- massive


class MassiveProvider:
    """Massive (Polygon until 2025): one grouped call a day covers the US market; unadjusted
    bars, splits from ``/stocks/v1/splits``. US only; the free plan reaches 2 years back and a
    day arrives after midnight New York."""

    name = "massive"
    whole_market = True
    as_traded = True
    by_day = True
    history_days: int | None = 730

    def __init__(self, fetcher: Fetcher, api_key: str) -> None:
        self.fetcher = fetcher
        self._secret = {"apiKey": api_key}
        self._days: dict[date, dict[str, DailyBar]] = {}

    def _us(self, exchange: str) -> None:
        if exchange != US:
            raise DataError(f"massive: US stocks only, not {exchange}")

    def _paged(self, url: str) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for _ in range(50):
            data = _get_json(self.fetcher, url, self._secret, self.name)
            if not isinstance(data, dict):
                raise DataError("massive: unexpected answer")
            out += _rows(data.get("results"))
            url = str(data.get("next_url") or "")
            if not url.startswith(MASSIVE + "/"):
                break
        return out

    def _grouped(self, day: date) -> dict[str, DailyBar]:
        if day not in self._days:
            url = (
                f"{MASSIVE}/v2/aggs/grouped/locale/us/market/stocks/{day.isoformat()}"
                "?adjusted=false&include_otc=false"
            )
            data = _get_json(self.fetcher, url, self._secret, self.name)
            bars: dict[str, DailyBar] = {}
            for r in _rows(data.get("results") if isinstance(data, dict) else None):
                bar = make_bar(day, r.get("o"), r.get("h"), r.get("l"), r.get("c"), r.get("v"))
                if bar is not None and r.get("T"):
                    bars[canon_symbol(str(r["T"]))] = bar
            self._days[day] = bars
        return self._days[day]

    def ready(self, exchange: str, day: date) -> bool:
        self._us(exchange)
        try:
            return len(self._grouped(day)) >= MIN_MARKET_ROWS
        except FetchError:  # 403 until the plan serves the day; budget spent; network
            return False

    def day(self, exchange: str, day: date) -> Mapping[str, DailyBar]:
        self._us(exchange)
        return self._grouped(day)

    def history(self, symbol: str, exchange: str, start: date, end: date) -> list[DailyBar]:
        self._us(exchange)
        ticker = canon_symbol(symbol).replace("-", ".")
        url = (
            f"{MASSIVE}/v2/aggs/ticker/{ticker}/range/1/day/{start.isoformat()}/{end.isoformat()}"
            "?adjusted=false&sort=asc&limit=50000"
        )
        out = []
        for r in self._paged(url):
            try:
                day = datetime.fromtimestamp(float(r["t"]) / 1000.0, UTC).astimezone(NY).date()
            except (KeyError, TypeError, ValueError, OverflowError, OSError):
                continue
            bar = make_bar(day, r.get("o"), r.get("h"), r.get("l"), r.get("c"), r.get("v"))
            if bar is not None and start <= day <= end:
                out.append(bar)
        return clean_bars(out)

    def splits(
        self, exchange: str, start: date, end: date, symbol: str | None = None
    ) -> list[Split]:
        self._us(exchange)
        url = (
            f"{MASSIVE}/stocks/v1/splits?execution_date.gte={start.isoformat()}"
            f"&execution_date.lte={end.isoformat()}&sort=execution_date.asc&limit=5000"
        )
        if symbol:
            url += "&ticker=" + canon_symbol(symbol).replace("-", ".")
        out = []
        for r in self._paged(url):
            try:
                ratio = float(r["split_to"]) / float(r["split_from"])
            except (KeyError, TypeError, ValueError, ZeroDivisionError):
                continue
            split = make_split(str(r.get("ticker") or ""), r.get("execution_date"), ratio)
            if split is not None and split.symbol:
                out.append(split)
        return sorted(out)


# ------------------------------------------------------------------------------- eodhd


def eodhd_ratio(text: Any) -> float | None:
    """``"2.000000/1.000000"`` (new shares / old shares) -> 2.0."""
    try:
        new, old = str(text).split("/")
        return float(new) / float(old)
    except (ValueError, ZeroDivisionError):
        return None


class EodhdProvider:
    """EODHD: one bulk call returns an exchange's day (100 API calls), 30 years of as-traded
    history a symbol, US and European exchanges."""

    name = "eodhd"
    whole_market = True
    as_traded = True
    by_day = False
    history_days: int | None = None

    def __init__(self, fetcher: Fetcher, api_token: str) -> None:
        self.fetcher = fetcher
        self._secret = {"api_token": api_token}
        self._days: dict[tuple[str, date], dict[str, DailyBar]] = {}
        self._splits: dict[tuple[str, str], list[Split]] = {}

    def _bulk(self, exchange: str, day: date) -> dict[str, DailyBar]:
        key = (exchange, day)
        if key not in self._days:
            url = f"{EODHD}/eod-bulk-last-day/{exchange}?fmt=json&date={day.isoformat()}"
            data = _get_json(self.fetcher, url, self._secret, self.name, EODHD_BULK_COST)
            bars: dict[str, DailyBar] = {}
            for r in _rows(data):
                if str(r.get("date"))[:10] != day.isoformat() or not r.get("code"):
                    continue  # before the day is published the answer is the day before
                bar = make_bar(
                    day, r.get("open"), r.get("high"), r.get("low"), r.get("close"), r.get("volume")
                )
                if bar is not None:
                    bars[canon_symbol(str(r["code"]))] = bar
            self._days[key] = bars
        return self._days[key]

    def ready(self, exchange: str, day: date) -> bool:
        try:
            rows = len(self._bulk(exchange, day))
        except FetchError:
            return False
        return rows >= (MIN_MARKET_ROWS if exchange == US else 1)

    def day(self, exchange: str, day: date) -> Mapping[str, DailyBar]:
        return self._bulk(exchange, day)

    def _symbol_splits(self, symbol: str, exchange: str) -> list[Split]:
        key = (canon_symbol(symbol), exchange)
        if key not in self._splits:
            url = f"{EODHD}/splits/{key[0]}.{exchange}?fmt=json&from=1970-01-01"
            out = []
            for r in _rows(_get_json(self.fetcher, url, self._secret, self.name)):
                ratio = eodhd_ratio(r.get("split"))
                split = make_split(key[0], r.get("date"), ratio) if ratio else None
                if split is not None:
                    out.append(split)
            self._splits[key] = sorted(out)
        return self._splits[key]

    def history(self, symbol: str, exchange: str, start: date, end: date) -> list[DailyBar]:
        """Open, high, low and close are as traded. EODHD's history volume is split-adjusted,
        so it is turned back into the volume traded that day with the symbol's splits."""
        sym = canon_symbol(symbol)
        url = (
            f"{EODHD}/eod/{sym}.{exchange}?fmt=json&period=d&order=a"
            f"&from={start.isoformat()}&to={end.isoformat()}"
        )
        rows = _rows(_get_json(self.fetcher, url, self._secret, self.name))
        splits = self._symbol_splits(sym, exchange) if rows else []
        out = []
        for r in rows:
            try:
                day = date.fromisoformat(str(r.get("date"))[:10])
                volume = float(r.get("volume") or 0.0) / split_factor(splits, day)
            except (TypeError, ValueError):
                continue
            bar = make_bar(day, r.get("open"), r.get("high"), r.get("low"), r.get("close"), volume)
            if bar is not None and start <= day <= end:
                out.append(bar)
        return clean_bars(out)

    def splits(
        self, exchange: str, start: date, end: date, symbol: str | None = None
    ) -> list[Split]:
        if symbol:
            return [s for s in self._symbol_splits(symbol, exchange) if start <= s.day <= end]
        out = []
        for day in trading_days(start, end):
            url = (
                f"{EODHD}/eod-bulk-last-day/{exchange}?fmt=json&type=splits&date={day.isoformat()}"
            )
            for r in _rows(_get_json(self.fetcher, url, self._secret, self.name, EODHD_BULK_COST)):
                ratio = eodhd_ratio(r.get("split"))
                if not ratio or str(r.get("date"))[:10] != day.isoformat():
                    continue
                split = make_split(str(r.get("code") or ""), day.isoformat(), ratio)
                if split is not None and split.symbol:
                    out.append(split)
        return sorted(out)


# ------------------------------------------------------------------------- ibkr and csv


class IbkrCacheProvider:
    """The bars ``collect daily`` already put in the cache for sleeves A to OH (source
    ``ibkr``). No request of its own. Those bars are adjusted, so there are no split events and
    the P/E band is approximate."""

    name = "ibkr"
    whole_market = False
    as_traded = False
    by_day = False
    history_days: int | None = None

    def __init__(self, cache: BarCache) -> None:
        self.cache = cache

    def ready(self, exchange: str, day: date) -> bool:
        return self.cache.has_day(self.name, day)

    def day(self, exchange: str, day: date) -> Mapping[str, DailyBar]:
        raise DataError("ibkr: no whole-market call")

    def history(self, symbol: str, exchange: str, start: date, end: date) -> list[DailyBar]:
        sym = canon_symbol(symbol)
        return self.cache.load(self.name, sym, start, end) or self.cache.load(
            self.name, sym.replace("-", "."), start, end
        )

    def splits(
        self, exchange: str, start: date, end: date, symbol: str | None = None
    ) -> list[Split]:
        return []


class CsvEodProvider:
    """As-traded bars from ``<folder>/<SYMBOL>.csv`` and splits from ``<folder>/splits.csv``
    (columns ``symbol,day,ratio``). For tests and imports."""

    name = "csv"
    whole_market = False
    as_traded = True
    by_day = False
    history_days: int | None = None

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self._files = CSVProvider(folder)

    def ready(self, exchange: str, day: date) -> bool:
        return self.folder.is_dir()

    def day(self, exchange: str, day: date) -> Mapping[str, DailyBar]:
        raise DataError("csv: no whole-market call")

    def history(self, symbol: str, exchange: str, start: date, end: date) -> list[DailyBar]:
        try:
            return self._files.daily_bars(canon_symbol(symbol), start, end)
        except DataError:
            return []

    def splits(
        self, exchange: str, start: date, end: date, symbol: str | None = None
    ) -> list[Split]:
        path = self.folder / "splits.csv"
        if not path.is_file():
            return []
        out = []
        with path.open(encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f):
                try:
                    split = make_split(row["symbol"], row["day"], float(row["ratio"]))
                except (KeyError, TypeError, ValueError):
                    continue
                if split is None or not start <= split.day <= end:
                    continue
                if symbol is None or split.symbol == canon_symbol(symbol):
                    out.append(split)
        return sorted(out)


def make_provider(
    name: str,
    *,
    fetcher: Fetcher,
    cache: BarCache,
    data_dir: Path,
    typed: Callable[[str, str], Mapping[date, float]],
    massive_api_key: str = "",
    eodhd_api_key: str = "",
) -> EodProvider:
    """The adapter for a provider name (``settings.ContrarianSettings.provider_in_use``)."""
    if name == "massive":
        return MassiveProvider(fetcher, massive_api_key)
    if name == "eodhd":
        return EodhdProvider(fetcher, eodhd_api_key)
    if name == "ibkr":
        return IbkrCacheProvider(cache)
    if name == "csv":
        return CsvEodProvider(data_dir / "csv")
    return ManualProvider(typed)
