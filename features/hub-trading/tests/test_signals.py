"""Each price-based signal rule on hand-built series: sleeve A, sleeve C, Opportunity Hunter."""

from dataclasses import replace
from datetime import timedelta

from homehub_trading.data.bars import BarSeries
from homehub_trading.signals.breakout import (
    BreakoutParams,
    breakout_entry,
    breakout_exit,
    find_base,
    rs_ranks,
    scan,
    trend_template,
)
from homehub_trading.signals.dual_momentum import DualMomentumParams, decide, dual_momentum
from homehub_trading.signals.hunter import (
    HunterParams,
    IntradayQuote,
    build_watchlist,
    hunter_daily,
    hunter_intraday,
    hunter_manage,
)
from homehub_trading.signals.indicators import Indicators, atr, rolling_max, rsi, shift, sma
from homehub_trading.signals.types import Action, Position
from tests.series import breakout_closes, growth, make_series, some

# ------------------------------------------------------------------ indicators


def test_indicators_are_causal_and_correct() -> None:
    v = [1.0, 2.0, 3.0, 4.0, 5.0]
    assert sma(v, 3) == [None, None, 2.0, 3.0, 4.0]
    assert rolling_max([3.0, 1.0, 2.0, 5.0, 4.0], 2) == [None, 3.0, 2.0, 5.0, 5.0]
    assert shift([None, 3.0, 2.0], 1) == [None, None, 3.0]
    r = rsi([10.0, 11.0, 12.0, 11.0, 10.0, 9.0], 2)
    assert r[2] == 100.0 and r[3] == 50.0 and r[-1] == 12.5  # Wilder smoothing
    a = atr([11.0, 12.0, 13.0], [9.0, 10.0, 11.0], [10.0, 11.0, 12.0], 2)
    assert a[1] == 2.0 and a[2] == 2.0


# --------------------------------------------------------------------- sleeve A

P = DualMomentumParams()


def _etfs(spy: float, veu: float, bil: float, n: int = 300) -> dict[str, BarSeries]:
    return {
        "SPY": make_series("SPY", growth(n, 100, spy)),
        "VEU": make_series("VEU", growth(n, 50, veu)),
        "BIL": make_series("BIL", growth(n, 90, bil)),
        "AGG": make_series("AGG", growth(n, 100, 0.03)),
    }


def test_dual_momentum_holds_the_stronger_equity_when_it_beats_tbills() -> None:
    bars = _etfs(0.20, 0.10, 0.02)
    day = bars["SPY"].days[-1]
    d = decide(bars, day, P)
    assert d is not None and d.target == "SPY"
    bars = _etfs(0.05, 0.15, 0.02)
    assert some(decide(bars, day, P)).target == "VEU"


def test_dual_momentum_goes_to_bonds_when_equity_loses_to_tbills() -> None:
    bars = _etfs(-0.10, -0.05, 0.02)
    day = bars["SPY"].days[-1]
    d = decide(bars, day, P)
    assert d is not None and d.target == "AGG" and "bonds" in d.why[-1]


def test_dual_momentum_trend_filter_needs_close_above_200_sma() -> None:
    up = growth(260, 100, 0.60)
    closes = up + [up[-1] * (1 - 0.2 * k / 40) for k in range(1, 41)]  # +19 % a year, below SMA
    bars = _etfs(0.0, -0.2, 0.0, n=300)
    bars["SPY"] = make_series("SPY", closes)
    day = bars["SPY"].days[-1]
    assert some(decide(bars, day, P)).target == "SPY"
    on = replace(P, trend_filter=True)
    assert some(decide(bars, day, on)).target == "AGG"


