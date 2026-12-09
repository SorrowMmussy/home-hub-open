"""Run one sleeve day by day through the same desk, ledger and risk layer as the live run.

No lookahead: on day D the engines see bars up to D's close (and filings made by D); their
orders fill at D+1's open plus slippage and costs; resting stops fill inside D+1's range.

Kill switch: live, a paused sleeve waits for the owner's ``risk reset``. A backtest cannot wait,
so by default it resets the switch after ``reset_after`` sessions (the owner's review) and
counts every halt. ``strict=True`` also runs the sleeve without resets (flat after the first
halt) and reports that number next to it.

Sizing in a backtest: the trading sleeves (C, OH) size off the configured capital, re-based
once a year to the sleeve's equity (like an owner updating the capital setting each January),
never within a year.
"""

import math
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import date
from typing import Any

from homehub_trading.backtest.metrics import (
    CurveStats,
    TradeStats,
    curve_stats,
    split_index,
    top_days_share,
    trade_stats,
)
from homehub_trading.data.bars import BarSeries, DailyBar
from homehub_trading.data.fundamentals import Fundamentals
from homehub_trading.data.protocol import Instrument
from homehub_trading.desk import Desk, Params
from homehub_trading.ledger import Ledger, Trade
from homehub_trading.risk import RiskLimits
from homehub_trading.settings import SignalsSettings
from homehub_trading.signals.types import SLEEVE_NAMES, Sleeve
from homehub_trading.sleeves import Context, signals_for

MIN_TRADES = 100
MIN_YEARS = 2.0


@dataclass
class BacktestData:
    series: dict[str, BarSeries]
    stocks: list[str]
    calendar: str  # the symbol whose sessions drive the loop
    benchmark: str
    market: str = "SPY"
    fundamentals: dict[str, Fundamentals] = field(default_factory=dict)
    sectors: dict[str, str] = field(default_factory=dict)
    label: str = ""  # IBKR, PROXY, SYNTHETIC, CSV
    warnings: list[str] = field(default_factory=list)
    instrument: Callable[[str], Instrument] = Instrument
    fractional_all: bool = False


@dataclass
class Period:
    stats: CurveStats | None
    bench: CurveStats | None


@dataclass
class SleeveRun:
    sleeve: Sleeve
    label: str
    days: list[date]
    equity: list[float]
    bench: list[float]
    trades: list[Trade]
    blocked: Counter[str]
    halts: list[date]
    warnings: list[str]
    full: Period
    is_: Period
    oos: Period
    trade_stats: TradeStats
    exposure: float
    strict_cagr: float | None = None
    params: dict[str, Any] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    @property
    def name(self) -> str:
        return SLEEVE_NAMES[self.sleeve]


def _bars(series: Mapping[str, BarSeries], symbols: set[str], day: date) -> dict[str, DailyBar]:
    out = {}
    for sym in symbols:
        s = series.get(sym)
        if s is not None and (i := s.index_of(day)) is not None:
            out[sym] = s.bar(i)
    return out


