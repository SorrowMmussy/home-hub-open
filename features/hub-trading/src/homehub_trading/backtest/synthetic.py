"""A seeded synthetic market for tests and machinery checks. Labelled SYNTHETIC everywhere.

Stocks follow the market (beta) plus their own trend regimes (some strong runs, some slumps),
with volume that jumps on big moves, so breakouts, pullbacks and bases do occur. Fundamentals are
made up per stock and year and "filed" 60 days after the fiscal year end.
"""

import math
import random
from datetime import date, timedelta

from homehub_trading.data.bars import BarSeries, DailyBar
from homehub_trading.data.calendar import trading_days
from homehub_trading.data.fundamentals import Balance, FiscalYear, Fundamentals

SECTORS = (
    "Information Technology",
    "Health Care",
    "Industrials",
    "Financials",
    "Utilities",
    "Consumer Discretionary",
)


def _walk(
    rng: random.Random,
    days: list[date],
    drift: float,
    vol: float,
    start: float,
    market: list[float] | None = None,
    beta: float = 1.0,
    regimes: bool = False,
    base_volume: float = 1e6,
) -> list[DailyBar]:
    bars: list[DailyBar] = []
    price = start
    mu = drift
    for k, d in enumerate(days):
        if regimes and rng.random() < 1 / 120:  # a new regime about every half year
            mu = rng.choice((-0.25, 0.0, 0.1, 0.45, 0.9))
        m = market[k] if market else 0.0
        r = beta * m + mu / 252 + vol / math.sqrt(252) * rng.gauss(0, 1)
        o = price * (1 + vol / math.sqrt(252) * 0.3 * rng.gauss(0, 1))
        c = max(0.5, price * (1 + r))
        hi = max(o, c) * (1 + abs(rng.gauss(0, vol / math.sqrt(252) * 0.5)))
        lo = min(o, c) * (1 - abs(rng.gauss(0, vol / math.sqrt(252) * 0.5)))
        surge = 1 + 8 * abs(r) / max(vol / math.sqrt(252), 1e-9) * 0.25
        v = base_volume * surge * math.exp(rng.gauss(0, 0.25))
        bars.append(DailyBar(d, max(o, 0.01), hi, max(lo, 0.01), c, v))
        price = c
    return bars


def synthetic_market(
    seed: int = 7,
    n_stocks: int = 40,
    start: date = date(2005, 1, 3),
    end: date = date(2016, 12, 30),
) -> tuple[dict[str, BarSeries], dict[str, Fundamentals], dict[str, str]]:
    rng = random.Random(seed)  # noqa: S311 (test data, not crypto)
    days = trading_days(start, end)
    mkt = [0.07 / 252 + 0.16 / math.sqrt(252) * rng.gauss(0, 1) for _ in days]
    series: dict[str, BarSeries] = {}
    level, spy = 100.0, []
    for k, d in enumerate(days):
        o = level
        level *= 1 + mkt[k]
        hi, lo = max(o, level) * 1.003, min(o, level) * 0.997
        spy.append(DailyBar(d, o, hi, lo, level, 8e7 * math.exp(rng.gauss(0, 0.2))))
    series["SPY"] = BarSeries("SPY", spy)
    series["VEU"] = BarSeries("VEU", _walk(rng, days, 0.02, 0.10, 50.0, mkt, 0.8))
    series["BIL"] = BarSeries("BIL", _walk(rng, days, 0.02, 0.003, 90.0))
    series["AGG"] = BarSeries("AGG", _walk(rng, days, 0.04, 0.04, 100.0))
    funds: dict[str, Fundamentals] = {}
    sectors: dict[str, str] = {}
    for n in range(n_stocks):
        sym = f"S{n:03d}"
        beta = rng.uniform(0.6, 1.5)
        bars = _walk(
            rng,
            days,
            rng.uniform(-0.05, 0.15),
            rng.uniform(0.2, 0.45),
            rng.uniform(20, 200),
            mkt,
            beta,
            regimes=True,
            base_volume=rng.uniform(5e5, 5e6),
        )
        series[sym] = BarSeries(sym, bars)
        sectors[sym] = SECTORS[n % len(SECTORS)]
        funds[sym] = _fundamentals(rng, sym, start, end)
    return series, funds, sectors


def _fundamentals(rng: random.Random, sym: str, start: date, end: date) -> Fundamentals:
    f = Fundamentals(sym, cik=0)
    revenue = rng.uniform(2e9, 40e9)
    growth = rng.uniform(-0.03, 0.18)
    margin = rng.uniform(0.03, 0.35)
    shares = rng.uniform(1e8, 2e9)
    debt_ratio = rng.uniform(0.0, 1.5)
    for year in range(start.year - 6, end.year + 1):
        fy_end = date(year, 12, 31)
        filed = fy_end + timedelta(days=60)
        revenue *= 1 + growth + rng.gauss(0, 0.04)
        ebit = revenue * max(-0.05, margin + rng.gauss(0, 0.03))
        ocf = ebit * rng.uniform(0.8, 1.3)
        capex = revenue * rng.uniform(0.02, 0.08)
        f.year_versions.append(
            FiscalYear(fy_end, filed, revenue, ebit * 0.75, ebit, ocf, capex, revenue * 0.04)
        )
        equity = revenue * rng.uniform(0.3, 1.0)
        f.balance_versions.append(
            Balance(
                fy_end,
                filed,
                total_debt=ebit * debt_ratio * 2,
                equity=equity,
                cash=revenue * 0.1,
                shares=shares,
                current_assets=revenue * 0.4,
                current_liabilities=revenue * 0.3,
                ppe_net=revenue * 0.3,
            )
        )
    return f
