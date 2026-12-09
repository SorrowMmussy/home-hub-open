"""Alert lines, the outbox (dedupe, daily cap, priorities) and sending through a command."""

from datetime import date, timedelta
from pathlib import Path

from homehub_trading.alerts import (
    MINUS,
    Outbox,
    alert_events,
    alert_outcomes,
    daily_summary,
    format_event,
    format_outcome,
    weekly_scorecard,
)
from homehub_trading.desk import Outcome
from homehub_trading.ledger import Event, Ledger
from homehub_trading.risk import Decision
from homehub_trading.settings import CostModel
from homehub_trading.signals.types import Action, Signal
from tests.series import some

DAY = date(2026, 11, 20)
OK = Decision(True, "ok", "within limits", 600.0)


def buy() -> Signal:
    return Signal(
        "C",
        "NVDA",
        Action.BUY,
        142.10,
        DAY,
        DAY + timedelta(days=3),
        stop=130.70,
        target=170.0,
        size_eur=600.0,
        reason=("C breakout: pivot 141.80, vol 2.3x",),
    )


def test_buy_line_follows_the_owner_format() -> None:
    kind, text = some(format_outcome(Outcome(buy(), OK)))
    assert kind == "buy"
    assert text == (
        f"🟢 BUY NVDA ~$142.10 | stop $130.70 ({MINUS}8%) | target $170.00 | size €600 | "
        "C breakout: pivot 141.80, vol 2.3x"
    )


def test_sleeve_a_line_names_the_signal_etf_and_blocked_signals_are_silent() -> None:
    s = Signal(
        "A",
        "CSPX",
        Action.BUY,
        612.3,
        DAY,
        DAY,
        size_eur=4200.0,
        signal_symbol="SPY",
        reason=("12m SPY +14.2%",),
    )
    assert "CSPX (signal SPY)" in some(format_outcome(Outcome(s, OK)))[1]
    assert format_outcome(Outcome(buy(), Decision(False, "budget", "no cash"))) is None


def test_stop_and_risk_events_become_lines() -> None:
    e = Event(DAY, "stop", "C", "NVDA", "stop hit", {"price": 131.0, "pnl": -48.0, "r": -1.0})
    kind, text = some(format_event(e))
    assert kind == "stop" and text == f"🔴 SELL NVDA ~$131.00 | stop hit | P&L {MINUS}€48 (-1.0R)"
    kind, text = some(format_event(Event(DAY, "risk", "C", "", "drawdown 10% from peak")))
    assert text.startswith("⚠️ RISK: sleeve C paused (drawdown 10%")


def test_outbox_dedupes_by_key(tmp_path: Path) -> None:
    box = Outbox(tmp_path)
    assert alert_outcomes(box, DAY, [Outcome(buy(), OK)]) == 1
    assert alert_outcomes(box, DAY, [Outcome(buy(), OK)]) == 0
    assert len(box.alerts()) == 1


def test_send_respects_the_daily_cap_and_priorities(tmp_path: Path) -> None:
    box = Outbox(tmp_path, max_per_day=3)
    for k in range(4):
        box.add(DAY, "buy", f"buy {k}", key=f"b{k}")
    box.add(DAY, "risk", "risk line", key="r")
    got: list[str] = []

    def runner(cmd: str, text: str) -> bool:
        got.append(text)
        return True

    out = box.send("send-message", DAY, runner=runner)
    assert got[0] == "risk line" and len(got) == 3 and got[-1].startswith("… 3 more alerts")
    assert [s for _, s in out] == ["sent", "sent", "sent"]
    assert box.pending(DAY) == []  # the rest is marked suppressed
    assert box.send("send-message", DAY, runner=runner) == []


def test_failed_sends_stay_pending_and_dry_run_marks_nothing(tmp_path: Path) -> None:
    box = Outbox(tmp_path)
    box.add(DAY, "buy", "hello", key="k")
    assert [s for _, s in box.send("x", DAY, runner=lambda c, t: False)] == ["failed"]
    assert len(box.pending(DAY)) == 1
    assert [s for _, s in box.send("x", DAY, dry_run=True)] == ["printed"]
    assert [s for _, s in box.send("", DAY)] == ["printed"]
    assert len(box.pending(DAY)) == 1


def test_send_pipes_the_text_to_a_real_command(tmp_path: Path) -> None:
    box = Outbox(tmp_path)
    box.add(DAY, "buy", "🟢 BUY X", key="k")
    sink = tmp_path / "sink.txt"
    script = tmp_path / "fake-send-message"
    script.write_text(f"#!/bin/sh\ncat > {sink}\n")
    script.chmod(0o755)
    assert [s for _, s in box.send(str(script), DAY)] == ["sent"]
    assert sink.read_text() == "🟢 BUY X"


def test_old_unsent_alerts_go_stale(tmp_path: Path) -> None:
    box = Outbox(tmp_path)
    box.add(DAY - timedelta(days=5), "buy", "old", key="old")
    assert box.pending(DAY) == []


def test_events_only_after_the_last_processed_day(tmp_path: Path) -> None:
    box = Outbox(tmp_path)
    events = [
        Event(DAY - timedelta(days=1), "risk", "C", "", "old"),
        Event(DAY, "risk", "C", "", "new"),
    ]
    assert alert_events(box, events, since=DAY - timedelta(days=1)) == 1


def test_summary_and_scorecard_mention_every_sleeve() -> None:
    lg = Ledger({"A": 4200.0, "C": 2000.0}, CostModel())
    text = daily_summary(lg, DAY, 6_200.0, blocked_today=2)
    assert "A €4,200" in text and "blocked by risk 2" in text
    card = weekly_scorecard(lg, DAY, {"since_start": 0.05})
    assert "A dual momentum" in card and "SPY +5.0%" in card
