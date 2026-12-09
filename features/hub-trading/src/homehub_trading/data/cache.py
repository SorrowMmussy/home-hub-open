"""Bar cache: one SQLite file in the module data dir, filled incrementally.

Only missing days are fetched. Adjusted daily bars have a catch: after each dividend or split the
provider re-scales the whole history. So every top-up re-fetches a few overlapping days, and if
those no longer match what is cached, the symbol's history is fetched again in full.

Sleeve D stores as-traded bars under its end-of-day provider's name and the split events in
``splits``: nothing there is re-scaled, a split is one new row.
"""

import sqlite3
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import date, timedelta
from pathlib import Path

from homehub_trading.data.bars import DailyBar, IntradayBar, Split
from homehub_trading.data.calendar import last_closed_session
from homehub_trading.data.protocol import ContractInfo, DataError, MarketData

OVERLAP_DAYS = 7  # calendar days re-fetched on a top-up to detect a re-adjusted history
MATCH_TOLERANCE = 2e-4  # relative close difference that still counts as "the same history"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS daily (
    source TEXT NOT NULL, symbol TEXT NOT NULL, day TEXT NOT NULL,
    open REAL NOT NULL, high REAL NOT NULL, low REAL NOT NULL, close REAL NOT NULL,
    volume REAL NOT NULL, PRIMARY KEY (source, symbol, day)
);
CREATE TABLE IF NOT EXISTS span (
    source TEXT NOT NULL, symbol TEXT NOT NULL,
    first_day TEXT NOT NULL, last_day TEXT NOT NULL,
    requested_from TEXT NOT NULL, checked_upto TEXT NOT NULL,
    PRIMARY KEY (source, symbol)
);
CREATE TABLE IF NOT EXISTS splits (
    source TEXT NOT NULL, symbol TEXT NOT NULL, day TEXT NOT NULL, ratio REAL NOT NULL,
    PRIMARY KEY (source, symbol, day)
);
CREATE INDEX IF NOT EXISTS daily_source_day ON daily (source, day);
"""


class BarCache:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.db = sqlite3.connect(path)
        self.db.executescript(_SCHEMA)

    def close(self) -> None:
        self.db.close()

    def load(
        self, source: str, symbol: str, start: date | None = None, end: date | None = None
    ) -> list[DailyBar]:
        rows = self.db.execute(
            "SELECT day, open, high, low, close, volume FROM daily WHERE source = ? AND symbol = ?"
            " AND day >= ? AND day <= ? ORDER BY day",
            (source, symbol, (start or date.min).isoformat(), (end or date.max).isoformat()),
        ).fetchall()
        return [DailyBar(date.fromisoformat(r[0]), *r[1:]) for r in rows]

    def symbols(self, source: str) -> list[str]:
        sql = "SELECT symbol FROM span WHERE source = ? ORDER BY symbol"
        rows = self.db.execute(sql, (source,))
        return [r[0] for r in rows]

    def span(self, source: str, symbol: str) -> tuple[date, date, date, date] | None:
        """(first bar, last bar, earliest day ever asked for, day checked up to) or None."""
        row = self.db.execute(
            "SELECT first_day, last_day, requested_from, checked_upto FROM span"
            " WHERE source = ? AND symbol = ?",
            (source, symbol),
        ).fetchone()
        if row is None:
            return None
        a, b, c, d = (date.fromisoformat(x) for x in row)
        return a, b, c, d

    def store(
        self,
        source: str,
        symbol: str,
        bars: Iterable[DailyBar],
        requested_from: date,
        checked_upto: date,
        replace: bool = False,
    ) -> None:
        rows = [
            (source, symbol, b.day.isoformat(), b.open, b.high, b.low, b.close, b.volume)
            for b in bars
        ]
        with self.db:
            if replace:
                self.db.execute(
                    "DELETE FROM daily WHERE source = ? AND symbol = ?", (source, symbol)
                )
            self.db.executemany("INSERT OR REPLACE INTO daily VALUES (?,?,?,?,?,?,?,?)", rows)
            first, last = self.db.execute(
                "SELECT MIN(day), MAX(day) FROM daily WHERE source = ? AND symbol = ?",
                (source, symbol),
            ).fetchone()
            if first is None:
                return
            old = self.span(source, symbol)
            if old is not None and not replace:
                requested_from = min(requested_from, old[2])
                checked_upto = max(checked_upto, old[3])
            self.db.execute(
                "INSERT OR REPLACE INTO span VALUES (?,?,?,?,?,?)",
                (
                    source,
                    symbol,
                    first,
                    last,
                    requested_from.isoformat(),
                    checked_upto.isoformat(),
                ),
            )

    def store_day(self, source: str, day: date, bars: Mapping[str, DailyBar]) -> None:
        """One session's bars of many symbols (a whole-market feed). Only that day is written;
        each symbol's span grows to include it."""
        iso = day.isoformat()
        with self.db:
            self.db.executemany(
                "INSERT OR REPLACE INTO daily VALUES (?,?,?,?,?,?,?,?)",
                [
                    (source, sym, iso, b.open, b.high, b.low, b.close, b.volume)
                    for sym, b in bars.items()
                ],
            )
            self.db.executemany(
                "INSERT INTO span VALUES (?,?,?,?,?,?) ON CONFLICT (source, symbol) DO UPDATE SET"
                " first_day = MIN(first_day, excluded.first_day),"
                " last_day = MAX(last_day, excluded.last_day),"
                " checked_upto = MAX(checked_upto, excluded.checked_upto)",
                [(source, sym, iso, iso, iso, iso) for sym in bars],
            )

    def has_day(self, source: str, day: date, symbols: Sequence[str] = ()) -> bool:
        """Whether any symbol of ``source`` (or of ``symbols``, when given) has a bar for
        ``day``."""
        query, args = "SELECT 1 FROM daily WHERE source = ? AND day = ?", [source, day.isoformat()]
        if symbols:
            query += f" AND symbol IN ({','.join('?' * len(symbols))})"
            args += list(symbols)
        return self.db.execute(query + " LIMIT 1", args).fetchone() is not None

    def store_splits(self, source: str, splits: Iterable[Split]) -> list[Split]:
        """Add split events; the ones already stored are left alone. Returns the new ones."""
        new: list[Split] = []
        with self.db:
            for s in splits:
                done = self.db.execute(
                    "INSERT OR IGNORE INTO splits VALUES (?,?,?,?)",
                    (source, s.symbol, s.day.isoformat(), s.ratio),
                )
                if done.rowcount:
                    new.append(s)
        return new

    def load_splits(self, source: str, symbol: str) -> list[Split]:
        rows = self.db.execute(
            "SELECT day, ratio FROM splits WHERE source = ? AND symbol = ? ORDER BY day",
            (source, symbol),
        ).fetchall()
        return [Split(symbol, date.fromisoformat(d), r) for d, r in rows]


