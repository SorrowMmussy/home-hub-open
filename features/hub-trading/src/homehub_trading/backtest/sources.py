"""Where backtest data comes from: index proxies, the bar cache (IBKR/CSV) or the synthetic market.

``proxy``: Kenneth French + FRED (see :mod:`homehub_trading.data.proxies`). Sleeve A runs rule
by rule on daily index proxies (SPY -> US market, VEU -> developed ex US, BIL -> T-bills,
AGG -> 7-year Treasury). The Opportunity Hunter's RSI(2) setup runs on the US market index (it
was first published on SPY). Sleeves B, C and C-alt need single stocks: on proxies they are only
approximated by academic factor portfolios (:func:`factor_curve`), gross of fund costs, with an
assumed yearly cost drag.

``cache``: the bar cache filled by ``collect daily`` (IBKR) plus EDGAR fundamentals: the real,
rule-by-rule backtest of every sleeve. Today's S&P 500 list carries survivorship bias.
"""

import itertools
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date

from homehub_trading.backtest.engine import BacktestData
from homehub_trading.backtest.synthetic import synthetic_market
from homehub_trading.data.bars import BarSeries
from homehub_trading.data.cache import BarCache
from homehub_trading.data.fundamentals import Fundamentals
from homehub_trading.data.protocol import Instrument
from homehub_trading.data.proxies import ProxyData
from homehub_trading.data.universe import Universe
from homehub_trading.signals.dual_momentum import DualMomentumParams

PROXY_A = DualMomentumParams(us="US_MKT", ex_us="EXUS_MKT", tbills="TBILL", bonds="BOND7")
SURVIVORSHIP = (
    "survivorship bias: the universe is today's S&P 500 list, so it leaves out companies that "
    "fell out of the index or went bust; real results would have been worse"
)
PROXY_NOTE = (
    "index proxies (Kenneth French library, FRED): no ETF fees, no tracking error, no bid/ask; "
    "fills at the next close because the proxies have no opens"
)


def _ucits(symbol: str) -> Instrument:
    return Instrument(symbol, exchange="LSEETF", sec_type="ETF")


def proxy_sleeve_a(proxies: ProxyData) -> BacktestData:
    series = {s: proxies.series(s) for s in ("US_MKT", "EXUS_MKT", "TBILL", "BOND7")}
    return BacktestData(
        series=series,
        stocks=[],
        calendar="US_MKT",
        benchmark="US_MKT",
        market="US_MKT",
        label="PROXY",
        warnings=[PROXY_NOTE],
        instrument=_ucits,
        fractional_all=True,
    )


def proxy_hunter(proxies: ProxyData) -> BacktestData:
    us = proxies.series("US_MKT")
    return BacktestData(
        series={"US_MKT": us},
        stocks=["US_MKT"],
        calendar="US_MKT",
        benchmark="US_MKT",
        market="US_MKT",
        label="PROXY",
        warnings=[PROXY_NOTE, "setup 1 needs volume and setup 3 intraday data: only RSI(2) here"],
        instrument=lambda s: Instrument(s, sec_type="ETF"),
        fractional_all=True,
    )


@dataclass(frozen=True)
class FactorCurve:
    name: str
    proxy: str
    days: list[date]
    equity: list[float]
    note: str


def factor_curve(
    proxies: ProxyData,
    symbol: str,
    budget: float,
    start: date,
    end: date,
    yearly_cost: float,
    trend_filter: bool = False,
) -> FactorCurve:
    """Monthly equity of ``budget`` held in a factor portfolio, minus a yearly cost drag.

    ``trend_filter``: hold T-bills in months that start with the US market below its 10-month
    average (sleeve C's market filter, monthly).
    """
    s = proxies.series(symbol)
    mkt = proxies.series("US_MKT_M")
    tb = proxies.series("TBILL")
    days = [d for d in s.days if start <= d <= end]
    eq, level = [budget], budget
    for prev, d in itertools.pairwise(days):
        r = s.close[s.index_upto(d)] / s.close[s.index_upto(prev)] - 1
        if trend_filter:
            i = mkt.index_upto(prev)
            avg = sum(mkt.close[i - 9 : i + 1]) / 10 if i >= 9 else None
            if avg is not None and mkt.close[i] < avg:
                r = tb.close[tb.index_upto(d)] / tb.close[tb.index_upto(prev)] - 1
        level *= (1 + r) * (1 - yearly_cost / 12)
        eq.append(level)
    note = f"{yearly_cost * 100:.1f}%/y assumed costs" + (", market filter" if trend_filter else "")
    return FactorCurve(symbol, symbol, days, eq, note)


def synthetic_data(
    seed: int = 7, n_stocks: int = 40, end: date = date(2016, 12, 30)
) -> BacktestData:
    series, funds, sectors = synthetic_market(seed, n_stocks=n_stocks, end=end)
    stocks = sorted(s for s in series if s.startswith("S"))
    return BacktestData(
        series=series,
        stocks=stocks,
        calendar="SPY",
        benchmark="SPY",
        market="SPY",
        fundamentals=funds,
        sectors=sectors,
        label="SYNTHETIC",
    )


def cache_data(
    cache: BarCache,
    source: str,
    universe: Universe,
    fundamentals: dict[str, Fundamentals],
    start: date,
    end: date,
    instrument: Callable[[str], Instrument],
) -> BacktestData:
    symbols = sorted(set(universe.stocks) | set(universe.etfs()) | {universe.config.benchmark})
    series = {}
    for sym in symbols:
        bars = cache.load(source, sym, start, end)
        if bars:
            series[sym] = BarSeries(sym, bars)
    bench = universe.config.benchmark
    sectors = {m.symbol: m.sector for m in universe.members}
    return BacktestData(
        series=series,
        stocks=[s for s in universe.stocks if s in series],
        calendar=bench,
        benchmark=bench,
        market=universe.config.market_filter,
        fundamentals=fundamentals,
        sectors=sectors,
        label=source.upper(),
        warnings=[SURVIVORSHIP],
        instrument=instrument,
    )
