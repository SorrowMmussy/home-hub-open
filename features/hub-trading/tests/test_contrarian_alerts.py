"""Sleeve D's alerts: the line of every kind of the 5.4
table, the daily cap and its "more" line, quiet hours across a daylight-saving change, retries,
the alert written in its cause's transaction, the cap shared with the module's other outbox,
and the jobs run twice or dry with a real alert command. Every company and number is made up.
"""

import json
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from homehub.core.db import make_engine, make_session_factory
from sqlalchemy.orm import Session, sessionmaker

from homehub_trading.__main__ import main
from homehub_trading.alerts import Outbox
from homehub_trading.contrarian import actions, alert_rules, health, outbox, store
from homehub_trading.contrarian.alert_rules import Batch, Line, cap_batch, draft
from homehub_trading.contrarian.book import Context
from homehub_trading.contrarian.cli import outcome_text
from homehub_trading.contrarian.jobs import Outcome, scanner_status
from homehub_trading.contrarian.models import Alert, ManualPrice, StageEvent
from homehub_trading.models import utcnow
from tests import dbook
from tests.conftest import make_settings
from tests.dbook import FRIDAY, NOW, USER
from tests.dworld import World, dump

ATHENS = {"HUB_TRADING_TZ": "Europe/Athens"}

# --------------------------------------------------------- every kind's line

# kind, held, the template's line for the fixture numbers, the line of the 5.4 table,
# priority, essential
TABLE_5_4 = [
    (
        "stop",
        False,
        alert_rules.stop("CBFR", 16.20, 16.56, -0.41, -81),
        "🔴 STOP CBFR $16.20 ≤ $16.56 · P/L −41% (−€81) · exit due",  # noqa: RUF001
        0,
        True,
    ),
    (
        "thesis_break",
        False,
        alert_rules.thesis_break("CBFR", "free cash flow negative two filings in a row"),
        "🔴 THESIS BREAK CBFR · free cash flow negative two filings in a row · sell",
        0,
        True,
    ),
    (
        "risk",
        False,
        alert_rules.risk_paused(0.25),
        "⚠️ RISK sleeve D paused: down 25% from its peak",
        0,
        True,
    ),
    (
        "sell_point",
        False,
        alert_rules.sell_point("BWHL", 127.10, 126.00, 0.98, 212),
        "🔴 SELL POINT BWHL $127.10 ≥ $126.00 · P/L +98% (+€212) · fair value reached",
        1,
        True,
    ),
    (
        "thesis_check",
        True,
        alert_rules.thesis_check("HLDS", "CFO resigns (8-K 5.02)", (0.10, 88.00, 79.20)),
        "🔎 THESIS CHECK HLDS · CFO resigns (8-K 5.02) · proposal: sell point −10% "  # noqa: RUF001
        "($88.00 → $79.20)",
        1,
        True,
    ),
    (
        "take_profit",
        False,
        alert_rules.take_profit("HLDS", "+31% in 9 days into the 200-day average", 48.20),
        "🟡 TAKE-PROFIT CHECK HLDS +31% in 9 days into the 200-day average $48.20",
        2,
        False,
    ),
    (
        "near_target",
        False,
        alert_rules.near_target("BWHL", 118.20, 126.00, 0.84),
        "🟡 NEAR TARGET BWHL $118.20 · sell point $126.00 (7% to go) · P/L +84%",
        2,
        False,
    ),
    (
        "position_large",
        False,
        alert_rules.position_large("BWHL", 0.24, 0.20),
        "🟡 LARGE POSITION BWHL 24% of the sleeve (limit 20%) · trim?",
        2,
        False,
    ),
    (
        "target_changed",
        False,
        alert_rules.target_changed(
            "HLDS", 88.00, 93.40, "10-Q to 30 Sep 2026 (0000004343-26-000031): EPS base 4.67 → 4.91"
        ),
        "🎯 TARGET HLDS $88.00 → $93.40 · 10-Q to 30 Sep: EPS base 4.67 → 4.91",
        3,
        False,
    ),
    (
        "new_gem",
        False,
        alert_rules.new_gem(
            "NWTL",
            30.10,
            32.26,
            73.27,
            alert_rules.the_fall(0.62, 2019, False, 2.4),
            alert_rules.buy_ending(alert_rules.plan_words(3, 98, 16.56)),
        ),
        "🟢 GEM NWTL $30.10 · buy ≤ $32.26 · sell point $73.27 (+143%) · down 62%, back to its "
        "2019 price, revenue 2.4× · plan 3 × €98, stop $16.56",  # noqa: RUF001
        3,
        False,
    ),
    (
        "buy_zone",
        False,
        alert_rules.buy_zone("ALDS", 18.40, 19.10, 41.00, again=True),
        "🟢 BUY ZONE again ALDS $18.40 ≤ $19.10 · sell point $41.00",
        3,
        False,
    ),
    (
        "tranche",
        False,
        alert_rules.tranche("NWTL", 2, 25.40, 25.59, 98),
        "➕ TRANCHE 2 open NWTL $25.40 ≤ $25.59 · thesis gate passed · €98",  # noqa: RUF001
        4,
        False,
    ),
    (
        "thesis_check",
        False,
        alert_rules.thesis_check("HLDS", "CFO resigns (8-K 5.02)"),
        "🔎 THESIS CHECK HLDS · CFO resigns (8-K 5.02)",
        4,
        False,
    ),
    (
        "digest",
        False,
        alert_rules.digest_line(48, 2, 1, 6, 2, 0.31, 37.8, True),
        "🗓 Contrarian week 48: 2 new gems, 1 dropped, 6 held (2 near target), cash 31% · "
        "Shiller P/E 37.8: cash is fine",
        5,
        False,
    ),
    (
        "scanner",
        False,
        alert_rules.scanner("the daily scan failed twice", "prices not delivered"),
        "⚙️ Contrarian scanner: the daily scan failed twice (prices not delivered)",
        1,
        True,
    ),
]


