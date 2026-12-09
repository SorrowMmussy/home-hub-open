"""Sleeve A: dual momentum (Antonacci style), monthly on the last trading day after the close.

12-month total return of US equity (SPY), ex-US equity (VEU) and T-bills (BIL). Hold the stronger
equity if it beats T-bills (absolute momentum), otherwise bonds (AGG). Optional trend filter: the
chosen equity must also close above its 200-day SMA. The rule reads the US ETFs (long, clean
history); the owner trades the UCITS twins (CSPX, EXUS, IB01, AGGG), see ``universe.yaml``.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date, timedelta

from homehub_trading.data.bars import BarSeries
from homehub_trading.data.calendar import add_trading_days
from homehub_trading.signals.indicators import sma
from homehub_trading.signals.types import Action, Signal


@dataclass(frozen=True)
class DualMomentumParams:
    us: str = "SPY"
    ex_us: str = "VEU"
    tbills: str = "BIL"
    bonds: str = "AGG"
    lookback_days: int = 365
    trend_filter: bool = False
    sma_days: int = 200
    leverage: float = 1.0


@dataclass(frozen=True)
class MomentumDecision:
    asof: date
    returns: dict[str, float]
    target: str
    why: tuple[str, ...]


def total_return(series: BarSeries, day: date, lookback_days: int) -> float | None:
    """Close on ``day`` (or the last bar before) over the last close a year earlier."""
    i = series.index_upto(day)
    j = series.index_upto(day - timedelta(days=lookback_days))
    if i < 0 or j < 0 or (series.days[i] - series.days[j]).days < lookback_days - 7:
        return None
    if day - series.days[i] > timedelta(days=7):  # stale data: no decision
        return None
    return series.close[i] / series.close[j] - 1.0


def decide(
    bars: Mapping[str, BarSeries], day: date, p: DualMomentumParams
) -> MomentumDecision | None:
    """The month's target (a signal symbol), or ``None`` without enough history."""
    rets: dict[str, float] = {}
    for sym in (p.us, p.ex_us, p.tbills):
        s = bars.get(sym)
        r = total_return(s, day, p.lookback_days) if s is not None else None
        if r is None:
            return None
        rets[sym] = r
    best = p.us if rets[p.us] >= rets[p.ex_us] else p.ex_us
    why = ["12m " + ", ".join(f"{s} {rets[s] * 100:+.1f}%" for s in (p.us, p.ex_us, p.tbills))]
    if rets[best] <= rets[p.tbills]:
        why.append(f"{best} does not beat T-bills: bonds")
        return MomentumDecision(day, rets, p.bonds, tuple(why))
    if p.trend_filter:
        s = bars[best]
        i = s.index_upto(day)
        avg = sma(s.close[: i + 1], p.sma_days)[-1] if i >= 0 else None
        if avg is None or s.close[i] <= avg:
            why.append(f"{best} below its {p.sma_days}-day SMA: bonds")
            return MomentumDecision(day, rets, p.bonds, tuple(why))
        why.append(f"{best} above its {p.sma_days}-day SMA")
    why.append(f"hold {best}")
    return MomentumDecision(day, rets, best, tuple(why))


def dual_momentum(
    bars: Mapping[str, BarSeries],
    day: date,
    held: str | None,
    sleeve_equity_eur: float,
    p: DualMomentumParams,
    trade_symbol: Callable[[str], str] = lambda s: s,
    valid_days: int = 5,
) -> list[Signal]:
    """Signals for the month: HOLD, or SELL the old holding and BUY the new one.

    ``held`` is the *signal* symbol currently held (SPY, VEU, AGG ...) or ``None``.
    """
    decision = decide(bars, day, p)
    if decision is None:
        return []
    target = decision.target
    until = add_trading_days(day, valid_days)

    def price(sig: str) -> float:
        for sym in (trade_symbol(sig), sig):
            s = bars.get(sym)
            if s is not None and (i := s.index_upto(day)) >= 0:
                return s.close[i]
        return 0.0

    if held == target:
        return [
            Signal(
                "A",
                trade_symbol(target),
                Action.HOLD,
                price(target),
                day,
                until,
                reason=decision.why,
                signal_symbol=target,
                setup="dual-momentum",
            )
        ]
    out: list[Signal] = []
    if held is not None:
        out.append(
            Signal(
                "A",
                trade_symbol(held),
                Action.SELL,
                price(held),
                day,
                until,
                reason=(*decision.why, f"switch {held} -> {target}"),
                signal_symbol=held,
                setup="dual-momentum",
            )
        )
    out.append(
        Signal(
            "A",
            trade_symbol(target),
            Action.BUY,
            price(target),
            day,
            until,
            size_eur=sleeve_equity_eur * p.leverage,
            reason=decision.why,
            signal_symbol=target,
            setup="dual-momentum",
        )
    )
    return out
