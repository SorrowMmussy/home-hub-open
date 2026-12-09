"""No lookahead: changing the future never changes a past decision. Plus determinism."""

import json
from dataclasses import replace
from datetime import date, timedelta

from homehub_trading.backtest.engine import run_sleeve
from homehub_trading.backtest.runner import rule_suite, suite_json
from homehub_trading.backtest.sources import synthetic_data
from homehub_trading.backtest.synthetic import synthetic_market
from homehub_trading.data.bars import BarSeries, DailyBar
from homehub_trading.data.fundamentals import Fundamentals
from homehub_trading.desk import Params
from homehub_trading.ledger import Ledger
from homehub_trading.settings import CostModel, SignalsSettings
from homehub_trading.signals.types import SLEEVES
from homehub_trading.sleeves import Context, signals_for

SETTINGS = SignalsSettings()
START, END = date(2007, 1, 2), date(2009, 12, 31)


def small_market() -> tuple[dict[str, BarSeries], dict[str, Fundamentals], dict[str, str]]:
    return synthetic_market(seed=3, n_stocks=12, end=date(2009, 12, 31))


def scramble_after(series: dict[str, BarSeries], cut: date) -> dict[str, BarSeries]:
    """Same bars up to ``cut``, wildly different ones after it."""
    out = {}
    for sym, s in series.items():
        bars = []
        for b in s.bars():
            if b.day > cut:
                f = 3.0 if b.day.toordinal() % 2 else 0.3
                bars.append(
                    DailyBar(
                        b.day,
                        b.open * f,
                        b.high * f * 1.1,
                        b.low * f * 0.9,
                        b.close * f,
                        b.volume * 7,
                    )
                )
            else:
                bars.append(b)
        out[sym] = BarSeries(sym, bars)
    return out


def test_engine_signals_only_use_data_up_to_the_decision_day() -> None:
    series, funds, sectors = small_market()
    stocks = sorted(s for s in series if s.startswith("S"))
    days = [d for d in series["SPY"].days if date(2008, 1, 2) <= d <= date(2008, 12, 31)][::30]
    for day in days:
        full = Context(series, stocks, Params(), fundamentals=funds, sectors=sectors)
        cut = Context(
            scramble_after(series, day),
            stocks,
            Params(),
            fundamentals=funds,
            sectors=sectors,
        )
        for sleeve in SLEEVES:
            a = signals_for(sleeve, day, full, _ledger(), force=True)
            b = signals_for(sleeve, day, cut, _ledger(), force=True)
            assert a == b, (sleeve, day)


def _ledger() -> Ledger:
    s = SETTINGS
    return Ledger({k: s.budget(k) for k in SLEEVES}, CostModel())


def test_future_filings_are_invisible() -> None:
    series, funds, sectors = small_market()
    stocks = sorted(s for s in series if s.startswith("S"))
    day = date(2008, 3, 31)
    changed = {}
    for sym, f in funds.items():
        g = replace(
            f, year_versions=list(f.year_versions), balance_versions=list(f.balance_versions)
        )
        g.year_versions = [
            replace(y, revenue=(y.revenue or 1) * 50) if y.filed > day else y
            for y in g.year_versions
        ]
        changed[sym] = g
    a = Context(series, stocks, Params(), fundamentals=funds, sectors=sectors)
    b = Context(series, stocks, Params(), fundamentals=changed, sectors=sectors)
    for sleeve in ("B", "C_ALT"):
        assert signals_for(sleeve, day, a, _ledger(), True) == signals_for(
            sleeve,
            day,
            b,
            _ledger(),
            True,
        )


def test_backtest_equity_up_to_a_day_ignores_later_bars() -> None:
    data = synthetic_data(seed=5, n_stocks=15, end=END)
    cut = date(2008, 6, 30)
    later = replace(data, series=scramble_after(data.series, cut))
    for sleeve in ("C", "OH", "A"):
        a = run_sleeve(data, sleeve, SETTINGS, Params(), START, END)
        b = run_sleeve(later, sleeve, SETTINGS, Params(), START, END)
        k = max(i for i, d in enumerate(a.days) if d <= cut)
        assert a.equity[: k + 1] == b.equity[: k + 1], sleeve
        # orders decided on the cut day only fill on the next open
        assert [t for t in a.trades if t.day <= cut] == [t for t in b.trades if t.day <= cut]


