"""Sleeve B: quality compounders, rebalanced quarterly (last trading day of the quarter).

Four criteria on point-in-time fundamentals (only filings made on or before the decision day):

1. ROIC > 15 %: EBIT x (1 - 21 % tax) / (debt + equity - cash). Invested capital <= 0 with a
   positive EBIT (big buybacks, e.g. negative equity) counts as a pass.
2. Net debt / EBITDA < 2 (net cash passes; EBITDA <= 0 fails).
3. 5-year revenue growth > 5 % a year (latest fiscal year vs. the one ~5 years before).
4. Positive free cash flow (operating cash flow - capex) in each of the last 5 fiscal years.

Ranking: criteria passed (more is better), then the average percentile of ROIC, revenue growth,
FCF margin and low leverage. Buy: walking down the top 40, every name that passes all four and
has an FCF yield (FCF / market cap) of at least 3 %, until 15 positions, equal weight. Sell: out
of the top 40, or failing 2 or more criteria. No stop-loss trading: a 30 % drop below the entry
only raises a REVIEW alert, once per position.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, timedelta

from homehub_trading.data.calendar import add_trading_days
from homehub_trading.data.fundamentals import FundamentalsView
from homehub_trading.signals.types import Action, Position, Signal

TAX_RATE = 0.21
MAX_STALE = timedelta(days=550)  # latest fiscal year must have ended within ~18 months


@dataclass(frozen=True)
class QualityParams:
    roic_min: float = 0.15
    leverage_max: float = 2.0
    growth_min: float = 0.05
    fcf_years: int = 5
    fcf_yield_min: float = 0.03
    positions: int = 15
    hold_rank: int = 40
    sell_fails: int = 2
    review_drop: float = 0.30


@dataclass(frozen=True)
class QualityMetrics:
    symbol: str
    roic: float | None
    leverage: float | None  # net debt / EBITDA
    growth: float | None  # revenue CAGR over ~5 years
    fcf_ok: bool
    fcf_margin: float | None
    fcf_yield: float | None
    passed: int
    checks: tuple[str, ...]


def _cagr(years: tuple[float, ...] | list[float], span: float) -> float | None:
    first, last = years[0], years[-1]
    if first <= 0 or last <= 0 or span <= 0:
        return None
    return float((last / first) ** (1.0 / span) - 1.0)


def quality_metrics(
    view: FundamentalsView, price: float | None, p: QualityParams
) -> QualityMetrics | None:
    fy = view.latest
    if fy is None or view.asof - fy.end > MAX_STALE:
        return None
    b = view.balance
    ebit = fy.operating_income
    debt_known = b is not None and b.total_debt is not None
    debt = (b.total_debt if b else None) or 0.0  # unknown debt fails the leverage test below
    cash = (b.cash if b else None) or 0.0
    equity = b.equity if b else None
    roic: float | None = None
    if ebit is not None and equity is not None:
        invested = debt + equity - cash
        roic = ebit * (1 - TAX_RATE) / invested if invested > 0 else (1.0 if ebit > 0 else None)
    ebitda = fy.ebitda
    leverage: float | None = None
    if ebitda is not None and debt_known:
        leverage = (debt - cash) / ebitda if ebitda > 0 else float("inf")
    growth: float | None = None
    target = fy.end - timedelta(days=5 * 365)
    old = [y for y in view.years if abs((y.end - target).days) <= 60 and y.revenue]
    if old and fy.revenue:
        span = (fy.end - old[0].end).days / 365.25
        growth = _cagr([old[0].revenue or 0.0, fy.revenue], span)
    last = view.years[-p.fcf_years :]
    fcfs = [y.fcf for y in last]
    fcf_ok = len(last) == p.fcf_years and all(f is not None and f > 0 for f in fcfs)
    fcf = fy.fcf
    margin = fcf / fy.revenue if fcf is not None and fy.revenue else None
    shares = b.shares if b else None
    fcf_yield = fcf / (price * shares) if fcf is not None and price and shares else None
    checks = []
    passed = 0
    for ok, label in (
        (roic is not None and roic > p.roic_min, "ROIC"),
        (leverage is not None and leverage < p.leverage_max, "net debt/EBITDA"),
        (growth is not None and growth > p.growth_min, "5y revenue growth"),
        (fcf_ok, f"FCF positive {p.fcf_years}/{p.fcf_years}y"),
    ):
        passed += ok
        checks.append(f"{label} {'ok' if ok else 'FAIL'}")
    return QualityMetrics(
        view.symbol, roic, leverage, growth, fcf_ok, margin, fcf_yield, passed, tuple(checks)
    )


def _percentiles(values: Mapping[str, float]) -> dict[str, float]:
    """0..1, higher value = higher percentile; ties share their average rank."""
    ordered = sorted(values.values())
    n = max(1, len(ordered) - 1)
    first: dict[float, int] = {}
    last: dict[float, int] = {}
    for k, v in enumerate(ordered):
        first.setdefault(v, k)
        last[v] = k
    return {s: (first[v] + last[v]) / 2 / n for s, v in values.items()}


def rank_quality(metrics: Mapping[str, QualityMetrics]) -> list[str]:
    """Symbols best first."""
    parts = [
        _percentiles({s: m.roic for s, m in metrics.items() if m.roic is not None}),
        _percentiles({s: m.growth for s, m in metrics.items() if m.growth is not None}),
        _percentiles({s: m.fcf_margin for s, m in metrics.items() if m.fcf_margin is not None}),
        # net cash counts as 0: more cash than debt is fine, it is not "more quality"
        _percentiles(
            {s: -max(m.leverage, 0.0) for s, m in metrics.items() if m.leverage is not None}
        ),
    ]
    score = {s: sum(p.get(s, 0.0) for p in parts) / len(parts) for s in metrics}
    return sorted(metrics, key=lambda s: (-metrics[s].passed, -score[s], s))


def quality_rebalance(
    day: date,
    views: Mapping[str, FundamentalsView],
    prices: Mapping[str, float],
    held: Mapping[str, Position],
    sleeve_equity_eur: float,
    p: QualityParams,
    valid_days: int = 5,
) -> list[Signal]:
    metrics = {
        s: m for s, v in views.items() if (m := quality_metrics(v, prices.get(s), p)) is not None
    }
    ranked = rank_quality(metrics)
    rank = {s: k + 1 for k, s in enumerate(ranked)}
    until = add_trading_days(day, valid_days)
    out: list[Signal] = []
    keep = 0
    for sym in sorted(held):
        m = metrics.get(sym)
        r = rank.get(sym)
        fails = 4 - m.passed if m else 0
        price = prices.get(sym, held[sym].last_price)
        if m is not None and r is not None and (r > p.hold_rank or fails >= p.sell_fails):
            why = f"rank {r} > {p.hold_rank}" if r > p.hold_rank else f"fails {fails} criteria"
            out.append(
                Signal(
                    "B",
                    sym,
                    Action.SELL,
                    price,
                    day,
                    until,
                    reason=(why, *m.checks),
                    setup="quality",
                )
            )
        else:
            keep += 1
    slots = p.positions - keep
    size = sleeve_equity_eur / p.positions
    for sym in ranked[: p.hold_rank]:
        if slots <= 0:
            break
        m = metrics[sym]
        if sym in held or m.passed < 4 or m.fcf_yield is None or m.fcf_yield < p.fcf_yield_min:
            continue
        if sym not in prices:
            continue
        out.append(
            Signal(
                "B",
                sym,
                Action.BUY,
                prices[sym],
                day,
                until,
                size_eur=size,
                reason=(
                    f"B quality: rank {rank[sym]}, ROIC {(m.roic or 0) * 100:.0f}%, "
                    f"FCF yield {m.fcf_yield * 100:.1f}%",
                    f"5y growth {(m.growth or 0) * 100:.0f}%/y, net debt/EBITDA "
                    f"{m.leverage if m.leverage is not None else 0:.1f}",
                ),
                setup="quality",
            )
        )
        slots -= 1
    return out


def quality_reviews(
    day: date, held: Mapping[str, Position], prices: Mapping[str, float], p: QualityParams
) -> list[Signal]:
    """REVIEW (not a trade) once a holding is 30 % below its entry."""
    out = []
    for sym, pos in sorted(held.items()):
        price = prices.get(sym)
        if price is None or pos.reviewed or price > pos.entry_price * (1 - p.review_drop):
            continue
        drop = (1 - price / pos.entry_price) * 100
        out.append(
            Signal(
                "B",
                sym,
                Action.REVIEW,
                price,
                day,
                add_trading_days(day, 5),
                reason=(f"-{drop:.0f}% since entry: review the thesis (no automatic sell)",),
                setup="quality",
            )
        )
    return out