@pytest.mark.parametrize(
    ("kind", "held", "line", "expected", "priority", "essential"),
    TABLE_5_4,
    ids=[f"{row[0]}{'-held' if row[1] else ''}" for row in TABLE_5_4],
)
def test_each_kind_gives_the_line_of_the_5_4_table(
    kind: str, held: bool, line: str, expected: str, priority: int, essential: bool
) -> None:
    assert line == expected
    made = draft(kind, line, "cause-1", 12, held=held)
    assert (made.priority, made.essential, made.text) == (priority, essential, expected)
    assert made.key == f"{kind}:12:cause-1"


def test_the_table_has_fifteen_rows_one_for_each_kind() -> None:
    kinds = {kind for kind, *_ in TABLE_5_4}
    assert len(TABLE_5_4) == 15 and kinds == set(alert_rules.KINDS) - {"more"}


def test_the_first_buy_zone_says_no_again_and_a_denied_buy_says_why() -> None:
    first = alert_rules.buy_zone("ALDS", 18.40, 19.10, 41.00)
    assert first == "🟢 BUY ZONE ALDS $18.40 ≤ $19.10 · sell point $41.00"
    denied = alert_rules.new_gem(
        "NWTL", 30.10, 32.26, 73.27, ending=alert_rules.buy_ending(denied_rule="max_positions")
    )
    assert denied.endswith(" · no buy: max_positions")


# ------------------------------------------------------------- the cap (finding 2)


def lines(*rows: tuple[int, bool]) -> list[Line]:
    """Due lines of (priority, essential), made a minute apart."""
    return [Line(n, p, e, NOW + timedelta(minutes=n)) for n, (p, e) in enumerate(rows, 1)]


def test_with_no_place_left_the_more_line_is_not_sent() -> None:
    due = lines((3, False), (3, False), (0, True))
    full_plain = cap_batch(due, sent_plain=6, sent_module=6, cap=6, module_cap=10, more_sent=False)
    assert full_plain == Batch(send=(3,), hold=(1, 2), more=0)  # the stop still goes
    full_module = cap_batch(
        due, sent_plain=1, sent_module=10, cap=6, module_cap=10, more_sent=False
    )
    assert full_module == Batch(send=(3,), hold=(1, 2), more=0)


def test_the_more_line_takes_the_last_place() -> None:
    due = lines((3, False), (2, False), (4, False))
    one_place = cap_batch(due, sent_plain=5, sent_module=5, cap=6, module_cap=10, more_sent=False)
    assert one_place == Batch(send=(), hold=(2, 1, 3), more=3)
    two = cap_batch(due, sent_plain=4, sent_module=4, cap=6, module_cap=10, more_sent=False)
    assert two == Batch(send=(2,), hold=(1, 3), more=2)  # the best line, then "2 more"
    after = cap_batch(due, sent_plain=4, sent_module=4, cap=6, module_cap=10, more_sent=True)
    assert after == Batch(send=(2, 1), hold=(3,), more=0)  # said once a day


