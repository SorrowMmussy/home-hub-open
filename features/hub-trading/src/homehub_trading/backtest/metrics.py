"""Honest backtest metrics from an equity curve and a trade list.

Sharpe and Sortino are annualised from period returns with a zero risk-free rate (so a T-bill
sleeve shows a positive Sharpe). Periods per year are inferred from the curve's spacing.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from homehub_trading.ledger import Trade


@dataclass(frozen=True)
class CurveStats:
    start: date
    end: date
    years: float
    cagr: float
    max_dd: float
    max_dd_days: int  # longest stretch below a previous peak, in calendar days
    sharpe: float
    sortino: float
    vol: float
    worst_year: tuple[int, float] | None
    best_year: tuple[int, float] | None
    total_return: float


@dataclass(frozen=True)
class TradeStats:
    trades: int  # closed round trips (sells, trims, stops, targets)
    win_rate: float
    avg_win_eur: float
    avg_loss_eur: float
    profit_factor: float
    avg_r: float | None
    expectancy_eur: float
    worst_eur: float
    worst_r: float | None
    fees_eur: float


def periods_per_year(days: Sequence[date]) -> float:
    if len(days) < 2:
        return 252.0
    span = (days[-1] - days[0]).days / 365.25
    return (len(days) - 1) / span if span > 0 else 252.0


def curve_stats(days: Sequence[date], equity: Sequence[float]) -> CurveStats | None:
    if len(days) < 3 or equity[0] <= 0:
        return None
    years = max((days[-1] - days[0]).days / 365.25, 1e-9)
    total = equity[-1] / equity[0] - 1
    cagr = (equity[-1] / equity[0]) ** (1 / years) - 1 if equity[-1] > 0 else -1.0
    rets = [equity[i] / equity[i - 1] - 1 for i in range(1, len(equity)) if equity[i - 1] > 0]
    ppy = periods_per_year(days)
    mean = sum(rets) / len(rets)
    var = sum((r - mean) ** 2 for r in rets) / max(1, len(rets) - 1)
    down = [min(r, 0.0) ** 2 for r in rets]
    dvar = sum(down) / max(1, len(down))
    vol = math.sqrt(var * ppy)
    sharpe = mean * ppy / vol if vol > 0 else 0.0
    sortino = mean * ppy / math.sqrt(dvar * ppy) if dvar > 0 else 0.0
    peak, peak_day, max_dd, longest = equity[0], days[0], 0.0, 0
    for d, e in zip(days, equity, strict=True):
        if e >= peak:
            peak, peak_day = e, d
        else:
            max_dd = max(max_dd, 1 - e / peak)
            longest = max(longest, (d - peak_day).days)
    by_year: dict[int, tuple[float, float]] = {}
    prev = equity[0]
    for d, e in zip(days, equity, strict=True):
        first, _ = by_year.get(d.year, (prev, prev))
        by_year[d.year] = (first, e)
        prev = e
    yearly = {y: b / a - 1 for y, (a, b) in by_year.items() if a > 0}
    # first and last calendar years are partial: still shown, they are real
    worst = min(yearly.items(), key=lambda kv: kv[1]) if yearly else None
    best = max(yearly.items(), key=lambda kv: kv[1]) if yearly else None
    return CurveStats(
        days[0], days[-1], years, cagr, max_dd, longest, sharpe, sortino, vol, worst, best, total
    )


def trade_stats(trades: Sequence[Trade]) -> TradeStats:
    closed = [t for t in trades if t.pnl_eur is not None]
    fees = sum(t.fee_eur for t in trades)
    if not closed:
        return TradeStats(0, 0.0, 0.0, 0.0, 0.0, None, 0.0, 0.0, None, fees)
    wins = [t.pnl_eur or 0.0 for t in closed if (t.pnl_eur or 0.0) > 0]
    losses = [t.pnl_eur or 0.0 for t in closed if (t.pnl_eur or 0.0) <= 0]
    rs = [t.r for t in closed if t.r is not None]
    gross_loss = -sum(losses)
    return TradeStats(
        trades=len(closed),
        win_rate=len(wins) / len(closed),
        avg_win_eur=sum(wins) / len(wins) if wins else 0.0,
        avg_loss_eur=sum(losses) / len(losses) if losses else 0.0,
        profit_factor=sum(wins) / gross_loss if gross_loss > 0 else math.inf,
        avg_r=sum(rs) / len(rs) if rs else None,
        expectancy_eur=sum(t.pnl_eur or 0.0 for t in closed) / len(closed),
        worst_eur=min(t.pnl_eur or 0.0 for t in closed),
        worst_r=min(rs) if rs else None,
        fees_eur=fees,
    )


def split_index(days: Sequence[date], oos_share: float = 0.3) -> int:
    """First index of the out-of-sample part (the last ``oos_share`` of the calendar span)."""
    if not days:
        return 0
    cut = days[0] + (days[-1] - days[0]) * (1 - oos_share)
    for i, d in enumerate(days):
        if d >= cut:
            return i
    return len(days)


def top_days_share(days: Sequence[date], equity: Sequence[float], n: int = 5) -> float | None:
    """Share of the total profit made on the best ``n`` days (None if no profit)."""
    gains = [equity[i] - equity[i - 1] for i in range(1, len(equity))]
    total = equity[-1] - equity[0] if equity else 0.0
    if total <= 0:
        return None
    return sum(g for g in sorted(gains, reverse=True)[:n] if g > 0) / total
