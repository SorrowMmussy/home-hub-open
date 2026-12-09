"""Backtest metrics, IS/OOS split, honest warnings, suites and the combined curve."""

from datetime import date, timedelta

import pytest

from homehub_trading.backtest.engine import honest_warnings, run_sleeve, with_slippage
from homehub_trading.backtest.metrics import curve_stats, split_index, top_days_share, trade_stats
from homehub_trading.backtest.runner import combine, rule_suite, suite_markdown
from homehub_trading.backtest.sources import synthetic_data
from homehub_trading.desk import Params
from homehub_trading.ledger import Trade
from homehub_trading.settings import SignalsSettings

S = SignalsSettings()


def test_curve_stats_cagr_drawdown_and_years() -> None:
    days = [date(2020, 1, 1) + timedelta(days=k) for k in range(367)]
    eq = [100.0 + k * 100.0 / 366 for k in range(367)]
    eq[100] = 50.0  # a dip
    st = curve_stats(days, eq)
    assert st is not None
    assert st.cagr == pytest.approx(1.0, rel=0.01)
    assert st.max_dd == pytest.approx(1 - 50.0 / eq[99], rel=1e-6)
    assert st.worst_year is not None and st.total_return == pytest.approx(1.0)


def test_trade_stats_and_split() -> None:
    d = date(2020, 1, 1)
    trades = [
        Trade(d, "C", "X", "SELL", 1, 1, 0.35, 1, pnl_eur=50, r=2.0),
        Trade(d, "C", "Y", "STOP", 1, 1, 0.35, 1, pnl_eur=-25, r=-1.0),
        Trade(d, "C", "Z", "BUY", 1, 1, 0.35, 1),
    ]
    ts = trade_stats(trades)
    assert ts.trades == 2 and ts.win_rate == 0.5 and ts.profit_factor == 2.0
    assert ts.avg_r == 0.5 and ts.worst_r == -1.0 and ts.fees_eur == pytest.approx(1.05)
    days = [date(2020, 1, 1) + timedelta(days=k) for k in range(101)]
    assert split_index(days, 0.3) == 70
    assert top_days_share(days[:3], [100.0, 150.0, 110.0]) == pytest.approx(5.0)


def test_synthetic_run_warns_and_keeps_worst_loss_near_one_r() -> None:
    data = synthetic_data(seed=5, n_stocks=15, end=date(2010, 12, 31))
    run = run_sleeve(data, "C", S, Params(), date(2007, 1, 2), date(2010, 12, 31))
    assert any("SYNTHETIC" in w for w in run.warnings)
    assert run.trade_stats.trades > 0
    # a stop can gap, but on this data no loss is far beyond 1R plus costs
    assert run.trade_stats.worst_r is not None and run.trade_stats.worst_r > -1.6
    assert honest_warnings(run)[0].startswith("SYNTHETIC")


def test_more_slippage_never_helps() -> None:
    data = synthetic_data(seed=5, n_stocks=10, end=date(2010, 12, 31))
    a = run_sleeve(
        data, "OH", with_slippage(S, 0.0), Params(), date(2007, 1, 2), date(2010, 12, 31)
    )
    b = run_sleeve(
        data, "OH", with_slippage(S, 0.002), Params(), date(2007, 1, 2), date(2010, 12, 31)
    )
    assert a.equity[-1] > b.equity[-1]


def test_suite_markdown_has_one_table_per_sleeve_and_a_combination() -> None:
    data = synthetic_data(seed=5, n_stocks=10, end=date(2010, 12, 31))
    suite = rule_suite(data, S, ("A", "C", "OH"), date(2007, 1, 2), date(2010, 12, 31), "t")
    md = suite_markdown(suite)
    for name in ("A dual momentum", "C breakout", "Opportunity Hunter", "Combined", "SPY buy"):
        assert name in md
    assert "out-of-sample (last 30%)" in md


def test_combine_sums_sleeves_on_common_month_ends() -> None:
    d = [date(2020, 1, 31), date(2020, 2, 28), date(2020, 3, 31)]
    row = combine("x", [(d, [1.0, 2.0, 3.0]), (d[1:], [10.0, 20.0])])
    assert row.equity == [12.0, 23.0]
