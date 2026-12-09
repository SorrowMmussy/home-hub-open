"""Opportunity Hunter: short, asymmetric setups from its own small pot (default 10 % of capital).

Setups (daily after the close; 1 and 3 also intraday on 5-minute updates during US hours):

1. ``breakout20``: close above the highest high of the 20 sessions before, on volume >= 2x the
   50-day average, in a stock above its 200-day SMA. Stop = entry - 2 ATR(14).
2. ``rsi2``: Connors pullback, RSI(2) < 5 in an uptrend (close above the 200-day SMA). Stop =
   entry - 2 ATR(14); also exits on a close above the 5-day SMA.
3. ``earnings-gap``: on the first session after earnings (SEC 8-K item 2.02), an opening gap of
   4 % or more that, after the first 30 minutes, still trades above the gap-day open. Stop just
   under the day's low / the open.

Every trade: stop = 1R, sell half at 2R, the rest trails under the 10-day low, and a 5-day time
stop if 2R was not reached. The watchlist holds at most 80 symbols (IBKR's market data lines),
rebuilt daily: open positions, then catalysts from the spider, then the most liquid names.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date

from homehub_trading.data.calendar import add_trading_days
from homehub_trading.signals.indicators import Indicators, need
from homehub_trading.signals.types import Action, Position, Signal

SESSION_MINUTES = 390


@dataclass(frozen=True)
class HunterParams:
    breakout_days: int = 20
    volume_mult: float = 2.0
    rsi_max: float = 5.0
    gap_min: float = 0.04
    gap_wait_minutes: int = 30
    atr_days: int = 14
    atr_stop: float = 2.0
    target_r: float = 2.0
    trail_days: int = 10
    time_stop_days: int = 5
    watchlist_max: int = 80
    setups: tuple[str, ...] = ("breakout20", "rsi2", "earnings-gap")


@dataclass(frozen=True)
class IntradayQuote:
    """Today's state of one symbol during the session (from a market data snapshot)."""

    symbol: str
    day: date
    last: float
    open: float
    high: float
    low: float
    volume: float
    minutes_open: int  # minutes since 09:30 New York


def _entry(
    sym: str,
    day: date,
    price: float,
    stop: float,
    setup: str,
    p: HunterParams,
    why: tuple[str, ...],
) -> Signal | None:
    if stop <= 0 or stop >= price:
        return None
    risk = price - stop
    return Signal(
        "OH",
        sym,
        Action.BUY,
        price,
        day,
        add_trading_days(day, 1),
        stop=stop,
        target=price + p.target_r * risk,
        setup=setup,
        reason=(
            *why,
            f"1R {risk / price * 100:.1f}%, half off at {p.target_r:.0f}R, "
            f"trail {p.trail_days}d low, {p.time_stop_days}d time stop",
        ),
    )


def hunter_daily(ind: Indicators, i: int, p: HunterParams) -> list[Signal]:
    """Setups 1 and 2 on the decision day's close."""
    s = ind.s
    got = need(
        ind.at(ind.sma(200), i),
        ind.at(ind.atr(p.atr_days), i),
        ind.at(ind.prior_high(p.breakout_days), i),
        ind.at(ind.prior_avg_volume(50), i),
    )
    if got is None:
        return []
    s200, atr, high20, avg_vol = got
    close, day = s.close[i], s.days[i]
    if close <= s200:
        return []
    out: list[Signal] = []
    stop = close - p.atr_stop * atr
    if (
        "breakout20" in p.setups
        and close > high20
        and avg_vol > 0
        and s.volume[i] >= p.volume_mult * avg_vol
    ):
        why = (f"OH 20-day high breakout {high20:.2f}, vol {s.volume[i] / avg_vol:.1f}x",)
        sig = _entry(s.symbol, day, close, stop, "breakout20", p, why)
        if sig:
            out.append(sig)
    r2 = ind.at(ind.rsi(2), i)
    if "rsi2" in p.setups and r2 is not None and r2 < p.rsi_max:
        why = (f"OH RSI(2) {r2:.1f} pullback in an uptrend (above 200 SMA)",)
        sig = _entry(s.symbol, day, close, stop, "rsi2", p, why)
        if sig:
            out.append(sig)
    return out[:1]  # one setup per symbol and day


