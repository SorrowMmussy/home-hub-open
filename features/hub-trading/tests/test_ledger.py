"""Paper fills at the next open with costs, resting stops and targets, kill switch, persistence."""

import json
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path

import pytest

from homehub_trading.costs import commission_eur, round_trip_pct
from homehub_trading.data.bars import DailyBar
from homehub_trading.data.protocol import Instrument
from homehub_trading.ledger import Ledger
from homehub_trading.settings import CostModel
from homehub_trading.signals.types import Action, Signal, Sleeve

COSTS = CostModel()
D0, D1, D2, D3 = date(2026, 11, 16), date(2026, 11, 17), date(2026, 11, 18), date(2026, 11, 19)
FX = 1.0  # USD per EUR, 1 keeps the arithmetic readable


def bar(day: date, o: float, h: float, lo: float, c: float) -> DailyBar:
    return DailyBar(day, o, h, lo, c, 1e6)


def sig(
    action: Action,
    symbol: str = "NVDA",
    sleeve: Sleeve = "C",
    stop: float | None = 92.0,
    target: float | None = None,
    day: date = D0,
    price: float = 100.0,
    fraction: float = 1.0,
) -> Signal:
    return Signal(
        sleeve,
        symbol,
        action,
        price,
        day,
        day + timedelta(days=3),
        stop=stop,
        target=target,
        fraction=fraction,
    )


def ledger(instrument: Callable[[str], Instrument] = Instrument, a_leverage: float = 1.0) -> Ledger:
    return Ledger(
        {"A": 4200.0, "C": 2000.0, "OH": 1000.0}, COSTS, instrument, a_leverage=a_leverage
    )


def test_commission_math() -> None:
    us = Instrument("NVDA")
    assert commission_eur(us, 10, 100.0, COSTS, 1.0) == 0.35  # minimum
    assert commission_eur(us, 1000, 100.0, COSTS, 1.0) == pytest.approx(3.5)  # per share
    assert commission_eur(us, 1, 10.0, COSTS, 1.0) == pytest.approx(0.10)  # 1 % cap
    assert commission_eur(us, 1000, 100.0, COSTS, 1.10) == pytest.approx(3.5 / 1.1)
    lse = Instrument("CSPX", exchange="LSEETF", sec_type="ETF")
    assert commission_eur(lse, 5, 600.0, COSTS, 1.1) == 3.0
    assert round_trip_pct(us, 1000.0, 100.0, COSTS, 1.0) == pytest.approx(0.7 / 1000 + 0.001)


def test_buy_fills_at_next_open_plus_slippage_and_fee() -> None:
    lg = ledger()
    lg.submit(sig(Action.BUY), 400.0)
    lg.open_session(D0, {"NVDA": bar(D0, 101, 102, 100, 101)}, FX)  # same day: never fills
    assert lg.pending and not lg.held("C")
    lg.open_session(D1, {"NVDA": bar(D1, 101, 103, 100, 102)}, FX)
    pos = lg.held("C")["NVDA"]
    px = 101 * 1.0005
    fee = 0.35
    assert pos.entry_price == pytest.approx(px)
    assert pos.qty == pytest.approx((400.0 - 0) / px)  # fractional US shares
    assert lg.books["C"].cash_eur == pytest.approx(2000.0 - pos.qty * px - fee)
    assert pos.risk_per_share == pytest.approx(px - 92.0)


def test_entry_that_opens_below_its_stop_is_cancelled() -> None:
    lg = ledger()
    lg.submit(sig(Action.BUY), 400.0)
    lg.open_session(D1, {"NVDA": bar(D1, 91, 95, 90, 94)}, FX)
    assert not lg.held("C") and lg.events[-1].kind == "cancel"


def test_resting_stop_fills_at_stop_or_gap_open() -> None:
    lg = ledger()
    lg.submit(sig(Action.BUY), 400.0)
    lg.open_session(D1, {"NVDA": bar(D1, 100, 101, 99, 100)}, FX)
    lg.intraday(D2, {"NVDA": bar(D2, 95, 96, 91, 93)}, FX)  # touches 92
    t = lg.trades[-1]
    assert t.action == "STOP" and t.price == pytest.approx(92 * 0.9995)
    assert t.r is not None and -1.03 < t.r < -0.99  # one R plus slippage, no more
    lg2 = ledger()
    lg2.submit(sig(Action.BUY), 400.0)
    lg2.open_session(D1, {"NVDA": bar(D1, 100, 101, 99, 100)}, FX)
    lg2.intraday(D2, {"NVDA": bar(D2, 85, 86, 84, 85)}, FX)  # gapped through the stop
    assert lg2.trades[-1].price == pytest.approx(85 * 0.9995)


