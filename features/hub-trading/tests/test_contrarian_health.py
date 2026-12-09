"""Is the scanner alive?: the health rules of each job, the
``scanner`` alert sent once for two failing checks in a row, the check in every ``events`` run
(a crashing one too), and ``GET /health`` against ``contrarian status --json``. All synthetic.
"""

import argparse
import json
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from homehub_trading.contrarian import events as events_job
from homehub_trading.contrarian import health, store
from homehub_trading.contrarian.book import Context
from homehub_trading.contrarian.cli import run as cli_run
from homehub_trading.contrarian.jobs import Outcome
from homehub_trading.contrarian.models import Alert
from tests import dbook
from tests.dworld import World
from tests.test_contrarian_alerts import recorder

MONDAY = date(2026, 11, 23)
TUESDAY = date(2026, 11, 24)
FRIDAY = date(2026, 11, 20)
# the US close is 16:00 New York: 21:00 UTC in November
FRIDAY_CLOSE = datetime(2026, 11, 20, 21, 0)
MONDAY_CLOSE = datetime(2026, 11, 23, 21, 0)


@pytest.fixture
def world(factory: sessionmaker[Session], tmp_path: Path) -> World:
    return World(factory, tmp_path / "data")


def ctx_at(tmp_path: Path, now: datetime) -> Context:
    return dbook.ctx(tmp_path, now)


def ran(
    db: Session,
    job: str,
    key: str,
    at: datetime,
    status: str = "ok",
    error: str | None = None,
    counts: dict[str, Any] | None = None,
) -> None:
    """A finished run of a job, as the job's run log keeps it."""
    run = store.begin_run(db, job, key, at, force=True)
    assert run is not None
    store.finish_run(db, run, status, at + timedelta(seconds=30), counts or {}, error)
    db.commit()


def scanner_alerts(db: Session) -> list[Alert]:
    db.expire_all()
    return dbook.alerts(db, "scanner")


# ------------------------------------------------------------------ the daily rule


def test_daily_is_late_20_hours_after_a_close_and_failing_after_two_sessions(
    session: Session, tmp_path: Path
) -> None:
    ran(session, "daily", "2026-11-19", datetime(2026, 11, 20, 12))
    ran(session, "daily", "2026-11-20", datetime(2026, 11, 21, 0, 30), status="waiting")

    def state(now: datetime) -> str:
        return health.daily_check(session, ctx_at(tmp_path, now)).state

    assert state(FRIDAY_CLOSE + timedelta(hours=20)) == health.OK  # not yet
    late = health.daily_check(
        session, ctx_at(tmp_path, FRIDAY_CLOSE + timedelta(hours=20, minutes=1))
    )
    assert late.state == health.LATE
    assert late.words == "Daily scan: the session of 2026-11-20 is not done."
    assert state(MONDAY_CLOSE + timedelta(hours=20)) == health.LATE  # Friday only
    assert state(MONDAY_CLOSE + timedelta(hours=20, minutes=1)) == health.FAILING
    ran(session, "daily", "2026-11-20", datetime(2026, 11, 24, 18), status="ok")
    assert state(MONDAY_CLOSE + timedelta(hours=21)) == health.LATE  # Monday still to do
    ran(session, "daily", "2026-11-23", datetime(2026, 11, 24, 18, 5), status="ok")
    assert state(MONDAY_CLOSE + timedelta(hours=21)) == health.OK


def test_a_waiting_daily_run_turns_late_20_hours_after_the_close(world: World) -> None:
    scanner = world.scanner()
    try:
        scanner.backfill()
        assert [o.status for o in scanner.daily()] == ["ok"]
    finally:
        scanner.close()
    world.provider.ready_from = FRIDAY  # Monday is not published
    world.clock.at = datetime(2026, 11, 24, 0, 30)
    scanner = world.scanner()
    try:
        (out,) = scanner.daily()
    finally:
        scanner.close()
    assert (out.key, out.status) == ("2026-11-23", "waiting")
    with world.factory() as db:
        c = world.ctx()
        assert (
            health.daily_check(db, dbook.later(c, to=MONDAY_CLOSE + timedelta(hours=20))).state
            == "ok"
        )
        late = health.daily_check(
            db, dbook.later(c, to=MONDAY_CLOSE + timedelta(hours=20, minutes=1))
        )
        assert late.state == health.LATE and "2026-11-23 is not done" in late.words


