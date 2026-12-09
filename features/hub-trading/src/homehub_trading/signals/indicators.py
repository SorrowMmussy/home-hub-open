"""Causal indicators: the value at index ``i`` only uses bars ``0..i`` (``prior_*``: ``0..i-1``).

``None`` = not enough history yet. :class:`Indicators` caches them per series, so a backtest
computes each one once and the live run (last index) gets the very same numbers.
"""

from collections import deque
from collections.abc import Callable, Sequence

from homehub_trading.data.bars import BarSeries

Line = list[float | None]


def sma(values: Sequence[float], n: int) -> Line:
    out: Line = [None] * len(values)
    total = 0.0
    for i, v in enumerate(values):
        total += v
        if i >= n:
            total -= values[i - n]
        if i >= n - 1:
            out[i] = total / n
    return out


def _rolling(values: Sequence[float], n: int, better: Callable[[float, float], bool]) -> Line:
    out: Line = [None] * len(values)
    q: deque[int] = deque()
    for i, v in enumerate(values):
        while q and not better(values[q[-1]], v):
            q.pop()
        q.append(i)
        if q[0] <= i - n:
            q.popleft()
        if i >= n - 1:
            out[i] = values[q[0]]
    return out


def rolling_max(values: Sequence[float], n: int) -> Line:
    """Max of the ``n`` values ending at ``i`` (inclusive)."""
    return _rolling(values, n, lambda a, b: a > b)


def rolling_min(values: Sequence[float], n: int) -> Line:
    return _rolling(values, n, lambda a, b: a < b)


def shift(line: Line, k: int = 1) -> Line:
    """``out[i] = line[i - k]``: turns an inclusive window into "the ``n`` bars before ``i``"."""
    pad: Line = [None] * k
    return pad + line[: len(line) - k] if k else list(line)


def rsi(closes: Sequence[float], n: int) -> Line:
    """Wilder's RSI (RSI(2) for the Connors pullback)."""
    out: Line = [None] * len(closes)
    if len(closes) <= n:
        return out
    gains = losses = 0.0
    for i in range(1, n + 1):
        ch = closes[i] - closes[i - 1]
        gains += max(ch, 0.0)
        losses += max(-ch, 0.0)
    avg_g, avg_l = gains / n, losses / n
    out[n] = 100.0 if avg_l == 0 else 100.0 - 100.0 / (1.0 + avg_g / avg_l)
    for i in range(n + 1, len(closes)):
        ch = closes[i] - closes[i - 1]
        avg_g = (avg_g * (n - 1) + max(ch, 0.0)) / n
        avg_l = (avg_l * (n - 1) + max(-ch, 0.0)) / n
        out[i] = 100.0 if avg_l == 0 else 100.0 - 100.0 / (1.0 + avg_g / avg_l)
    return out


def atr(high: Sequence[float], low: Sequence[float], close: Sequence[float], n: int) -> Line:
    """Wilder's average true range."""
    out: Line = [None] * len(close)
    trs: list[float] = []
    prev: float | None = None
    for i in range(len(close)):
        tr = high[i] - low[i] if prev is None else max(high[i], prev) - min(low[i], prev)
        trs.append(tr)
        prev = close[i]
        if i == n - 1:
            out[i] = sum(trs) / n
        elif i >= n:
            last = out[i - 1] or 0.0
            out[i] = (last * (n - 1) + tr) / n
    return out


def need(*vals: float | None) -> list[float] | None:
    """All values, or ``None`` if any is missing (keeps engines free of None checks)."""
    out = [v for v in vals if v is not None]
    return out if len(out) == len(vals) else None


def change(values: Sequence[float], i: int, lookback: int) -> float | None:
    """Simple return from ``i - lookback`` to ``i``."""
    if i - lookback < 0 or i >= len(values) or values[i - lookback] <= 0:
        return None
    return values[i] / values[i - lookback] - 1.0


class Indicators:
    """Lazily computed, cached indicator lines of one :class:`BarSeries`."""

    def __init__(self, series: BarSeries) -> None:
        self.s = series
        self._cache: dict[tuple[str, int], Line] = {}

    def _get(self, key: tuple[str, int], make: Callable[[], Line]) -> Line:
        line = self._cache.get(key)
        if line is None:
            line = self._cache[key] = make()
        return line

    def sma(self, n: int) -> Line:
        return self._get(("sma", n), lambda: sma(self.s.close, n))

    def high(self, n: int) -> Line:
        """Highest high of the ``n`` bars ending at ``i``."""
        return self._get(("high", n), lambda: rolling_max(self.s.high, n))

    def low(self, n: int) -> Line:
        return self._get(("low", n), lambda: rolling_min(self.s.low, n))

    def prior_high(self, n: int) -> Line:
        """Highest high of the ``n`` bars before ``i`` (today excluded)."""
        return self._get(("prior_high", n), lambda: shift(self.high(n)))

    def prior_low(self, n: int) -> Line:
        return self._get(("prior_low", n), lambda: shift(self.low(n)))

    def avg_volume(self, n: int) -> Line:
        """Average volume of the ``n`` bars ending at ``i``."""
        return self._get(("vol", n), lambda: sma(self.s.volume, n))

    def prior_avg_volume(self, n: int) -> Line:
        return self._get(("prior_vol", n), lambda: shift(self.avg_volume(n)))

    def rsi(self, n: int) -> Line:
        return self._get(("rsi", n), lambda: rsi(self.s.close, n))

    def atr(self, n: int) -> Line:
        return self._get(("atr", n), lambda: atr(self.s.high, self.s.low, self.s.close, n))

    def at(self, line: Line, i: int) -> float | None:
        return line[i] if 0 <= i < len(line) else None