def _same_history(cached: list[DailyBar], fresh: list[DailyBar]) -> bool:
    by_day = {b.day: b.close for b in cached}
    overlap = [(by_day[b.day], b.close) for b in fresh if b.day in by_day]
    if not overlap:
        return False
    return all(abs(a - b) <= MATCH_TOLERANCE * max(a, b) for a, b in overlap)


class CachedMarketData:
    """A :class:`MarketData` that answers from the cache and tops it up from ``provider``."""

    def __init__(
        self,
        provider: MarketData,
        cache: BarCache,
        latest_session: Callable[[], date] = last_closed_session,
    ) -> None:
        self.provider = provider
        self.cache = cache
        self.latest_session = latest_session
        self.name = provider.name
        self.fetches = 0  # provider calls made (tests, the collect summary)

    def _fetch(self, symbol: str, start: date, end: date) -> list[DailyBar]:
        self.fetches += 1
        return self.provider.daily_bars(symbol, start, end)

    def refresh(self, symbol: str, start: date, end: date | None = None) -> str:
        """Bring the cache up to date for ``symbol`` from ``start``. Returns what was done."""
        latest = self.latest_session()
        end = min(end or latest, latest)
        src = self.name
        span = self.cache.span(src, symbol)
        if span is not None:
            first, last, asked_from, checked = span
            head_ok = start >= asked_from
            tail_ok = checked >= end or last >= end
            if head_ok and tail_ok:
                return "cached"
            if head_ok:
                fresh = self._fetch(symbol, max(first, last - timedelta(days=OVERLAP_DAYS)), end)
                cached_tail = self.cache.load(src, symbol, last - timedelta(days=OVERLAP_DAYS))
                if not fresh or max(b.day for b in fresh) <= last:
                    self.cache.store(src, symbol, [], asked_from, end)  # nothing new yet
                    return "no new bars"
                if _same_history(cached_tail, fresh):
                    self.cache.store(src, symbol, fresh, asked_from, end)
                    return f"topped up {len([b for b in fresh if b.day > last])} bars"
                start = asked_from  # the provider re-adjusted its history: take it all again
        bars = self._fetch(symbol, start, end)
        if not bars:
            raise DataError(f"{self.name}: no daily bars for {symbol}")
        self.cache.store(src, symbol, bars, start, end, replace=True)
        return f"fetched {len(bars)} bars"

    def daily_bars(self, symbol: str, start: date, end: date) -> list[DailyBar]:
        self.refresh(symbol, start, end)
        return self.cache.load(self.name, symbol, start, end)

    def cached_daily(self, symbol: str, start: date, end: date) -> list[DailyBar]:
        """Cache only, no provider call (backtests, dry runs)."""
        return self.cache.load(self.name, symbol, start, end)

    def intraday_bars(self, symbol: str, minutes: int, days: int) -> list[IntradayBar]:
        return self.provider.intraday_bars(symbol, minutes, days)

    def contract(self, symbol: str) -> ContractInfo:
        return self.provider.contract(symbol)