def recorder(sent: list[str], ok: bool = True) -> Callable[[str, str], bool]:
    """An alert command that keeps each line it is given."""

    def runner(command: str, text: str) -> bool:
        sent.append(text)
        return ok

    return runner


def send_all(db: Session, c: Context, sent: list[str], ok: bool = True) -> list[outbox.Sent]:
    out = outbox.send(db, c, command="send-message", runner=recorder(sent, ok))
    db.commit()
    return out


def test_the_more_line_counts_in_the_six_and_is_said_once_a_day(
    session: Session, tmp_path: Path
) -> None:
    c = dbook.ctx(tmp_path)
    for n in range(8):
        outbox.add(session, draft("new_gem", f"gem {n}", n), c)
    sent: list[str] = []
    send_all(session, c, sent)
    assert sent == [*(f"gem {n}" for n in range(5)), "… 3 more: see Contrarian"]
    later = dbook.later(c, hours=1)
    for n in range(8, 10):
        outbox.add(session, draft("new_gem", f"gem {n}", n), later)
    outbox.add(session, draft("stop", "STOP", "s"), later)
    send_all(session, later, sent)
    assert sent[6:] == ["STOP"]  # six plain lines with the "more" line; essential still goes
    assert [a.status for a in dbook.alerts(session, "new_gem")][-2:] == ["suppressed"] * 2
    assert len(dbook.alerts(session, "more")) == 1


def test_one_cause_alerts_once(session: Session, tmp_path: Path) -> None:
    c = dbook.ctx(tmp_path)
    assert outbox.add(session, draft("digest", "week 48", "2026-W48"), c) is not None
    assert outbox.add(session, draft("digest", "week 48 again", "2026-W48"), c) is None
    assert outbox.add(session, draft("digest", "week 49", "2026-W49"), c) is not None
    assert [a.text for a in dbook.alerts(session)] == ["week 48", "week 49"]


# ------------------------------------------------------------ quiet hours


@pytest.mark.parametrize(
    ("made", "morning"),
    [
        # Saturday 24 October 2026, 23:30 summer time (UTC+3); clocks go back at 04:00
        (datetime(2026, 10, 24, 20, 30), datetime(2026, 10, 25, 5, 0)),
        # Saturday 27 March 2027, 23:30 winter time (UTC+2); clocks go forward at 03:00
        (datetime(2027, 3, 27, 21, 30), datetime(2027, 3, 28, 4, 0)),
        # an ordinary night
        (datetime(2026, 11, 23, 21, 30), datetime(2026, 11, 24, 5, 0)),
    ],
    ids=["october-change", "march-change", "november"],
)
def test_a_line_made_at_23_30_waits_for_07_00_local_across_a_clock_change(
    session: Session, tmp_path: Path, made: datetime, morning: datetime
) -> None:
    c = dbook.ctx(tmp_path, made, env=ATHENS)
    zone = c.settings.zone
    assert outbox.to_local(made, zone).strftime("%H:%M") == "23:30"
    stop = outbox.add(session, draft("stop", "STOP CBFR", "s1"), c)
    gem = outbox.add(session, draft("new_gem", "GEM NWTL", "g1"), c)
    assert stop is not None and gem is not None
    assert stop.not_before == gem.not_before == morning  # essential ones wait too
    assert outbox.to_local(morning, zone).strftime("%H:%M") == "07:00"
    sent: list[str] = []
    send_all(session, dbook.later(c, to=morning - timedelta(minutes=1)), sent)
    assert sent == []
    send_all(session, dbook.later(c, to=morning + timedelta(minutes=5)), sent)
    assert sent == ["STOP CBFR", "GEM NWTL"]  # the first run after it, in priority order
    assert all(a.sent_at == morning + timedelta(minutes=5) for a in dbook.alerts(session))


# -------------------------------------------------------- failures and the outbox


