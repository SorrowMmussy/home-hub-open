"""Sleeve C-alt: Greenblatt's Magic Formula, rebalanced yearly (last trading day of the year).

Universe: market cap above $2B, without Financials and Utilities (GICS sector). Earnings yield =
EBIT / enterprise value (market cap + debt - cash). Return on capital = EBIT / (net working
capital + net PP&E); without a classified balance sheet it falls back to debt + equity - cash.
Each ranked best-first; the 20 lowest rank sums are held, equal weight, for a year.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date

from homehub_trading.data.calendar import add_trading_days
from homehub_trading.data.fundamentals import FundamentalsView
from homehub_trading.signals.quality import MAX_STALE
from homehub_trading.signals.types import Action, Position, Signal


@dataclass(frozen=True)
class MagicParams:
    positions: int = 20
    min_market_cap: float = 2e9
    exclude_sectors: frozenset[str] = frozenset({"Financials", "Utilities"})


@dataclass(frozen=True)
class MagicMetrics:
    symbol: str
    earnings_yield: float
    roc: float
    market_cap: float


def magic_metrics(
    view: FundamentalsView, price: float | None, p: MagicParams
) -> MagicMetrics | None:
    fy, b = view.latest, view.balance
    if fy is None or b is None or price is None or view.asof - fy.end > MAX_STALE:
        return None
    ebit, shares = fy.operating_income, b.shares
    if ebit is None or not shares or ebit <= 0:
        return None
    cap = price * shares
    if cap < p.min_market_cap:
        return None
    if b.total_debt is None:  # unknown debt: the enterprise value would be wrong
        return None
    debt, cash = b.total_debt, b.cash or 0.0
    ev = cap + debt - cash
    if ev <= 0:
        return None
    capital: float | None = None
    if b.current_assets is not None and b.current_liabilities is not None and b.ppe_net:
        capital = max(0.0, b.current_assets - cash - b.current_liabilities) + b.ppe_net
    if not capital and b.equity is not None:
        capital = debt + b.equity - cash
    if not capital or capital <= 0:
        return None
    return MagicMetrics(view.symbol, ebit / ev, ebit / capital, cap)


def rank_magic(metrics: Mapping[str, MagicMetrics]) -> list[str]:
    by_ey = sorted(metrics, key=lambda s: (-metrics[s].earnings_yield, s))
    by_roc = sorted(metrics, key=lambda s: (-metrics[s].roc, s))
    total = {s: by_ey.index(s) + by_roc.index(s) for s in metrics}
    return sorted(metrics, key=lambda s: (total[s], s))


def magic_rebalance(
    day: date,
    views: Mapping[str, FundamentalsView],
    prices: Mapping[str, float],
    sectors: Mapping[str, str],
    held: Mapping[str, Position],
    sleeve_equity_eur: float,
    p: MagicParams,
    valid_days: int = 5,
) -> list[Signal]:
    metrics = {
        s: m
        for s, v in views.items()
        if sectors.get(s, "") not in p.exclude_sectors
        and (m := magic_metrics(v, prices.get(s), p)) is not None
    }
    top = rank_magic(metrics)[: p.positions]
    until = add_trading_days(day, valid_days)
    out: list[Signal] = []
    for sym in sorted(held):
        if sym not in top:
            price = prices.get(sym, held[sym].last_price)
            out.append(
                Signal(
                    "C_ALT",
                    sym,
                    Action.SELL,
                    price,
                    day,
                    until,
                    reason=("yearly rebalance: no longer in the top 20",),
                    setup="magic",
                )
            )
    slots = p.positions - sum(1 for s in held if s in top)
    size = sleeve_equity_eur / p.positions
    for k, sym in enumerate(top):
        if sym in held or slots <= 0:
            continue
        m = metrics[sym]
        out.append(
            Signal(
                "C_ALT",
                sym,
                Action.BUY,
                prices[sym],
                day,
                until,
                size_eur=size,
                reason=(
                    f"C-alt magic formula: #{k + 1}, earnings yield "
                    f"{m.earnings_yield * 100:.1f}%, ROC {m.roc * 100:.0f}%",
                ),
                setup="magic",
            )
        )
        slots -= 1
    return out