def test_oh_target_sells_half_then_the_stop_takes_the_rest() -> None:
    lg = ledger()
    s = sig(Action.BUY, "AMD", "OH", stop=95.0, target=110.0)
    lg.submit(s, 250.0)
    lg.open_session(D1, {"AMD": bar(D1, 100, 101, 99, 100)}, FX)
    pos = lg.held("OH")["AMD"]
    assert pos.target == pytest.approx(pos.entry_price + 2 * (pos.entry_price - 95.0))
    qty = pos.qty
    lg.intraday(D2, {"AMD": bar(D2, 106, 112, 105, 111)}, FX)
    assert pos.target_hit and pos.qty == pytest.approx(qty / 2)
    assert lg.trades[-1].action == "TARGET"
    lg.intraday(D3, {"AMD": bar(D3, 100, 100, 94, 95)}, FX)
    assert "AMD" not in lg.held("OH")


def test_stop_counts_first_when_one_bar_touches_both() -> None:
    lg = ledger()
    lg.submit(sig(Action.BUY, "AMD", "OH", stop=95.0, target=110.0), 250.0)
    lg.open_session(D1, {"AMD": bar(D1, 100, 101, 99, 100)}, FX)
    lg.intraday(D2, {"AMD": bar(D2, 100, 115, 90, 100)}, FX)
    assert [t.action for t in lg.trades] == ["BUY", "STOP"]


def test_etfs_buy_whole_shares_and_trim_sets_the_flag() -> None:
    lg = ledger(instrument=lambda s: Instrument(s, exchange="LSEETF", sec_type="ETF"))
    lg.submit(sig(Action.BUY, "CSPX", "A", stop=None, price=600.0), 4200.0)
    lg.open_session(D1, {"CSPX": bar(D1, 600, 601, 599, 600)}, FX)
    pos = lg.held("A")["CSPX"]
    assert pos.qty == 6 and lg.trades[-1].fee_eur == 3.0
    lg.submit(sig(Action.TRIM, "CSPX", "A", stop=None, day=D1, fraction=0.5), 0)
    lg.open_session(D2, {"CSPX": bar(D2, 610, 611, 609, 610)}, FX)
    assert pos.qty == 3 and pos.trimmed


def test_kill_switch_pauses_at_10_percent_drawdown_and_reset_clears_it() -> None:
    lg = ledger()
    lg.submit(sig(Action.BUY, stop=50.0), 2800.0)
    lg.open_session(D1, {"NVDA": bar(D1, 100, 101, 99, 100)}, FX)
    lg.close_session(D1, {"NVDA": 100.0}, FX)
    assert not lg.books["C"].paused
    lg.close_session(D2, {"NVDA": 88.0}, FX)
    book = lg.books["C"]
    assert book.paused and "drawdown" in book.paused_reason and lg.events[-1].kind == "risk"
    assert lg.reset("C") and not book.paused and book.peak_eur == book.equity_eur
    assert not lg.reset("C")


def test_expired_orders_are_dropped() -> None:
    lg = ledger()
    lg.submit(sig(Action.BUY), 400.0)
    lg.open_session(D0 + timedelta(days=10), {"NVDA": bar(D0 + timedelta(days=10), 1, 1, 1, 1)}, FX)
    assert not lg.pending and lg.events[-1].text.endswith("expired unfilled")


def test_stops_only_move_up() -> None:
    lg = ledger()
    lg.submit(sig(Action.BUY), 400.0)
    lg.open_session(D1, {"NVDA": bar(D1, 100, 101, 99, 100)}, FX)
    assert not lg.apply_hold(sig(Action.HOLD, stop=80.0))
    assert lg.apply_hold(sig(Action.HOLD, stop=96.0)) and lg.held("C")["NVDA"].stop == 96.0


def test_json_round_trip(tmp_path: Path) -> None:
    lg = ledger()
    lg.submit(sig(Action.BUY), 400.0)
    lg.open_session(D1, {"NVDA": bar(D1, 100, 101, 99, 100)}, FX)
    lg.close_session(D1, {"NVDA": 101.0}, FX)
    lg.submit(sig(Action.SELL, day=D1), 0)
    path = tmp_path / "ledger.json"
    lg.save(path)
    again = ledger()
    again.load_json(json.loads(path.read_text()))

    def dump(x: Ledger) -> object:
        return json.loads(json.dumps(x.to_json(), default=str))

    assert dump(again) == dump(lg)
    assert again.held("C")["NVDA"].entry_day == D1 and again.pending[0].action == "SELL"


def test_leverage_lets_sleeve_a_borrow_and_pay_interest() -> None:
    lg = ledger(a_leverage=1.5)
    lg.submit(sig(Action.BUY, "SPY", "A", stop=None), 6300.0)
    lg.open_session(D1, {"SPY": bar(D1, 100, 101, 99, 100)}, FX)
    cash = lg.books["A"].cash_eur
    assert cash < 0
    lg.close_session(D1, {"SPY": 100.0}, FX)
    assert lg.books["A"].cash_eur < cash  # margin interest