def test_a_failing_command_retries_five_times_then_the_line_is_failed_in_health(
    session: Session, tmp_path: Path
) -> None:
    c = dbook.ctx(tmp_path)
    outbox.add(session, draft("new_gem", "GEM NWTL", "g1"), c)
    session.commit()
    tried: list[str] = []
    for n in range(1, 6):
        out = send_all(session, dbook.later(c, hours=n), tried, ok=False)
        [row] = dbook.alerts(session)
        assert [s.status for s in out] == ["failed"] and row.attempts == n
        assert row.status == ("failed" if n == 5 else "pending")
        assert row.error == "the alert command failed"
    assert send_all(session, dbook.later(c, hours=6), tried, ok=False) == []
    assert len(tried) == 5
    check = health.alerts_check(session)
    assert (check.state, check.words) == ("late", "Alerts: 1 could not be sent (5 tries each).")
    status = scanner_status(session, c.settings, c.signals, c.now + timedelta(hours=6))
    assert {"name": "alerts", "state": "late", "words": check.words} in status["checks"]
    assert [(a["status"], a["attempts"]) for a in status["alerts"]] == [("failed", 5)]


def test_a_rolled_back_cause_leaves_neither_the_alert_nor_the_cause(
    session: Session, tmp_path: Path
) -> None:
    c = dbook.ctx(tmp_path)
    company = dbook.held(session, c).company
    session.commit()
    before = dbook.dump(session)
    done = actions.type_price(session, c, company, day=FRIDAY, price=16.0, by=USER)
    assert [a.kind for a in done.alerts] == ["stop"] and dbook.alerts(session, "stop")
    session.rollback()  # the request fails after the stop was written
    assert dbook.alerts(session, "stop") == []
    assert dbook.count(session, ManualPrice) == 0
    assert all(e.reason != "stop" for e in dbook.stage_events(session, company))
    assert dbook.dump(session) == before
    assert dbook.count(session, StageEvent) == len(dbook.stage_events(session, company))


# ---------------------------------------------- the cap shared by both senders


def old_sent(folder: Path, *at: str) -> None:
    """Lines the module's other outbox sent (its ``sent.jsonl``)."""
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / "sent.jsonl").open("a", encoding="utf-8") as f:
        for n, when in enumerate(at):
            f.write(json.dumps({"key": f"old{n}", "status": "sent", "at": when}) + "\n")


def test_the_contrarian_sender_counts_the_other_outboxs_lines_of_its_local_day(
    factory: sessionmaker[Session], tmp_path: Path
) -> None:
    world = World(factory, tmp_path / "data", env=ATHENS, alert_cmd="send-message")
    world.clock.at = datetime(2026, 11, 23, 9, 0)  # 11:00 in Athens
    # seven lines after midnight in Athens (still Sunday in UTC), one before it
    old_sent(
        tmp_path / "data" / "alerts",
        *(f"2026-11-22T22:{10 + n}:00+00:00" for n in range(7)),
        "2026-11-22T21:30:00+00:00",
    )
    with factory() as db:
        for n in range(5):
            outbox.add(db, draft("new_gem", f"gem {n}", n), world.ctx())
        db.commit()
    sent: list[str] = []
    scanner = world.scanner(alert_runner=recorder(sent))
    try:
        scanner.send_alerts()
    finally:
        scanner.close()
    assert sent == ["gem 0", "gem 1", "… 3 more: see Contrarian"]  # 7 + 3 = the module's 10