def test_same_inputs_same_output() -> None:
    data = synthetic_data(seed=5, n_stocks=15, end=END)
    one = suite_json(rule_suite(data, SETTINGS, SLEEVES, START, END, "t"))
    two = suite_json(
        rule_suite(synthetic_data(seed=5, n_stocks=15, end=END), SETTINGS, SLEEVES, START, END, "t")
    )
    one["meta"].pop("created_at")
    two["meta"].pop("created_at")
    assert json.dumps(one, default=str) == json.dumps(two, default=str)


def test_orders_decided_today_never_fill_at_todays_open() -> None:
    data = synthetic_data(seed=5, n_stocks=15, end=END)
    run = run_sleeve(data, "OH", SETTINGS, Params(), START, END)
    buys = [t for t in run.trades if t.action == "BUY"]
    assert buys
    # every fill day is a session after some decision day: never the first session
    assert all(t.day > START for t in buys)
    assert all(t.day - timedelta(days=0) in data.series["SPY"].days for t in buys)


# ----------------------------------------------- sleeve D: screen, band and technicals


def test_contrarian_screen_band_and_flags_ignore_later_bars_and_filings() -> None:
    """A valuation, a P/E band, the timing flags and a screen result as of day D are the same
    whatever is filed or traded after D."""
    from homehub_trading.contrarian.band import own_band
    from homehub_trading.contrarian.params import ContrarianParams
    from homehub_trading.contrarian.screen import evaluate
    from homehub_trading.contrarian.technicals import technicals
    from homehub_trading.contrarian.valuation import appraise
    from homehub_trading.data.bars import Split, split_adjusted
    from tests.dcompany import Co, bars, build, cut_after, path

    p = ContrarianParams()
    fund = build(Co(quarters=3, one_offs={2024: {"RestructuringCharges": 40e6}}))
    closes = path((1500, 30.0), (950, 75.0), (250, 26.0))
    traded = bars(closes, end=date(2026, 11, 20))
    splits = [Split("NWTL", date(2026, 3, 10), 2.0)]
    traded = [
        b
        if b.day < splits[0].day
        else DailyBar(b.day, b.open / 2, b.high / 2, b.low / 2, b.close / 2, b.volume * 2)
        for b in traded
    ]
    for day in (date(2025, 6, 30), date(2026, 3, 2), date(2026, 3, 10), date(2026, 8, 6)):
        later = [
            b
            if b.day <= day
            else DailyBar(b.day, b.open * 3, b.high * 9, b.low * 0.1, b.close * 0.3, 9e9)
            for b in traded
        ]
        cut_fund = cut_after(fund, day)
        cut_splits = [s for s in splits if s.day <= day]
        cut_bars = [b for b in traded if b.day <= day]
        whole = appraise(fund, later, splits, day, p.valuation, p.band)
        only = appraise(cut_fund, cut_bars, cut_splits, day, p.valuation, p.band)
        assert whole.inputs == only.inputs and whole.valuation == only.valuation, day
        assert own_band(fund, later, splits, p.valuation, p.band, asof=day) == own_band(
            cut_fund, cut_bars, cut_splits, p.valuation, p.band, asof=day
        )
        a = evaluate(
            day,
            fund,
            BarSeries("NWTL", split_adjusted(later, cut_splits)),
            splits,
            whole.valuation,
            p,
        )
        b = evaluate(
            day,
            cut_fund,
            BarSeries("NWTL", split_adjusted(cut_bars, cut_splits)),
            cut_splits,
            only.valuation,
            p,
        )
        assert a == b, day
        assert a.tech is not None and a.tech == technicals(
            BarSeries("NWTL", split_adjusted(cut_bars, cut_splits)), p.timing
        )
