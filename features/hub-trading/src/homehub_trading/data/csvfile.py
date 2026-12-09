"""Daily bars from CSV: files on disk (:class:`CSVProvider`) and Stooq's free download
(:class:`StooqProvider`).

Accepted columns (case-insensitive): ``date`` (or ``day``/``timestamp``), ``open``, ``high``,
``low``, ``close``, ``volume`` and optionally ``adj close``/``adj_close``. With an adjusted close
the whole bar is scaled by ``adj_close / close`` so returns include dividends. That covers a
plain export, Stooq's format and an ib_async ``util.df`` export
(``date,open,high,low,close,volume,average,barCount``).

Stooq, checked 2026-11-25: ``stooq.com/robots.txt`` says ``User-agent: * / Disallow: /`` and the
CSV URL answers a JavaScript proof-of-work page instead of data. The provider honours robots.txt
(it refuses) and rejects anything that is not CSV, so it only works if Stooq opens up again.
"""

import csv
import io
from datetime import date, datetime
from pathlib import Path

from homehub_trading.data.bars import DailyBar, IntradayBar, clean_bars
from homehub_trading.data.protocol import ContractInfo, DataError
from homehub_trading.http import FetchError, PoliteClient, RobotsDenied

STOOQ_URL = "https://stooq.com/q/d/l/?s={symbol}&i=d"

_ALIASES = {
    "date": "date",
    "day": "date",
    "timestamp": "date",
    "open": "open",
    "high": "high",
    "low": "low",
    "close": "close",
    "volume": "volume",
    "adj close": "adj",
    "adj_close": "adj",
    "adjclose": "adj",
}


def _day(value: str) -> date:
    v = value.strip()
    if len(v) == 8 and v.isdigit():
        return date(int(v[:4]), int(v[4:6]), int(v[6:]))
    return datetime.fromisoformat(v.replace("Z", "+00:00")[:19] if "T" in v else v[:10]).date()


def parse_daily_csv(text: str, symbol: str = "") -> list[DailyBar]:
    """Parse a daily-bar CSV. Bad rows are skipped; a file without the columns is an error."""
    reader = csv.reader(io.StringIO(text.lstrip("﻿")))
    header = next(reader, None)
    if not header:
        raise DataError(f"empty CSV for {symbol or 'file'}")
    cols = {_ALIASES.get(h.strip().lower()): i for i, h in enumerate(header)}
    need = {"date", "open", "high", "low", "close"}
    if not need <= cols.keys():
        raise DataError(f"CSV for {symbol or 'file'} has no date/open/high/low/close columns")
    out: list[DailyBar] = []
    for row in reader:
        try:
            o, h, lo, c = (float(row[cols[k]]) for k in ("open", "high", "low", "close"))
            v = float(row[cols["volume"]]) if "volume" in cols and row[cols["volume"]] else 0.0
            if "adj" in cols and row[cols["adj"]] and c > 0:
                f = float(row[cols["adj"]]) / c
                o, h, lo, c = o * f, h * f, lo * f, c * f
            hi, low = max(h, o, c), min(lo, o, c)
            out.append(DailyBar(_day(row[cols["date"]]), o, hi, low, c, max(v, 0.0)))
        except (ValueError, IndexError):
            continue
    return clean_bars(out)


class CSVProvider:
    """Daily bars from ``<folder>/<SYMBOL>.csv`` (``BRK.B`` → ``BRK.B.csv``)."""

    name = "csv"

    def __init__(self, folder: Path) -> None:
        self.folder = folder

    def daily_bars(self, symbol: str, start: date, end: date) -> list[DailyBar]:
        path = self.folder / f"{symbol}.csv"
        if not path.is_file():
            raise DataError(f"csv: no file {path.name} in {self.folder}")
        bars = parse_daily_csv(path.read_text(encoding="utf-8", errors="replace"), symbol)
        return [b for b in bars if start <= b.day <= end]

    def intraday_bars(self, symbol: str, minutes: int, days: int) -> list[IntradayBar]:
        raise DataError("csv: no intraday bars")

    def contract(self, symbol: str) -> ContractInfo:
        return ContractInfo(symbol, "SMART", "USD", "STK")


def stooq_symbol(symbol: str) -> str:
    """``BRK.B`` → ``brk-b.us``, ``SPY`` → ``spy.us``."""
    return symbol.lower().replace(".", "-") + ".us"


class StooqProvider:
    """Stooq's free daily CSV (US symbols). Refuses when robots.txt says no (it does today)."""

    name = "stooq"

    def __init__(self, client: PoliteClient) -> None:
        self.client = client

    def daily_bars(self, symbol: str, start: date, end: date) -> list[DailyBar]:
        url = STOOQ_URL.format(symbol=stooq_symbol(symbol))
        try:
            body = self.client.get(url, conditional=False).text()
        except RobotsDenied:
            raise DataError(
                "stooq: robots.txt disallows bots (Disallow: / since 2026); use IBKR or CSV"
            ) from None
        except FetchError as e:
            raise DataError(f"stooq: {e}") from None
        head = body.lstrip()[:40].lower()
        if not head.startswith("date,"):
            what = "an HTML/bot-check page" if head.startswith("<") else repr(head[:20])
            raise DataError(f"stooq: answered {what} instead of CSV for {symbol}")
        bars = parse_daily_csv(body, symbol)
        return [b for b in bars if start <= b.day <= end]

    def intraday_bars(self, symbol: str, minutes: int, days: int) -> list[IntradayBar]:
        raise DataError("stooq: no intraday bars")

    def contract(self, symbol: str) -> ContractInfo:
        return ContractInfo(symbol, "SMART", "USD", "STK")