def test_dual_momentum_signals_switch_and_map_to_ucits() -> None:
    bars = _etfs(0.20, 0.10, 0.02)
    day = bars["SPY"].days[-1]
    trade = {"SPY": "CSPX", "VEU": "EXUS", "AGG": "AGGG", "BIL": "IB01"}.get
    sigs = dual_momentum(
        bars,
        day,
        "VEU",
        4200.0,
        replace(P, leverage=1.5),
        lambda s: trade(s) or s,
    )
    assert [(s.action, s.symbol, s.signal_symbol) for s in sigs] == [
        (Action.SELL, "EXUS", "VEU"),
        (Action.BUY, "CSPX", "SPY"),
    ]
    assert sigs[1].size_eur == 4200.0 * 1.5
    hold = dual_momentum(bars, day, "SPY", 4200.0, P)
    assert [s.action for s in hold] == [Action.HOLD]


def test_dual_momentum_needs_a_year_of_history() -> None:
    bars = _etfs(0.2, 0.1, 0.02, n=200)
    day = bars["SPY"].days[-1]
    assert dual_momentum(bars, day, None, 1000.0, P) == []


# --------------------------------------------------------------------- sleeve C

C = BreakoutParams()


def _breakout(volume_mult: float = 2.0) -> tuple[Indicators, int]:
    closes, volumes, i = breakout_closes()
    volumes[i] = 1_000_000.0 * volume_mult
    return Indicators(make_series("NVDA", closes, volumes)), i


def test_breakout_buys_above_pivot_on_volume_with_minervini_stop() -> None:
    ind, i = _breakout()
    assert trend_template(ind, i, C) is not None
    pivot, base_low, length = some(find_base(ind, i, C))
    assert 15 <= length <= 40 and (pivot - base_low) / pivot <= 0.15
    sig = breakout_entry(ind, i, rs_rank=90, market_ok=True, p=C)
    assert sig is not None and sig.action == Action.BUY and sig.sleeve == "C"
    close = ind.s.close[i]
    assert sig.stop == max(close * 0.92, base_low * 0.995)
    assert close - some(sig.stop) <= close * 0.08 + 1e-9  # never more than 8 %
    assert "pivot" in sig.reason[0] and "vol 2.0x" in sig.reason[0]


def test_breakout_needs_volume_market_rs_and_a_tight_base() -> None:
    ind, i = _breakout(volume_mult=1.2)
    assert breakout_entry(ind, i, 90, True, C) is None
    ind, i = _breakout()
    assert breakout_entry(ind, i, 90, market_ok=False, p=C) is None
    assert breakout_entry(ind, i, 60, True, C) is None
    assert breakout_entry(ind, i, 90, True, replace(C, base_range=0.02)) is None


def test_breakout_trend_template_rejects_a_downtrend() -> None:
    down = make_series("X", growth(330, 100, -0.3))
    assert trend_template(Indicators(down), 329, C) is None


def test_breakout_exits_below_50_sma_and_trims_at_20_percent() -> None:
    ind, i = _breakout()
    day = ind.s.days[i]
    pos = Position(
        "C", "NVDA", 10, ind.s.close[i] / 1.25, day - timedelta(days=30), 500.0, stop=1.0
    )
    trim = breakout_exit(ind, i, pos, C)
    assert trim is not None and trim.action == Action.TRIM and trim.fraction == 0.5
    pos.trimmed = True
    assert breakout_exit(ind, i, pos, C) is None
    falling = make_series("Y", [*growth(300, 100, 0.3), 80.0])
    pos2 = Position("C", "Y", 10, 90.0, day, 900.0, stop=70.0)
    sell = breakout_exit(Indicators(falling), 300, pos2, C)
    assert sell is not None and sell.action == Action.SELL and "50-day" in sell.reason[0]


def test_scan_fills_only_free_slots_strongest_first() -> None:
    ind, i = _breakout()
    day = ind.s.days[i]
    inds = {f"S{k}": Indicators(make_series(f"S{k}", ind.s.close, ind.s.volume)) for k in range(4)}
    ranks = {"S0": 95.0, "S1": 80.0, "S2": 99.0, "S3": 75.0}
    held = {f"H{k}": Position("C", f"H{k}", 1, 1.0, day, 1.0) for k in range(4)}
    out = scan(inds, day, ranks, True, held, C)
    assert [s.symbol for s in out] == ["S2", "S0"]  # 6 slots - 4 held