# ----------------------------------------------------------------- the events rule


def test_events_is_late_after_20_minutes_and_failing_after_2_hours(
    session: Session, tmp_path: Path
) -> None:
    start = datetime(2026, 11, 23, 12, 0)
    ran(session, "events", "a", start)
    ran(session, "events", "b", start + timedelta(minutes=5), status="failed", error="boom")

    def state(minutes: int) -> str:
        return health.events_check(
            session, ctx_at(tmp_path, start + timedelta(minutes=minutes))
        ).state

    assert (state(20), state(21), state(120), state(121)) == ("ok", "late", "late", "failing")
    words = health.events_check(session, ctx_at(tmp_path, start + timedelta(minutes=121))).words
    assert words == "Events: no good run since 23 Nov 12:00 UTC."


def test_a_job_that_never_ran_is_idle_and_an_empty_install_is_idle(
    session: Session, tmp_path: Path
) -> None:
    found = health.checks(session, ctx_at(tmp_path, datetime(2026, 11, 23, 12)))
    assert [(c.name, c.state) for c in found] == [
        ("events", "idle"),
        ("daily", "idle"),
        ("weekly", "idle"),
        ("alerts", "ok"),
    ]
    assert health.overall(found) == "idle"


# --------------------------------------------------------- the scanner alert


def test_two_checks_in_a_row_that_find_daily_failing_send_one_scanner_alert(
    session: Session, tmp_path: Path
) -> None:
    ran(session, "daily", "2026-11-19", datetime(2026, 11, 20, 12))
    lines = {"lines": ["prices not delivered"]}
    ran(session, "daily", "2026-11-20", datetime(2026, 11, 24, 0, 30), "waiting", counts=lines)
    first = MONDAY_CLOSE + timedelta(hours=20, minutes=5)
    assert health.watch(session, ctx_at(tmp_path, first)) == []  # first sighting
    session.commit()
    [alert] = health.watch(session, ctx_at(tmp_path, first + timedelta(minutes=5)))
    session.commit()
    assert alert.text == "⚙️ Contrarian scanner: the daily scan failed twice (prices not delivered)"
    assert (alert.priority, alert.essential) == (1, True)
    for minutes in (10, 15, 60):
        assert health.watch(session, ctx_at(tmp_path, first + timedelta(minutes=minutes))) == []
        session.commit()
    assert len(scanner_alerts(session)) == 1


def test_the_scanner_alert_keeps_a_parenthesis_of_the_error(
    session: Session, tmp_path: Path
) -> None:
    ran(session, "daily", "2026-11-19", datetime(2026, 11, 20, 12))
    ran(session, "daily", "2026-11-20", datetime(2026, 11, 24, 0, 30), "failed", "HTTP (403)")
    first = MONDAY_CLOSE + timedelta(hours=20, minutes=5)
    health.watch(session, ctx_at(tmp_path, first))
    [alert] = health.watch(session, ctx_at(tmp_path, first + timedelta(minutes=5)))
    assert alert.text == "⚙️ Contrarian scanner: the daily scan failed twice (HTTP (403))"