def run_sleeve(
    data: BacktestData,
    sleeve: Sleeve,
    settings: SignalsSettings,
    params: Params,
    start: date,
    end: date,
    fx: float = 1.10,
    reset_after: int | None = 20,
    oos_share: float = 0.3,
    strict: bool = False,
    trade_symbol: Callable[[str], str] = lambda s: s,
) -> SleeveRun:
    cal = data.series[data.calendar]
    days = [d for d in cal.days if start <= d <= end]
    budget = settings.budget(sleeve)
    ledger = Ledger(
        {sleeve: budget},
        settings.costs,
        data.instrument,
        kill_drawdown=settings.kill_for(sleeve),
        a_leverage=settings.a_leverage,
        fractional_all=data.fractional_all,
    )
    limits = RiskLimits.from_settings(settings)
    desk = Desk(ledger, limits)
    ctx = Context(
        series=data.series,
        stocks=data.stocks,
        params=params,
        market=data.market,
        fundamentals=data.fundamentals,
        sectors=data.sectors,
        trade_symbol=trade_symbol,
    )
    book = ledger.books[sleeve]
    equity: list[float] = []
    invested_days = 0
    halts: list[date] = []
    paused_sessions = 0
    year = None
    for day in days:
        if day.year != year:  # yearly re-base of the trading sleeves' sizing capital
            year = day.year
            scale = max(book.equity_eur, 1.0) / budget
            desk.limits = RiskLimits.from_settings(settings, settings.capital_eur * scale)
        symbols = set(book.positions) | {o.symbol for o in ledger.pending}
        desk.run_bars(day, _bars(data.series, symbols, day), fx)
        if book.paused:
            if book.paused_since == day:
                halts.append(day)
                paused_sessions = 0
            paused_sessions += 1
            if reset_after is not None and paused_sessions > reset_after:
                ledger.reset(sleeve)
        desk.apply(day, signals_for(sleeve, day, ctx, ledger))
        equity.append(book.equity_eur)
        invested_days += 1 if book.positions else 0
    bench_s = data.series[data.benchmark]
    bench: list[float] = []
    base: float | None = None
    for day in days:
        i = bench_s.index_upto(day)
        px = bench_s.close[i] if i >= 0 else math.nan
        if base is None and i >= 0:
            base = px
        bench.append(budget * px / base if base else budget)
    k = split_index(days, oos_share)

    def period(a: int, b: int) -> Period:
        return Period(curve_stats(days[a:b], equity[a:b]), curve_stats(days[a:b], bench[a:b]))

    run = SleeveRun(
        sleeve=sleeve,
        label=data.label,
        days=days,
        equity=equity,
        bench=bench,
        trades=list(ledger.trades),
        blocked=Counter(b["rule"] for b in ledger.blocked),
        halts=halts,
        warnings=list(data.warnings),
        full=period(0, len(days)),
        is_=period(0, k + 1),
        oos=period(k, len(days)),
        trade_stats=trade_stats(ledger.trades),
        exposure=invested_days / len(days) if days else 0.0,
        params=_params_of(sleeve, params, settings),
    )
    if strict and halts:
        strict_run = run_sleeve(
            data, sleeve, settings, params, start, end, fx, None, oos_share, False, trade_symbol
        )
        run.strict_cagr = strict_run.full.stats.cagr if strict_run.full.stats else None
    run.warnings += honest_warnings(run)
    return run


def _params_of(sleeve: Sleeve, params: Params, settings: SignalsSettings) -> dict[str, Any]:
    p: object = {
        "A": params.a,
        "B": params.b,
        "C": params.c,
        "C_ALT": params.c_alt,
        "OH": params.oh,
    }[sleeve]
    out = {k: v for k, v in vars(p).items() if not k.startswith("_")}
    out["budget_eur"] = round(settings.budget(sleeve), 2)
    out["slippage"] = settings.costs.slippage
    out["kill_drawdown"] = settings.kill_for(sleeve)
    return {k: (sorted(v) if isinstance(v, frozenset | set) else v) for k, v in out.items()}


def honest_warnings(run: SleeveRun) -> list[str]:
    w: list[str] = []
    st = run.full.stats
    if run.label == "SYNTHETIC":
        w.append(
            "SYNTHETIC data: these numbers only show the machinery works, nothing about markets"
        )
    n = run.trade_stats.trades
    if n < MIN_TRADES:
        w.append(f"only {n} closed trades (< {MIN_TRADES}): too few to trust the trade statistics")
    if st is None or st.years < MIN_YEARS:
        w.append("less than 2 years of data")
    a, b = run.is_.stats, run.oos.stats
    if a and b and (b.cagr < a.cagr - 0.05 or (a.sharpe > 0 and b.sharpe < 0.5 * a.sharpe)):
        w.append(
            f"out-of-sample much worse than in-sample (CAGR {b.cagr * 100:.1f}% vs "
            f"{a.cagr * 100:.1f}%, Sharpe {b.sharpe:.2f} vs {a.sharpe:.2f})"
        )
    share = top_days_share(run.days, run.equity)
    if share is not None and share > 0.5:
        w.append(f"the best 5 days made {share * 100:.0f}% of the profit: results hang on few days")
    if run.halts:
        first = ", ".join(d.isoformat() for d in run.halts[:4])
        more = f" and {len(run.halts) - 4} more" if len(run.halts) > 4 else ""
        w.append(f"kill switch fired {len(run.halts)}x ({first}{more}); reset after review")
    if run.blocked:
        w.append("blocked by risk rules: " + ", ".join(f"{k} {v}" for k, v in run.blocked.items()))
    return w


def with_slippage(settings: SignalsSettings, slippage: float) -> SignalsSettings:
    return replace(settings, costs=replace(settings.costs, slippage=slippage))