def test_rs_ranks_are_percentiles() -> None:
    assert rs_ranks({"A": 0.1, "B": 0.5, "C": 0.3}) == {"A": 0.0, "C": 50.0, "B": 100.0}


# ----------------------------------------------------------- Opportunity Hunter

H = HunterParams()


def test_hunter_20_day_breakout_on_double_volume() -> None:
    closes = [*growth(260, 50, 0.3), 50 * 1.3 * 1.04]
    vols = [1e6] * 260 + [2.5e6]
    ind = Indicators(make_series("AMD", closes, vols))
    [sig] = hunter_daily(ind, 260, H)
    assert sig.setup == "breakout20" and sig.stop is not None and sig.target is not None
    risk = sig.price - sig.stop
    assert abs(sig.target - (sig.price + 2 * risk)) < 1e-9
    vols[-1] = 1.5e6
    assert hunter_daily(Indicators(make_series("AMD", closes, vols)), 260, H) == []


def test_hunter_rsi2_pullback_in_uptrend() -> None:
    up = growth(260, 50, 0.4)
    closes = [*up, up[-1] * 0.98, up[-1] * 0.96, up[-1] * 0.94]
    ind = Indicators(make_series("MSFT", closes))
    [sig] = hunter_daily(ind, len(closes) - 1, H)
    assert sig.setup == "rsi2" and "RSI(2)" in sig.reason[0]
    down = growth(263, 50, -0.4)
    assert hunter_daily(Indicators(make_series("D", down)), 262, H) == []


def test_hunter_manage_time_stop_rsi_exit_and_trailing_stop() -> None:
    closes = growth(260, 50, 0.4)
    ind = Indicators(make_series("Z", closes))
    i = 259
    day = ind.s.days[i]
    pos = Position(
        "OH", "Z", 5, closes[i], day, 100.0, stop=closes[i] * 0.9, setup="breakout20", days_held=5
    )
    assert some(hunter_manage(ind, i, pos, H)).action == Action.SELL
    pos.days_held, pos.setup = 2, "rsi2"
    sell = hunter_manage(ind, i, pos, H)
    assert sell is not None and "5-day SMA" in sell.reason[0]
    pos.setup, pos.target_hit = "breakout20", True
    trail = hunter_manage(ind, i, pos, H)
    assert trail is not None and trail.action == Action.HOLD
    assert some(trail.stop) > some(pos.stop)


def test_hunter_intraday_earnings_gap_holds_after_30_minutes() -> None:
    closes = growth(260, 50, 0.2)
    ind = Indicators(make_series("CRM", closes))
    prev = closes[-1]
    day = ind.s.days[-1] + timedelta(days=1)
    q = IntradayQuote("CRM", day, prev * 1.07, prev * 1.05, prev * 1.08, prev * 1.04, 5e5, 45)
    sig = hunter_intraday(ind, 259, q, earnings_day=True, p=H)
    assert sig is not None and sig.setup == "earnings-gap" and some(sig.stop) < q.open
    early = replace(q, minutes_open=20)
    assert hunter_intraday(ind, 259, early, True, H) is None
    faded = replace(q, last=prev * 1.04, volume=1e5)  # back below the open, no volume
    assert hunter_intraday(ind, 259, faded, True, H) is None


def test_watchlist_held_then_catalysts_then_liquidity_capped() -> None:
    inds = {
        f"S{k}": Indicators(make_series(f"S{k}", growth(30, 10 + k, 0.1), [1e6 * (k + 1)] * 30))
        for k in range(10)
    }
    day = inds["S0"].s.days[-1]
    wl = build_watchlist(inds, day, held=["S1"], catalysts=["S2", "NOPE"], max_n=5)
    assert wl[:2] == ["S1", "S2"] and wl[2:] == ["S9", "S8", "S7"]
