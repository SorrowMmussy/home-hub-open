"""Sleeve C: growth breakouts (Minervini trend template + O'Neil-style base), daily after close.

Trend template on the decision day: close above the 150- and 200-day SMA; the 200-day SMA higher
than a month (21 sessions) ago; 50 > 150 > 200; close within 25 % of the 52-week high and at least
30 % above the 52-week low; relative strength rank >= 70 against the universe.

Base: the longest window of 15-40 sessions before today whose range (high - low) / high is at
most 15 %. Pivot = the base high. BUY when today's close is above the pivot on volume >= 1.5x
the 50-day average (the 50 sessions before today). Market filter: SPY above its 200-day SMA.

Stop: the tighter of 8 % below the entry and just under the base low (Minervini's "never more
than 8 %"). Exits: stop hit (resting stop, handled by the ledger), close below the 50-day SMA,
trim half once the close is 20 % or more above the entry. At most 6 positions.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date

from homehub_trading.data.calendar import add_trading_days
from homehub_trading.signals.indicators import Indicators, change, need
from homehub_trading.signals.types import Action, Position, Signal


@dataclass(frozen=True)
class BreakoutParams:
    rs_min: float = 70.0
    base_min: int = 15
    base_max: int = 40
    base_range: float = 0.15
    volume_mult: float = 1.5
    max_stop: float = 0.08
    stop_buffer: float = 0.005  # stop sits 0.5 % under the base low
    trim_at: float = 0.20
    max_positions: int = 6
    near_high: float = 0.25
    above_low: float = 0.30


def rs_score(ind: Indicators, i: int) -> float | None:
    """IBD-style weighted 12-month performance (the 3-month part counts double)."""
    c = ind.s.close
    parts = [change(c, i, n) for n in (63, 126, 189, 252)]
    if any(p is None for p in parts):
        return None
    r3, r6, r9, r12 = (p or 0.0 for p in parts)
    return 0.4 * r3 + 0.2 * r6 + 0.2 * r9 + 0.2 * r12


def rs_ranks(scores: Mapping[str, float]) -> dict[str, float]:
    """Percentile rank 0..100 (100 = strongest) of each symbol's score."""
    ordered = sorted(scores, key=lambda s: (scores[s], s))
    n = len(ordered)
    if n == 1:
        return {ordered[0]: 100.0}
    return {s: 100.0 * k / (n - 1) for k, s in enumerate(ordered)}


def trend_template(ind: Indicators, i: int, p: BreakoutParams) -> list[str] | None:
    """Reasons it passes, or ``None`` if any rule fails (or history is short)."""
    s = ind.s
    close = s.close[i]
    got = need(
        ind.at(ind.sma(50), i),
        ind.at(ind.sma(150), i),
        ind.at(ind.sma(200), i),
        ind.at(ind.sma(200), i - 21),
        ind.at(ind.high(252), i),
        ind.at(ind.low(252), i),
    )
    if got is None:
        return None
    s50, s150, s200, s200_month, hi52, lo52 = got
    if not (close > s150 and close > s200 and s200 > s200_month and s50 > s150 > s200):
        return None
    if close < hi52 * (1 - p.near_high) or close < lo52 * (1 + p.above_low):
        return None
    return [
        f"trend: close > 50/150/200 SMA, 200 SMA rising, {(1 - close / hi52) * 100:.0f}% "
        f"off 52w high"
    ]


def find_base(ind: Indicators, i: int, p: BreakoutParams) -> tuple[float, float, int] | None:
    """(pivot, base low, length) of the longest 15-40 session base ending yesterday."""
    s = ind.s
    if i - p.base_min < 0:
        return None
    hi = lo = None
    best: tuple[float, float, int] | None = None
    for n in range(1, min(p.base_max, i) + 1):
        j = i - n
        hi = s.high[j] if hi is None else max(hi, s.high[j])
        lo = s.low[j] if lo is None else min(lo, s.low[j])
        if (hi - lo) / hi > p.base_range:
            break
        if n >= p.base_min:
            best = (hi, lo, n)
    return best


