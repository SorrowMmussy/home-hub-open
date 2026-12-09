"""Long-history proxy series for backtests when no ETF or stock data is at hand.

Sources (free, robots.txt allows, checked 2026-11-25):

- Kenneth R. French Data Library (Dartmouth): daily US market (CRSP, 1926-) and Developed ex US
  market (Bloomberg, 1990-) returns with the 1-month T-bill rate, and monthly value-weighted
  factor portfolios (top momentum decile, top operating-profitability quintile, cheap and
  profitable corner of the 5x5 book-to-market x profitability sort).
- FRED (St. Louis Fed, needs the free key ``HUB_TRADING_FRED_API_KEY``): the 7-year Treasury
  yield ``DGS7``, turned into an approximate bond total return (carry - duration x yield change
  + convexity), and ``DEXUSEU`` (USD per EUR).

These are index-level proxies: no fund fees, no tracking error, no bid/ask. Each pseudo-symbol
is a total-return index (start = 100) wrapped as a :class:`BarSeries` with open = high = low =
close. Raw downloads are cached in ``<data dir>/cache/proxies`` (never committed).
"""

import io
import json
import zipfile
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from homehub_trading.data.bars import BarSeries
from homehub_trading.data.protocol import DataError
from homehub_trading.http import FetchError, PoliteClient

FRENCH_URL = "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/{name}_CSV.zip"
FRED_URL = "https://api.stlouisfed.org/fred/series/observations?series_id={sid}&file_type=json"
FRENCH_FILES = {
    "us_daily": "F-F_Research_Data_Factors_daily",
    "exus_daily": "Developed_ex_US_3_Factors_Daily",
    "momentum": "10_Portfolios_Prior_12_2",
    "profitability": "Portfolios_Formed_on_OP",
    "bm_op": "25_Portfolios_BEME_OP_5x5",
}
BOND_DURATION = 6.0  # ~ modified duration of a 7-year par bond (AGG's is ~6)
BOND_CONVEXITY = 45.0

# pseudo-symbol -> what it stands in for
PROXIES: dict[str, str] = {
    "US_MKT": "SPY (US total market, CRSP value-weighted, daily)",
    "EXUS_MKT": "VEU (developed markets ex US, daily, USD)",
    "TBILL": "BIL (1-month T-bill, daily)",
    "BOND7": "AGG (7-year Treasury total return from DGS7, daily, approximation)",
    "MOM_HI": "sleeve C proxy: top momentum decile (12-2), monthly",
    "QUAL_HI": "sleeve B proxy: top operating-profitability quintile, monthly",
    "MAGIC_HI": "sleeve C-alt proxy: cheap and profitable corner of BM x OP, monthly",
    "US_MKT_M": "US market, monthly (same source as the factor portfolios)",
}
MAGIC_CELLS = ("BM4 OP4", "BM4 OP5", "BM5 OP4", "HiBM HiOP")


def _ymd(token: str) -> date | None:
    t = token.strip()
    if len(t) == 8 and t.isdigit():
        return date(int(t[:4]), int(t[4:6]), int(t[6:]))
    if len(t) == 6 and t.isdigit():
        y, m = int(t[:4]), int(t[4:])
        nxt = date(y + (m == 12), m % 12 + 1, 1)
        return nxt - timedelta(days=1)  # month end
    return None


def parse_french(text: str, section: str = "") -> dict[str, dict[date, float]]:
    """First data block (or the first after a title containing ``section``): column -> day -> %.

    Daily files have one block; monthly files start with the value-weighted monthly block.
    """
    lines = text.splitlines()
    i = 0
    if section:
        while i < len(lines) and section.lower() not in lines[i].lower():
            i += 1
    while i < len(lines) and not lines[i].startswith(","):
        i += 1
    if i >= len(lines):
        raise DataError("French library file: no data block found")
    names = [c.strip() for c in lines[i].split(",")[1:]]
    out: dict[str, dict[date, float]] = {n: {} for n in names}
    for line in lines[i + 1 :]:
        parts = line.split(",")
        day = _ymd(parts[0]) if parts else None
        if day is None:
            if line.strip():
                break
            if out[names[0]]:
                break
            continue
        for name, raw in zip(names, parts[1:], strict=False):
            try:
                v = float(raw)
            except ValueError:
                continue
            if v > -99.0:  # -99.99 / -999 = missing
                out[name][day] = v
    return out


def index_from_returns(symbol: str, returns: dict[date, float], start: float = 100.0) -> BarSeries:
    """Total-return index from simple returns in percent."""
    level = start
    days, closes = [], []
    for d in sorted(returns):
        level *= 1.0 + returns[d] / 100.0
        days.append(d)
        closes.append(level)
    return BarSeries.from_closes(symbol, days, closes, volume=0.0)