def crash(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every events run from now on fails in its first step, before its health check."""

    def boom(*args: object, **kwargs: object) -> None:
        raise RuntimeError("the spider's table is locked")

    monkeypatch.setattr(events_job, "link_spider", boom)


def events(world: World) -> Outcome:
    scanner = world.scanner()
    try:
        return scanner.events()
    finally:
        scanner.close()


def test_a_crashing_events_job_still_sends_its_scanner_alert_once(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.alert_cmd = "send-message"
    sent: list[str] = []
    start = world.clock.at
    assert events(world).status in ("ok", "partial")  # a good run at noon
    crash(monkeypatch)
    for minutes in range(5, 125, 5):  # failing runs every five minutes for two hours
        world.clock.at = start + timedelta(minutes=minutes)
        assert events(world).status == "failed"
    with world.factory() as db:
        assert scanner_alerts(db) == []  # 2 h 00 is late, not failing yet
    world.clock.at = start + timedelta(minutes=125)
    assert events(world).status == "failed"  # first sighting of "failing"
    world.clock.at = start + timedelta(minutes=130)
    scanner = world.scanner(alert_runner=recorder(sent))
    try:
        out = scanner.events()
    finally:
        scanner.close()
    assert out.status == "failed" and out.counts.get("alerts") == 1
    assert sent == ["⚙️ Contrarian scanner: the events job failed twice"]
    for minutes in (135, 140):
        world.clock.at = start + timedelta(minutes=minutes)
        events(world)
    with world.factory() as db:
        [alert] = scanner_alerts(db)
        assert alert.status == "sent"
        assert alert.key == "scanner:0:events:2026-11-23T14:05"


def test_the_health_check_runs_in_every_events_job(world: World) -> None:
    with world.factory() as db:
        ran(db, "daily", "2026-11-19", datetime(2026, 11, 20, 12))
        ran(db, "daily", "2026-11-20", datetime(2026, 11, 21, 0, 30), "waiting")
    world.clock.at = MONDAY_CLOSE + timedelta(hours=20, minutes=5)
    assert events(world).status in ("ok", "partial")
    with world.factory() as db:
        assert json.loads(store.get_cursor(db, health.CURSOR)) == {"daily": "2026-11-24T17:05"}
        assert scanner_alerts(db) == []
    world.clock.at += timedelta(minutes=5)
    assert events(world).counts.get("alerts") == 1
    with world.factory() as db:
        [alert] = scanner_alerts(db)
        assert alert.text == "⚙️ Contrarian scanner: the daily scan failed twice"


# ---------------------------------------------- /health and status --json


def status_json(factory: sessionmaker[Session], c: Context, monkeypatch: pytest.MonkeyPatch) -> Any:
    """``contrarian status --json`` on the same database at the same time."""
    from homehub_trading.contrarian import cli

    monkeypatch.setattr(cli, "utcnow", lambda: c.now)
    printed: list[str] = []
    args = argparse.Namespace(action="status", json=True)
    assert cli_run(args, factory, out=printed.append) == 0
    return json.loads(printed[0])


def test_health_and_status_json_give_the_same_structure_and_values(
    app: FastAPI,
    client: TestClient,
    factory: sessionmaker[Session],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    c = dbook.ctx(tmp_path, datetime(2026, 11, 24, 17, 30))
    monkeypatch.setenv("HUB_TRADING_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("HUB_TRADING_D_PCT", "0.13")
    with factory() as db:
        dbook.scene(db)
        ran(
            db,
            "events",
            "2026-11-24T17:25:00",
            datetime(2026, 11, 24, 17, 25),
            counts={"stories": 2},
        )
        ran(db, "daily", "2026-11-19", datetime(2026, 11, 20, 12))
        ran(db, "daily", "2026-11-20", datetime(2026, 11, 21, 0, 30), "failed", "HTTP (403)")
        db.add(
            Alert(
                key="new_gem:0:x",
                kind="new_gem",
                priority=3,
                text="🟢 GEM NWTL",
                created_at=c.now,
                not_before=c.now,
            )
        )
        db.commit()
    app.state.contrarian_settings = (c.signals, c.settings)
    app.state.contrarian_now = lambda: c.now
    api = client.get("/api/trading/contrarian/health")
    assert api.status_code == 200, api.text
    body = api.json()
    cli_body = status_json(factory, c, monkeypatch)
    assert body == cli_body
    assert body["state"] == "failing"
    assert {"name": "daily", "state": "failing"}.items() <= next(
        x for x in body["checks"] if x["name"] == "daily"
    ).items()
    assert body["runs"]["daily"]["error"] == "HTTP (403)"
    assert body["runs"]["events"]["counts"] == {"stories": 2}
    assert [a["text"] for a in body["alerts"]] == ["🟢 GEM NWTL"]
    assert body["universe"]["companies"] == 1 and body["universe"]["gem"] == 1
