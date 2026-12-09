"""Hand-built bar series for the signal and ledger tests (all synthetic)."""

from collections.abc import Sequence
from datetime import date

from homehub_trading.data.bars import BarSeries, DailyBar
from homehub_trading.data.calendar import trading_days
from homehub_trading.data.fundamentals import Balance, FiscalYear, Fundamentals

START = date(2020, 1, 2)


def sessions(n: int, start: date = START) -> list[date]:
    days = trading_days(start, date(start.year + 1 + n // 200, 12, 31))
    assert len(days) >= n
    return days[:n]


def make_series(
    symbol: str,
    closes: Sequence[float],
    volumes: Sequence[float] | None = None,
    start: date = START,
    spread: float = 0.005,
) -> BarSeries:
    """open = previous close (no gaps), high/low a little around open and close."""
    days = sessions(len(closes), start)
    bars = []
    prev = closes[0]
    for k, (d, c) in enumerate(zip(days, closes, strict=True)):
        o = prev
        v = volumes[k] if volumes is not None else 1_000_000.0
        bars.append(DailyBar(d, o, max(o, c) * (1 + spread), min(o, c) * (1 - spread), c, v))
        prev = c
    return BarSeries(symbol, bars)


def growth(n: int, start: float, yearly: float) -> list[float]:
    """Smooth exponential path, ``yearly`` return per 252 sessions."""
    step = (1 + yearly) ** (1 / 252)
    return [start * step**k for k in range(n)]


def breakout_closes() -> tuple[list[float], list[float], int]:
    """300 sessions of uptrend, a 25-session tight base, then a breakout on 2x volume.

    Returns (closes, volumes, index of the breakout day).
    """
    up = growth(300, 50.0, 0.60)
    top = up[-1]
    base = [top * (0.95 + 0.04 * ((k % 5) / 4)) for k in range(25)]  # 95-99 % of the top
    closes = up + base + [top * 1.03]
    volumes = [1_000_000.0] * (len(closes) - 1) + [2_000_000.0]
    return closes, volumes, len(closes) - 1


def company(
    symbol: str,
    revenue0: float = 10e9,
    growth_rate: float = 0.10,
    margin: float = 0.25,
    fcf_margin: float = 0.18,
    debt: float = 1e9,
    cash: float = 3e9,
    equity: float = 8e9,
    shares: float = 1e9,
    years: tuple[int, ...] = (2014, 2015, 2016, 2017, 2018, 2019),
) -> Fundamentals:
    """A company with fiscal years ending Dec 31, each filed on Feb 20 of the next year."""
    f = Fundamentals(symbol, 0)
    rev = revenue0
    for y in years:
        end, filed = date(y, 12, 31), date(y + 1, 2, 20)
        ebit = rev * margin
        f.year_versions.append(
            FiscalYear(
                end,
                filed,
                rev,
                ebit * 0.8,
                ebit,
                rev * fcf_margin + rev * 0.04,
                rev * 0.04,
                rev * 0.03,
            )
        )
        f.balance_versions.append(
            Balance(
                end,
                filed,
                total_debt=debt,
                equity=equity,
                cash=cash,
                shares=shares,
                current_assets=rev * 0.5,
                current_liabilities=rev * 0.3,
                ppe_net=rev * 0.4,
            )
        )
        rev *= 1 + growth_rate
    return f


def some[T](value: T | None) -> T:
    """The value, failing the test if it is None (narrows Optional for mypy)."""
    assert value is not None
    return value
