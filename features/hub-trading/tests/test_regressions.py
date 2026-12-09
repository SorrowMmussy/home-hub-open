"""Regression tests (one test per fixed defect)."""

import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import cast

import pytest

from homehub_trading.__main__ import main
from homehub_trading.alerts import Outbox
from homehub_trading.cli_signals import make_live
from homehub_trading.data.bars import DailyBar
from homehub_trading.data.cache import BarCache
from homehub_trading.data.calendar import next_trading_day
from homehub_trading.data.ibkr import Quote
from homehub_trading.data.protocol import DataError, MarketData
from homehub_trading.desk import Desk
from homehub_trading.engine import Live
from homehub_trading.ledger import Ledger
from homehub_trading.risk import RiskLimits
from homehub_trading.settings import CostModel, SignalsSettings
from homehub_trading.signals.hunter import HunterParams, hunter_daily
from homehub_trading.signals.indicators import Indicators
from homehub_trading.signals.types import Action, Signal
from tests.series import growth, make_series
from tests.test_cli_signals import data_dir  # noqa: F401 (fixture)

FRI, MON = date(2026, 11, 20), date(2026, 11, 23)


def bar(day: date, o: float, h: float, lo: float, c: float) -> DailyBar:
    return DailyBar(day, o, h, lo, c, 1e6)


def ledger() -> Ledger:
    return Ledger({"C": 2000.0, "OH": 1000.0}, CostModel())


def test_1_friday_orders_stay_valid_until_monday() -> None:
    closes = [*growth(260, 50, 0.3), 50 * 1.3 * 1.04]
    ind = Indicators(make_series("AMD", closes, [1e6] * 260 + [2.5e6]))
    [sig] = hunter_daily(ind, 260, HunterParams())
    assert sig.valid_until == next_trading_day(sig.asof)
    lg = ledger()
    friday = Signal("OH", "AMD", Action.BUY, 100.0, FRI, next_trading_day(FRI), stop=95.0)
    lg.submit(friday, 250.0)
    lg.open_session(MON, {"AMD": bar(MON, 100, 101, 99, 100)}, 1.0)
    assert "AMD" in lg.held("OH")


def test_2_quote_fill_is_not_stopped_by_the_entry_days_earlier_low() -> None:
    lg = ledger()
    lg.submit(Signal("OH", "X", Action.BUY, 110.0, MON, MON, stop=104.0), 250.0)
    assert lg.fill_quote(MON, "X", 110.0, 1.0)
    lg.intraday(MON, {"X": bar(MON, 95, 113, 94, 112)}, 1.0)  # the low came before the entry
    assert "X" in lg.held("OH")
    tue = next_trading_day(MON)
    lg.intraday(tue, {"X": bar(tue, 105, 106, 103, 104)}, 1.0)
    assert "X" not in lg.held("OH") and lg.trades[-1].action == "STOP"


def test_4_essential_alerts_pass_the_daily_cap_and_more_is_said_once(tmp_path: Path) -> None:
    box = Outbox(tmp_path, max_per_day=2)
    day = datetime.now(UTC).date()
    sent: list[str] = []

    def runner(cmd: str, text: str) -> bool:
        sent.append(text)
        return True

    for k in range(3):
        box.add(day, "buy", f"buy {k}", key=f"b{k}")
    box.send("x", day, runner=runner)
    box.add(day, "risk", "RISK", key="r")
    box.add(day, "buy", "late buy", key="b9")
    box.send("x", day, runner=runner)
    assert "RISK" in sent
    assert sum(1 for t in sent if t.startswith("…")) == 1
    assert box.pending(day) == []


def test_6_the_fx_rate_survives_save_and_load(tmp_path: Path) -> None:
    lg = ledger()
    lg.close_session(MON, {}, 1.17)
    lg.save(tmp_path / "l.json")
    again = ledger()
    again.load_json(json.loads((tmp_path / "l.json").read_text()))
    assert again.fx == 1.17


def test_7_a_rerun_does_not_shrink_its_own_pending_buy() -> None:
    lg = Ledger({"C": 800.0}, CostModel())
    desk = Desk(lg, RiskLimits.from_settings(SignalsSettings(capital_eur=20_000.0)))
    sig = Signal("C", "NVDA", Action.BUY, 100.0, MON, MON + timedelta(days=3), stop=92.0)
    first = desk.apply(MON, [sig])[0]
    again = desk.apply(MON, [sig])[0]
    assert first.decision.allowed and again.decision.allowed
    assert again.signal.size_eur == first.signal.size_eur and len(lg.pending) == 1


