"""Bar types. Daily bars are split- and dividend-adjusted (total return) where the provider can.

Sleeve D keeps its bars as traded and the split events apart (:class:`Split`):
:func:`split_adjusted` builds the adjusted series when it is read, so a split is one new row and
no stored bar is ever rewritten.

:class:`BarSeries` keeps one symbol's daily bars in columns, oldest first, so the indicators and
the backtests can walk them quickly. Slicing is the only way to "go back in time": an engine that
gets ``series.upto(day)`` cannot see later bars.
"""

import bisect
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime


@dataclass(frozen=True, slots=True)
class DailyBar:
    day: date
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0

    def __post_init__(self) -> None:
        values = (self.open, self.high, self.low, self.close)
        if min(values) <= 0 or self.volume < 0:
            raise ValueError(f"bad bar on {self.day}: prices must be > 0, volume >= 0")
        if self.high < max(self.open, self.close) * 0.9999 or self.low > (
            min(self.open, self.close) * 1.0001
        ):
            raise ValueError(f"bad bar on {self.day}: high/low do not contain open/close")


@dataclass(frozen=True, slots=True)
class IntradayBar:
    ts: datetime  # bar start, timezone-aware
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0


@dataclass(frozen=True, slots=True, order=True)
class Split:
    """A share split. ``day`` is the ex-date: the first session that trades at the new price.

    ``ratio`` = new shares per old share: 2.0 for a 2-for-1 split, 0.1 for a 1-for-10 reverse
    split.
    """

    symbol: str
    day: date
    ratio: float

    def __post_init__(self) -> None:
        if not self.ratio > 0 or self.ratio == 1.0:
            raise ValueError(f"bad split of {self.symbol} on {self.day}: ratio {self.ratio}")


def split_factor(splits: Iterable[Split], after: date, upto: date | None = None) -> float:
    """Product of the ratios of the splits with ``after < ex-date`` (and ``<= upto`` if given)."""
    factor = 1.0
    for s in splits:
        if s.day > after and (upto is None or s.day <= upto):
            factor *= s.ratio
    return factor


def split_adjusted(bars: Iterable[DailyBar], splits: Sequence[Split]) -> list[DailyBar]:
    """As-traded bars -> split-adjusted bars: prices divided, and volume multiplied, by the
    product of the ratios of every later split. Dividends are not adjusted for."""
    if not splits:
        return clean_bars(bars)
    out = []
    for b in clean_bars(bars):
        f = split_factor(splits, b.day)
        out.append(
            b
            if f == 1.0
            else DailyBar(b.day, b.open / f, b.high / f, b.low / f, b.close / f, b.volume * f)
        )
    return out


def clean_bars(bars: Iterable[DailyBar]) -> list[DailyBar]:
    """Sorted by day, one bar per day (the last one given wins)."""
    by_day: dict[date, DailyBar] = {}
    for b in bars:
        by_day[b.day] = b
    return [by_day[d] for d in sorted(by_day)]


class BarSeries:
    """One symbol's daily bars in columns, oldest first, one bar per day."""

    __slots__ = ("close", "days", "high", "low", "open", "symbol", "volume")

    def __init__(self, symbol: str, bars: Iterable[DailyBar]) -> None:
        rows = clean_bars(bars)
        self.symbol = symbol
        self.days: list[date] = [b.day for b in rows]
        self.open: list[float] = [b.open for b in rows]
        self.high: list[float] = [b.high for b in rows]
        self.low: list[float] = [b.low for b in rows]
        self.close: list[float] = [b.close for b in rows]
        self.volume: list[float] = [b.volume for b in rows]

    def __len__(self) -> int:
        return len(self.days)

    def __repr__(self) -> str:
        span = f"{self.days[0]}..{self.days[-1]}" if self.days else "empty"
        return f"BarSeries({self.symbol!r}, {len(self)} bars, {span})"

    def bar(self, i: int) -> DailyBar:
        return DailyBar(
            self.days[i], self.open[i], self.high[i], self.low[i], self.close[i], self.volume[i]
        )

    def bars(self) -> list[DailyBar]:
        return [self.bar(i) for i in range(len(self))]

    def index_upto(self, day: date) -> int:
        """Index of the last bar on or before ``day``, -1 if none."""
        return bisect.bisect_right(self.days, day) - 1

    def index_of(self, day: date) -> int | None:
        i = self.index_upto(day)
        return i if i >= 0 and self.days[i] == day else None

    def head(self, n: int) -> "BarSeries":
        """The first ``n`` bars (indices ``0..n-1``)."""
        out = BarSeries.__new__(BarSeries)
        out.symbol = self.symbol
        out.days = self.days[:n]
        out.open = self.open[:n]
        out.high = self.high[:n]
        out.low = self.low[:n]
        out.close = self.close[:n]
        out.volume = self.volume[:n]
        return out

    def upto(self, day: date) -> "BarSeries":
        """Bars on or before ``day``: everything an engine may know after that day's close."""
        return self.head(self.index_upto(day) + 1)

    @classmethod
    def from_closes(
        cls, symbol: str, days: Sequence[date], closes: Sequence[float], volume: float = 1e6
    ) -> "BarSeries":
        """A series where open = high = low = close (index levels, proxies, tests)."""
        return cls(
            symbol,
            (DailyBar(d, c, c, c, c, volume) for d, c in zip(days, closes, strict=True)),
        )