def hunter_intraday(
    ind: Indicators, i_prev: int, q: IntradayQuote, earnings_day: bool, p: HunterParams
) -> Signal | None:
    """Setups 1 (live volume pace) and 3 during the session. ``i_prev`` = yesterday's bar."""
    s = ind.s
    got = need(
        ind.at(ind.sma(200), i_prev),
        ind.at(ind.atr(p.atr_days), i_prev),
        ind.at(ind.high(p.breakout_days), i_prev),
        ind.at(ind.avg_volume(50), i_prev),
    )
    if got is None or q.last <= 0 or q.minutes_open < p.gap_wait_minutes:
        return None
    s200, atr, high20, avg_vol = got
    prev_close = s.close[i_prev]
    if (
        "earnings-gap" in p.setups
        and earnings_day
        and q.open >= prev_close * (1 + p.gap_min)
        and q.last > q.open
    ):
        stop = min(q.open, q.low) - 0.1 * atr
        why = (
            f"OH earnings gap +{(q.open / prev_close - 1) * 100:.1f}%, holds above open "
            f"{q.open:.2f} after {q.minutes_open} min",
        )
        return _entry(s.symbol, q.day, q.last, stop, "earnings-gap", p, why)
    pace = q.volume / max(q.minutes_open, 1) * SESSION_MINUTES
    if (
        "breakout20" in p.setups
        and prev_close > s200
        and q.last > high20
        and avg_vol > 0
        and pace >= p.volume_mult * avg_vol
    ):
        why = (f"OH 20-day high breakout {high20:.2f} intraday, volume pace {pace / avg_vol:.1f}x",)
        return _entry(s.symbol, q.day, q.last, q.last - p.atr_stop * atr, "breakout20", p, why)
    return None


def hunter_manage(ind: Indicators, i: int, pos: Position, p: HunterParams) -> Signal | None:
    """After the close: time stop, the RSI(2) exit, or a higher trailing stop (HOLD + stop).

    Stop and 2R target fills happen during the day in the ledger (resting orders).
    """
    s = ind.s
    close, day = s.close[i], s.days[i]
    until = add_trading_days(day, 1)
    if not pos.target_hit and pos.days_held >= p.time_stop_days:
        return Signal(
            "OH",
            s.symbol,
            Action.SELL,
            close,
            day,
            until,
            setup=pos.setup,
            reason=(f"{p.time_stop_days}-day time stop, 2R not reached",),
        )
    s5 = ind.at(ind.sma(5), i)
    if pos.setup == "rsi2" and s5 is not None and close > s5:
        return Signal(
            "OH",
            s.symbol,
            Action.SELL,
            close,
            day,
            until,
            setup=pos.setup,
            reason=(f"close {close:.2f} above 5-day SMA {s5:.2f}",),
        )
    if pos.target_hit:
        low10 = ind.at(ind.low(p.trail_days), i)
        if low10 is not None and (pos.stop is None or low10 > pos.stop):
            return Signal(
                "OH",
                s.symbol,
                Action.HOLD,
                close,
                day,
                until,
                stop=low10,
                setup=pos.setup,
                reason=(f"trail stop to {p.trail_days}-day low",),
            )
    return None


def build_watchlist(
    inds: Mapping[str, Indicators],
    day: date,
    held: Iterable[str],
    catalysts: Iterable[str],
    extra: Iterable[str] = (),
    max_n: int = 80,
) -> list[str]:
    """Open positions, extras, catalysts (news, earnings), then the most liquid names."""
    out: dict[str, None] = {}

    def add(sym: str) -> None:
        if len(out) < max_n and sym in inds:
            out[sym] = None

    for sym in [*held, *extra, *catalysts]:
        add(sym)
    liquidity: dict[str, float] = {}
    for sym, ind in inds.items():
        i = ind.s.index_of(day)
        if i is None or i < 20:
            continue
        c, v = ind.s.close, ind.s.volume
        liquidity[sym] = sum(c[k] * v[k] for k in range(i - 19, i + 1)) / 20
    for sym in sorted(liquidity, key=lambda s: (-liquidity[s], s)):
        add(sym)
    return list(out)