def test_9_gap_up_fill_keeps_the_allowed_risk_and_needs_half_the_cash() -> None:
    lg = ledger()
    sig = Signal("C", "NVDA", Action.BUY, 100.0, FRI, MON + timedelta(days=3), stop=92.0)
    lg.submit(sig, 475.0, max_risk_eur=38.0)
    lg.open_session(MON, {"NVDA": bar(MON, 120, 121, 119, 120)}, 1.0)  # +20 % gap
    pos = lg.held("C")["NVDA"]
    assert pos.qty * (pos.entry_price - 92.0) <= 38.0 + 1e-6
    poor = Ledger({"C": 200.0}, CostModel())
    poor.submit(sig, 475.0)
    poor.open_session(MON, {"NVDA": bar(MON, 100, 101, 99, 100)}, 1.0)
    assert not poor.held("C") and poor.events[-1].text.startswith("not enough sleeve cash")


# --------------------------------------------------------------- live run (CSV data dir)


def _live() -> Live:
    return make_live(SignalsSettings.from_env())


@pytest.mark.usefixtures("data_dir")
def test_5_catch_up_waits_for_a_late_bar(data_dir: Path) -> None:  # noqa: F811
    assert main(["collect", "daily", "--since", "2005-01-01"]) == 0
    assert main(["signals", "run", "A", "--day", "2010-12-30", "--force"]) == 0
    ledger_path = data_dir / "paper" / "ledger.json"
    pending = json.loads(ledger_path.read_text())["pending"]
    sym = pending[0]["symbol"]
    cache = BarCache(data_dir / "cache" / "bars.sqlite")
    cache.db.execute("DELETE FROM daily WHERE symbol = ? AND day = '2010-12-31'", (sym,))
    cache.db.commit()
    assert main(["signals", "run", "all", "--day", "2010-12-31"]) == 1
    saved = json.loads(ledger_path.read_text())
    assert saved["last_day"] == "2010-12-30" and saved["pending"]


@pytest.mark.usefixtures("data_dir")
def test_3_intraday_never_signals_a_symbol_with_a_pending_order(data_dir: Path) -> None:  # noqa: F811
    assert main(["collect", "daily", "--since", "2005-01-01"]) == 0
    assert main(["signals", "run", "OH", "--day", "2010-12-31"]) == 0
    live = _live()
    names = live.read_watchlist(date(2011, 1, 3))[0][:2]
    x, y = names
    wl = data_dir / "hunter" / "watchlist.json"
    wl.write_text(
        json.dumps(
            {
                "day": "2010-12-31",
                "symbols": [x, y],
                "earnings": {x: ["2011-01-03"], y: ["2011-01-03"]},
            }
        )
    )
    lg = live.load_ledger()
    lg.submit(
        Signal("OH", x, Action.BUY, 10.0, date(2010, 12, 31), date(2011, 1, 3), stop=9.0), 100.0
    )
    lg.save(live.ledger_path)

    class Fake:
        name = "csv"

        def snapshot(self, symbols: list[str]) -> dict[str, Quote]:
            out = {}
            for s in symbols:
                prev = live.series([s], date(2010, 12, 31))[s].close[-1]
                out[s] = Quote(
                    s, prev * 1.12, prev * 1.10, prev * 1.13, prev * 1.09, prev, 1e5, None
                )
            return out

    live._provider = cast(MarketData, Fake())  # only snapshot() is used intraday
    report = live.run_intraday(now=datetime(2011, 1, 3, 16, 0, tzinfo=UTC))
    symbols = {o.signal.symbol for o in report.outcomes}
    assert y in symbols and x not in symbols


@pytest.mark.usefixtures("data_dir")
def test_8_switching_sleeve_c_strategy_needs_a_flat_book(monkeypatch: pytest.MonkeyPatch) -> None:
    live = _live()
    lg = live.load_ledger()
    lg.save(live.ledger_path)
    monkeypatch.setenv("HUB_TRADING_C_STRATEGY", "magic")
    switched = _live().load_ledger()
    assert "C" not in switched.books and "C_ALT" in switched.books
    assert switched.total_equity() == pytest.approx(100_000.0)
    monkeypatch.setenv("HUB_TRADING_C_STRATEGY", "breakout")
    lg.submit(Signal("C", "S000", Action.BUY, 10.0, MON, MON, stop=9.0), 100.0)
    lg.save(live.ledger_path)
    monkeypatch.setenv("HUB_TRADING_C_STRATEGY", "magic")
    with pytest.raises(DataError, match="before switching"):
        _live().load_ledger()
