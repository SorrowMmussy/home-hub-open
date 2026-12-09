"""Which engine runs when, and with which inputs. Pure: shared by the live run and backtests.

Schedules (New York trading calendar): A on the last trading day of each month, B of each
quarter, C-alt of each year; C and the Opportunity Hunter every day. All after the close.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date

from homehub_trading.data.bars import BarSeries
from homehub_trading.data.calendar import (
    is_last_trading_day_of_month,
    is_last_trading_day_of_quarter,
    is_last_trading_day_of_year,
)
from homehub_trading.data.fundamentals import Fundamentals, FundamentalsView
from homehub_trading.desk import Params
from homehub_trading.ledger import Ledger
from homehub_trading.signals.breakout import rs_ranks, rs_score, scan
from homehub_trading.signals.dual_momentum import dual_momentum
from homehub_trading.signals.hunter import hunter_daily, hunter_manage
from homehub_trading.signals.indicators import Indicators
from homehub_trading.signals.magic import magic_rebalance
from homehub_trading.signals.quality import quality_rebalance, quality_reviews
from homehub_trading.signals.types import Signal, Sleeve


def due(sleeve: Sleeve, day: date) -> bool:
    if sleeve == "A":
        return is_last_trading_day_of_month(day)
    if sleeve == "B":
        return is_last_trading_day_of_quarter(day)
    if sleeve == "C_ALT":
        return is_last_trading_day_of_year(day)
    return True


@dataclass
class Context:
    """Everything the engines may read on a decision day (bars up to that day, filings by then)."""

    series: Mapping[str, BarSeries]
    stocks: list[str]  # the scanned universe (sleeves B, C, C-alt, OH)
    params: Params
    market: str = "SPY"
    fundamentals: Mapping[str, Fundamentals] = field(default_factory=dict)
    sectors: Mapping[str, str] = field(default_factory=dict)
    trade_symbol: Callable[[str], str] = lambda s: s
    watchlist: Callable[[date], list[str]] | None = None  # OH symbols (default: all stocks)
    _inds: dict[str, Indicators] = field(default_factory=dict)
    _rs: dict[str, list[float | None]] = field(default_factory=dict)

    def ind(self, symbol: str) -> Indicators | None:
        if symbol not in self._inds:
            s = self.series.get(symbol)
            if s is None:
                return None
            self._inds[symbol] = Indicators(s)
        return self._inds[symbol]

    def inds(self, symbols: list[str]) -> dict[str, Indicators]:
        return {s: i for s in symbols if (i := self.ind(s)) is not None}

    def prices(self, day: date, symbols: list[str]) -> dict[str, float]:
        out = {}
        for sym in symbols:
            s = self.series.get(sym)
            if s is not None and (i := s.index_of(day)) is not None:
                out[sym] = s.close[i]
        return out

    def market_ok(self, day: date) -> bool:
        ind = self.ind(self.market)
        if ind is None:
            return False
        i = ind.s.index_of(day)
        avg = ind.at(ind.sma(200), i) if i is not None else None
        return i is not None and avg is not None and ind.s.close[i] > avg

    def rs(self, day: date) -> dict[str, float]:
        scores: dict[str, float] = {}
        for sym in self.stocks:
            ind = self.ind(sym)
            if ind is None:
                continue
            line = self._rs.get(sym)
            if line is None:
                line = self._rs[sym] = [rs_score(ind, i) for i in range(len(ind.s))]
            i = ind.s.index_of(day)
            v = line[i] if i is not None else None
            if v is not None:
                scores[sym] = v
        return rs_ranks(scores) if scores else {}

    def views(self, day: date) -> dict[str, FundamentalsView]:
        return {s: f.asof(day) for s, f in self.fundamentals.items() if s in self.stocks}


def signals_for(
    sleeve: Sleeve, day: date, ctx: Context, ledger: Ledger, force: bool = False
) -> list[Signal]:
    """The engine's proposals for ``day`` (after its close). Empty when the sleeve is not due
    (``force`` runs a monthly/quarterly/yearly sleeve anyway)."""
    book = ledger.books.get(sleeve)
    if book is None:
        return []
    held = dict(book.positions)
    p = ctx.params
    if sleeve == "A":
        if not (force or due("A", day)):
            return []
        current = next((pos.signal_symbol or s for s, pos in held.items()), None)
        return dual_momentum(ctx.series, day, current, book.equity_eur, p.a, ctx.trade_symbol)
    if sleeve == "B":
        prices = ctx.prices(day, sorted(set(ctx.stocks) | set(held)))
        out = quality_reviews(day, held, prices, p.b)
        if force or due("B", day):
            out += quality_rebalance(day, ctx.views(day), prices, held, book.equity_eur, p.b)
        return out
    if sleeve == "C_ALT":
        if not (force or due("C_ALT", day)):
            return []
        prices = ctx.prices(day, sorted(set(ctx.stocks) | set(held)))
        return magic_rebalance(
            day, ctx.views(day), prices, ctx.sectors, held, book.equity_eur, p.c_alt
        )
    if sleeve == "C":
        inds = ctx.inds(sorted(set(ctx.stocks) | set(held)))
        return scan(inds, day, ctx.rs(day), ctx.market_ok(day), held, p.c)
    # Opportunity Hunter: manage open trades, then new daily setups on the watchlist
    out = []
    for sym, pos in sorted(held.items()):
        ind = ctx.ind(sym)
        i = ind.s.index_of(day) if ind else None
        if ind is not None and i is not None and (sig := hunter_manage(ind, i, pos, p.oh)):
            out.append(sig)
    names = ctx.watchlist(day) if ctx.watchlist else ctx.stocks
    for sym in names:
        if sym in held:
            continue
        ind = ctx.ind(sym)
        i = ind.s.index_of(day) if ind else None
        if ind is not None and i is not None:
            out += hunter_daily(ind, i, p.oh)
    return out