def breakout_entry(
    ind: Indicators, i: int, rs_rank: float | None, market_ok: bool, p: BreakoutParams
) -> Signal | None:
    """A BUY (size left at 0, the caller sizes it) or ``None``."""
    if not market_ok or rs_rank is None or rs_rank < p.rs_min:
        return None
    s = ind.s
    trend = trend_template(ind, i, p)
    if trend is None:
        return None
    base = find_base(ind, i, p)
    if base is None:
        return None
    pivot, base_low, length = base
    close = s.close[i]
    avg_vol = ind.at(ind.prior_avg_volume(50), i)
    if close <= pivot or not avg_vol or s.volume[i] < p.volume_mult * avg_vol:
        return None
    stop = max(close * (1 - p.max_stop), base_low * (1 - p.stop_buffer))
    if stop >= close:
        return None
    day = s.days[i]
    return Signal(
        "C",
        s.symbol,
        Action.BUY,
        close,
        day,
        add_trading_days(day, 3),
        stop=stop,
        target=close * (1 + p.trim_at),
        reason=(
            f"C breakout: pivot {pivot:.2f}, vol {s.volume[i] / avg_vol:.1f}x",
            f"base {length}d range {(pivot - base_low) / pivot * 100:.0f}%",
            f"RS {rs_rank:.0f}",
            *trend,
        ),
        setup="breakout",
        extra={"pivot": pivot, "base_low": base_low, "rs": rs_rank},
    )


def breakout_exit(ind: Indicators, i: int, pos: Position, p: BreakoutParams) -> Signal | None:
    """Close below the 50-day SMA → SELL; close +20 % over entry → TRIM half (once).

    The stop itself rests with the broker; the ledger fills it during the day.
    """
    s = ind.s
    close, day = s.close[i], s.days[i]
    s50 = ind.at(ind.sma(50), i)
    until = add_trading_days(day, 3)
    if s50 is not None and close < s50:
        return Signal(
            "C",
            s.symbol,
            Action.SELL,
            close,
            day,
            until,
            stop=pos.stop,
            size_eur=0.0,
            reason=(f"close {close:.2f} below 50-day SMA {s50:.2f}",),
            setup="breakout",
        )
    if not pos.trimmed and close >= pos.entry_price * (1 + p.trim_at):
        gain = (close / pos.entry_price - 1) * 100
        return Signal(
            "C",
            s.symbol,
            Action.TRIM,
            close,
            day,
            until,
            stop=pos.stop,
            fraction=0.5,
            reason=(f"+{gain:.0f}% since entry: take half off",),
            setup="breakout",
        )
    return None


def scan(
    inds: Mapping[str, Indicators],
    day: date,
    ranks: Mapping[str, float],
    market_ok: bool,
    held: Mapping[str, Position],
    p: BreakoutParams,
) -> list[Signal]:
    """All exits for held symbols, then the best new entries for the free slots (by RS)."""
    out: list[Signal] = []
    for sym, pos in sorted(held.items()):
        ind = inds.get(sym)
        i = ind.s.index_of(day) if ind else None
        if ind is not None and i is not None:
            sig = breakout_exit(ind, i, pos, p)
            if sig is not None:
                out.append(sig)
    selling = {s.symbol for s in out if s.action == Action.SELL}
    free = p.max_positions - (len(held) - len(selling))
    entries = []
    for sym in sorted(inds):
        if sym in held:
            continue
        ind = inds[sym]
        i = ind.s.index_of(day)
        if i is None:
            continue
        sig = breakout_entry(ind, i, ranks.get(sym), market_ok, p)
        if sig is not None:
            entries.append(sig)
    entries.sort(key=lambda s: (-s.extra.get("rs", 0.0), s.symbol))
    return out + entries[: max(0, free)]