def bond_returns(yields: dict[date, float]) -> dict[date, float]:
    """Daily total return (%) of a constant-maturity bond from its yield (%)."""
    out: dict[date, float] = {}
    prev: tuple[date, float] | None = None
    for d in sorted(yields):
        y = yields[d] / 100.0
        if prev is not None:
            pd, py = prev
            dy = y - py
            carry = py * (d - pd).days / 365.0
            out[d] = 100.0 * (carry - BOND_DURATION * dy + 0.5 * BOND_CONVEXITY * dy * dy)
        prev = (d, y)
    return out


def parse_fred(body: bytes) -> dict[date, float]:
    try:
        rows = json.loads(body)["observations"]
    except (ValueError, KeyError, TypeError):
        raise DataError("FRED answered unexpected JSON") from None
    out: dict[date, float] = {}
    for r in rows:
        try:
            out[date.fromisoformat(r["date"])] = float(r["value"])
        except (KeyError, ValueError, TypeError):
            continue  # "." = no value that day
    return out


class ProxyData:
    """Downloads (once, cached for ``max_age``) and builds the proxy series."""

    def __init__(
        self,
        client: PoliteClient | None,
        cache_dir: Path,
        fred_key: str = "",
        max_age: timedelta = timedelta(days=30),
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.client = client
        self.dir = cache_dir / "proxies"
        self.fred_key = fred_key
        self.max_age = max_age
        self.now = now
        self._series: dict[str, BarSeries] = {}

    def _raw(self, filename: str, url: str, secret: dict[str, str] | None = None) -> bytes:
        path = self.dir / filename
        fresh = path.is_file() and (
            self.now() - datetime.fromtimestamp(path.stat().st_mtime, UTC) < self.max_age
        )
        if fresh or (path.is_file() and self.client is None):
            return path.read_bytes()
        if self.client is None:
            raise DataError(f"proxy data {filename} is not cached and downloads are off")
        try:
            body = self.client.get(url, conditional=False, secret_params=secret).body
        except FetchError as e:
            if path.is_file():
                return path.read_bytes()
            raise DataError(f"proxy download failed: {e}") from None
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(body)
        tmp.replace(path)
        return body

    def french(self, key: str, section: str = "") -> dict[str, dict[date, float]]:
        name = FRENCH_FILES[key]
        raw = self._raw(f"{name}.zip", FRENCH_URL.format(name=name))
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                text = z.read(z.namelist()[0]).decode("latin-1")
        except (zipfile.BadZipFile, IndexError, KeyError):
            raise DataError(f"French library: {name} is not a zip file") from None
        return parse_french(text, section)

    def fred(self, sid: str) -> dict[date, float]:
        if not self.fred_key and not (self.dir / f"fred_{sid}.json").is_file():
            raise DataError("FRED needs HUB_TRADING_FRED_API_KEY (free key)")
        body = self._raw(
            f"fred_{sid}.json", FRED_URL.format(sid=sid), secret={"api_key": self.fred_key}
        )
        return parse_fred(body)

    def series(self, symbol: str) -> BarSeries:
        if symbol in self._series:
            return self._series[symbol]
        if symbol in ("US_MKT", "EXUS_MKT", "TBILL"):
            block = self.french("exus_daily" if symbol == "EXUS_MKT" else "us_daily")
            mkt, rf = block["Mkt-RF"], block["RF"]
            rets = dict(rf) if symbol == "TBILL" else {d: mkt[d] + rf.get(d, 0.0) for d in mkt}
            s = index_from_returns(symbol, rets)
        elif symbol == "BOND7":
            s = index_from_returns(symbol, bond_returns(self.fred("DGS7")))
        elif symbol == "MOM_HI":
            s = index_from_returns(symbol, self.french("momentum")["Hi PRIOR"])
        elif symbol == "QUAL_HI":
            s = index_from_returns(symbol, self.french("profitability")["Hi 20"])
        elif symbol == "MAGIC_HI":
            cells = self.french("bm_op")
            days = sorted(set.intersection(*(set(cells[c]) for c in MAGIC_CELLS)))
            rets = {d: sum(cells[c][d] for c in MAGIC_CELLS) / len(MAGIC_CELLS) for d in days}
            s = index_from_returns(symbol, rets)
        elif symbol == "US_MKT_M":
            us = self.french("us_daily")
            total = {d: us["Mkt-RF"][d] + us["RF"][d] for d in us["RF"] if d in us["Mkt-RF"]}
            s = monthly(index_from_returns(symbol, total))
        else:
            raise DataError(f"unknown proxy {symbol}")
        self._series[symbol] = s
        return s

    def eurusd(self) -> dict[date, float]:
        return self.fred("DEXUSEU")


def monthly(series: BarSeries) -> BarSeries:
    """Last close of each month, dated at the month's last calendar day."""
    last: dict[tuple[int, int], float] = {}
    for d, c in zip(series.days, series.close, strict=True):
        last[(d.year, d.month)] = c
    days = [_ymd(f"{y:04d}{m:02d}") for y, m in sorted(last)]
    return BarSeries.from_closes(
        series.symbol,
        [d for d in days if d is not None],
        [last[k] for k in sorted(last)],
        volume=0.0,
    )