def test_alerts_send_is_given_the_contrarian_lines_of_its_day(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    db_file = tmp_path / "hub.db"
    monkeypatch.setenv("HUB_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("HUB_TRADING_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("HUB_TRADING_PROVIDER", "csv")
    monkeypatch.setenv("HUB_TRADING_ALERT_CMD", "true")
    monkeypatch.chdir(tmp_path)
    assert main(["migrate"]) == 0
    engine = make_engine(make_settings(tmp_path, database_url=f"sqlite:///{db_file}"))
    now = utcnow()
    with make_session_factory(engine)() as db:
        for n in range(4):
            db.add(
                Alert(
                    key=f"new_gem:0:{n}",
                    kind="new_gem",
                    priority=3,
                    text=f"gem {n}",
                    created_at=now,
                    not_before=now,
                    status="sent",
                    sent_at=now,
                )
            )
        db.commit()
    engine.dispose()
    today = datetime.now(UTC).date()
    box = Outbox(tmp_path / "data" / "alerts")
    for n in range(8):
        box.add(today, "buy", f"buy {n}", key=f"b{n}")
    capsys.readouterr()
    assert main(["alerts", "send"]) == 0
    out = [line for line in capsys.readouterr().out.splitlines() if line.startswith("[sent]")]
    assert len(out) == 6  # 4 contrarian lines + 6 = the module's 10
    assert out[-1] == "[sent] … 3 more alerts today: see `paper status`"


def test_the_old_sender_sends_no_more_line_without_a_place(tmp_path: Path) -> None:
    box = Outbox(tmp_path, max_per_day=3)
    day = date(2026, 11, 23)
    for n in range(3):
        box.add(day, "buy", f"buy {n}", key=f"b{n}")
    sent: list[str] = []
    box.send("x", day, runner=recorder(sent), other_sent=3)
    assert sent == [] and box.pending(day) == []  # no place: suppressed, no "more" line


# ---------------------------------- the jobs with a real alert command


def command_world(factory: sessionmaker[Session], folder: Path) -> tuple[World, Path]:
    """A world whose alert command appends each line to a file: a real process, no shell
    tricks in the module (``sh`` is the owner's command here)."""
    log = folder / "sent.txt"
    return World(factory, folder / "data", alert_cmd=f"sh -c 'cat >> {log}; echo >> {log}'"), log


def run_daily(world: World, **kw: object) -> list[Outcome]:
    scanner = world.scanner(dry_run=bool(kw.pop("dry_run", False)))
    try:
        return scanner.daily(**kw)  # type: ignore[arg-type]
    finally:
        scanner.close()


def run_weekly(world: World, **kw: object) -> Outcome:
    scanner = world.scanner(dry_run=bool(kw.pop("dry_run", False)))
    try:
        return scanner.weekly(**kw)  # type: ignore[arg-type]
    finally:
        scanner.close()


def backfill_and_hold(world: World) -> None:
    scanner = world.scanner()
    try:
        assert scanner.backfill().status == "ok"
    finally:
        scanner.close()
    with world.factory() as db:
        nwtl = store.find_company(db, symbol="NWTL")
        assert nwtl is not None
        dbook.buy(db, world.ctx(), nwtl, price=26.0, quantity="3", day=FRIDAY)
        db.commit()


def crash_monday(world: World) -> None:
    """Monday's close is under NWTL's stop."""
    last = {s: bars[-1].close for s, bars in world.provider.bars.items()}
    world.add_session(date(2026, 11, 23), {**last, "NWTL": 12.0})
    world.clock.at = datetime(2026, 11, 24, 12, 0)


def test_daily_and_weekly_run_twice_send_nothing_new_the_second_time(
    factory: sessionmaker[Session], tmp_path: Path
) -> None:
    world, log = command_world(factory, tmp_path)
    backfill_and_hold(world)
    run_daily(world)  # Friday: the gem line of the backfill goes out
    assert log.read_text(encoding="utf-8").startswith("🟢 GEM NWTL")
    crash_monday(world)
    (monday,) = run_daily(world)
    assert monday.status == "ok" and monday.sent == {"sent": 1}
    after_daily = log.read_text(encoding="utf-8")
    assert after_daily.splitlines()[-1].startswith("🔴 STOP NWTL $12.00 ≤ ")
    (again,) = run_daily(world, force=True, day=date(2026, 11, 23))
    assert again.status == "ok" and again.sent == {} and again.changes == []
    assert log.read_text(encoding="utf-8") == after_daily
    week = run_weekly(world)
    assert week.status == "ok" and week.sent == {"sent": 1}
    after_weekly = log.read_text(encoding="utf-8")
    assert after_weekly.splitlines()[-1].startswith("🗓 Contrarian week 48: ")
    second = run_weekly(world, force=True)
    assert second.status == "ok" and second.sent == {} and second.changes == []
    assert log.read_text(encoding="utf-8") == after_weekly
    assert len(after_weekly.splitlines()) == 3


def test_a_dry_run_of_daily_and_weekly_sends_nothing_and_prints_the_alerts(
    factory: sessionmaker[Session], tmp_path: Path
) -> None:
    world, log = command_world(factory, tmp_path)
    backfill_and_hold(world)  # the gem line waits in the outbox, unsent
    crash_monday(world)
    before = dump(world.factory, skip=())
    outs = run_daily(world, dry_run=True)
    assert [(o.key, o.status) for o in outs] == [("2026-11-23", "ok")]
    text = "\n".join(outcome_text(o, dry_run=True) for o in outs)
    assert "would write: alert stop: 🔴 STOP NWTL $12.00 ≤ " in text
    week = run_weekly(world, dry_run=True)
    assert "would write: alert digest: 🗓 Contrarian week 48: " in outcome_text(week, True)
    assert not log.exists()  # nothing sent, the gem line included
    assert all(o.sent == {} for o in [*outs, week])
    assert dump(world.factory, skip=()) == before
