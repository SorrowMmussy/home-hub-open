"""Running next to the live Hub: a job next to another writer of the Hub database (short
transactions, the write lock taken up front with retries, no request under it, a run that
never stays "running"), the S&P 500 list's Wikipedia contact, and alerts handed to a sender
outside the container (``alerts pull`` / ``alerts ack``). Every company and number is made up.
"""

import json
import logging
import re
import sqlite3
from collections.abc import Iterator
from datetime import datetime, timedelta
from pathlib import Path

import httpx
import pytest
from homehub.core.config import Settings
from sqlalchemy import create_engine, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from homehub_trading import cli_signals, dbwrite
from homehub_trading.__main__ import main
from homehub_trading.contrarian import outbox, store
from homehub_trading.contrarian.alert_rules import draft
from homehub_trading.contrarian.book import Context
from homehub_trading.contrarian.jobs import (
    STALE_RUN,
    WriteLockHeld,
    job_running,
    lock,
    scanner_status,
)
from homehub_trading.contrarian.models import Alert, Company, Run, Snapshot, Task, WebCache
from homehub_trading.data.universe import NO_BOT_CONTACT, wikipedia_user_agent
from homehub_trading.http import CacheEntry
from tests import dbook
from tests.conftest import make_settings
from tests.dfakes import PathWeb
from tests.dworld import World, dump, new_world
from tests.test_universe import page

# ------------------------------------------------------------------ a second writer


class Writer:
    """Another process holding the database's write lock (the spider or the web app in the
    middle of a write)."""

    def __init__(self, path: str) -> None:
        self.conn = sqlite3.connect(path, isolation_level=None, timeout=0)
        self.held = False

    def take(self) -> None:
        if not self.held:
            self.conn.execute("BEGIN IMMEDIATE")
            self.held = True

    def release(self) -> None:
        if self.held:
            self.conn.execute("COMMIT")
            self.held = False


def db_path(settings: Settings) -> str:
    return settings.database_url.get_secret_value().removeprefix("sqlite:///")


@pytest.fixture
def quick(settings: Settings) -> Iterator[sessionmaker[Session]]:
    """The Hub database with a 50 ms busy timeout (the live one waits 5 to 30 s a try)."""
    engine = create_engine(settings.database_url.get_secret_value(), connect_args={"timeout": 0.05})
    yield sessionmaker(bind=engine, expire_on_commit=False)
    engine.dispose()


def wall(text: str) -> str:
    """A dump without the stamps of the real clock (the fake one has no microseconds)."""
    return re.sub(r"datetime\.datetime\((\d+, ){6}\d+\)", "<now>", text)


@pytest.fixture
def writer(settings: Settings) -> Iterator[Writer]:
    w = Writer(db_path(settings))
    yield w
    w.release()
    w.conn.close()


def lock_on_request(world: World, writer: Writer, symbol: str) -> None:
    """The other writer takes the lock while the job fetches ``symbol``'s filings."""
    cik = f"CIK{world.listed[symbol].co.cik:010d}.json"
    route = f"data.sec.gov/api/xbrl/companyfacts/{cik}"
    body = world.web.routes[route]
    assert isinstance(body, str | bytes)
    content = body.encode() if isinstance(body, str) else body

    def handler(request: httpx.Request) -> httpx.Response:
        writer.take()
        return httpx.Response(200, content=content)

    world.web.add(route, handler)


def test_a_backfill_waits_for_another_writer_and_finishes(
    quick: sessionmaker[Session], writer: Writer, tmp_path: Path
) -> None:
    """Another writer held the lock while the backfill wrote a company. The
    job now retries with a backoff and finishes; nothing went out under its own lock."""
    world = World(quick, tmp_path / "data")
    lock_on_request(world, writer, "STDY")
    waits: list[float] = []

    def sleep(seconds: float) -> None:
        waits.append(seconds)
        writer.release()  # the other writer is done after the first wait

    scanner = world.scanner(sleep=sleep)
    try:
        out = scanner.backfill()
    finally:
        scanner.close()
    assert out.status == "ok" and out.error == ""
    assert waits == [dbwrite.LOCK_WAIT]
    assert (out.counts["refreshed"], out.counts["gem"]) == (6, 1)
    with quick() as db:
        assert db.query(Task).filter_by(state="queued").count() == 0
        [run] = db.scalars(select(Run)).all()
        assert run.status == "ok"


def test_a_lock_that_never_frees_fails_the_run_shows_it_stale_and_the_resume_finishes(
    quick: sessionmaker[Session], writer: Writer, tmp_path: Path
) -> None:
    world = World(quick, tmp_path / "data")
    lock_on_request(world, writer, "STDY")
    waits: list[float] = []
    scanner = world.scanner(sleep=waits.append)
    try:
        out = scanner.backfill()
    finally:
        scanner.close()
    assert out.status == "failed" and "database is locked" in out.error
    assert waits[:5] == [2.0, 4.0, 8.0, 16.0, 32.0]  # six tries, then the run gives up
    ctx = world.ctx()
    with quick() as db:
        [run] = db.scalars(select(Run)).all()
        assert run.status == "running"  # its end could not be written either
        assert db.scalars(select(Snapshot)).all() == []  # stopped before the scan
        shown = scanner_status(db, ctx.settings, ctx.signals, ctx.now)["runs"]["backfill"]
        assert (shown["status"], shown["error"]) == ("stale", STALE_RUN)
        with lock(world.data_dir):  # while a job holds the lock, "running" is true
            shown = scanner_status(db, ctx.settings, ctx.signals, ctx.now)["runs"]["backfill"]
            assert shown["status"] == "running"
    writer.release()
    world.web.routes.clear()
    world.__post_init__()  # the plain fake SEC again
    again = world.scanner()
    try:
        resumed = again.backfill()
    finally:
        again.close()
    assert resumed.status == "ok" and resumed.counts["gem"] == 1
    assert 0 < resumed.counts["refreshed"] < 6  # the companies done before the lock stay done
    with quick() as db:  # the same key (the clock stood still): its row is run again
        [run] = db.scalars(select(Run)).all()
        assert (run.status, run.error) == ("ok", None)
    clean = new_world(tmp_path / "clean")
    clean_scanner = clean.scanner()
    try:
        assert clean_scanner.backfill().status == "ok"
    finally:
        clean_scanner.close()
    # the same rows as one clean run (bar the wall-clock stamps of row creation)
    assert wall(dump(quick)) == wall(dump(clean.factory))


def test_a_job_lock_probe_sees_a_running_job_and_does_not_hold_one_back(tmp_path: Path) -> None:
    folder = tmp_path / "data"
    assert job_running(folder) is None  # no job ran with this data dir: nobody can tell
    with lock(folder):
        assert job_running(folder) is True
    assert job_running(folder) is False
    with lock(folder):  # a probe right before a job starts does not make it busy
        pass


def test_a_new_run_closes_a_running_row_of_any_job(session: Session) -> None:
    now = datetime(2026, 11, 28, 12)
    store.begin_run(session, "backfill", "k1", now)
    session.commit()
    run = store.begin_run(session, "events", "k2", now + timedelta(hours=1), True, STALE_RUN)
    session.commit()
    assert run is not None
    killed = session.scalars(select(Run).where(Run.job == "backfill")).one()
    assert (killed.status, killed.error) == ("failed", STALE_RUN)


# ------------------------------------------------------------- the write lock helpers


def test_begin_write_retries_with_a_backoff_and_gives_up(
    quick: sessionmaker[Session], writer: Writer
) -> None:
    writer.take()
    waits: list[float] = []
    with quick() as db:
        with pytest.raises(OperationalError, match="locked"):
            dbwrite.begin_write(db, tries=3, wait=0.5, sleep=waits.append)
        assert waits == [0.5, 1.0] and not dbwrite.holds_write_lock(db)
    with quick() as db:
        dbwrite.begin_write(db, sleep=lambda _: writer.release())
        assert dbwrite.holds_write_lock(db)
        db.commit()
        assert not dbwrite.holds_write_lock(db)


def test_a_session_with_retries_takes_the_lock_before_its_first_write(
    quick: sessionmaker[Session], writer: Writer
) -> None:
    writer.take()
    with dbwrite.retry_writes(quick(), sleep=lambda _: writer.release()) as db:
        store.upsert_company(db, symbol="NWTL", exchange="NYSE", cik=4242)
        assert dbwrite.holds_write_lock(db)
        db.commit()
    with quick() as db:
        assert db.scalars(select(Company.symbol)).all() == ["NWTL"]


def test_the_web_cache_writes_when_the_session_commits_and_drops_on_rollback(
    session: Session,
) -> None:
    cache = store.WebCacheStore(session)
    cache.put(CacheEntry("https://a.example.com/x", etag='"1"'))
    assert not dbwrite.holds_write_lock(session)  # a fetch never opens a write transaction
    got = cache.get("https://a.example.com/x")  # this session sees what it put
    assert got is not None and got.etag == '"1"'
    assert session.get(WebCache, "https://a.example.com/x") is None
    session.commit()
    assert session.get(WebCache, "https://a.example.com/x") is not None
    cache.put(CacheEntry("https://a.example.com/y", etag='"2"'))
    session.rollback()  # the stories of that fetch failed: its ETag goes with them
    assert cache.get("https://a.example.com/y") is None
    session.commit()
    assert session.get(WebCache, "https://a.example.com/y") is None


def test_a_request_under_the_write_lock_fails_in_strict_mode_and_is_logged_live(
    world_factory: World, caplog: pytest.LogCaptureFixture
) -> None:
    for strict in (True, False):
        scanner = world_factory.scanner(strict=strict)
        with scanner.open() as db:
            scanner._db = db
            scanner.no_write_lock("www.sec.gov")  # nothing written yet
            store.upsert_company(db, symbol="NWTL", exchange="NYSE", cik=4242)
            db.flush()
            if strict:
                with pytest.raises(WriteLockHeld):
                    scanner.no_write_lock("www.sec.gov")
            else:
                with caplog.at_level(logging.WARNING):
                    scanner.no_write_lock("www.sec.gov")
                    scanner.no_write_lock("www.sec.gov")
                assert caplog.text.count("inside a write transaction") == 1
            db.rollback()
            scanner._db = None
        scanner.close()


@pytest.fixture
def world_factory(factory: sessionmaker[Session], tmp_path: Path) -> World:
    return World(factory, tmp_path / "data")


# ------------------------------------------------------------------ alerts pull / ack


def pending(db: Session, ctx: Context, *texts: str, kind: str = "new_gem") -> None:
    for n, text in enumerate(texts):
        outbox.add(db, draft(kind, text, f"{kind}{n}"), ctx)
    db.commit()


def test_pull_hands_out_what_is_due_and_ack_marks_it_sent(session: Session, tmp_path: Path) -> None:
    c = dbook.ctx(tmp_path)
    pending(session, c, "GEM NWTL", "GEM FRGN")
    pulled = outbox.pull(session, c)
    session.commit()
    assert [p.text for p in pulled] == ["GEM NWTL", "GEM FRGN"]
    assert all(a.status == "pending" and a.sent_at is None for a in dbook.alerts(session))
    assert outbox.pull(session, dbook.later(c, hours=0)) == []  # leased: not handed out twice
    done, unknown = outbox.ack(session, [pulled[0].id, 999], c.now)
    session.commit()
    assert (done, unknown) == ([pulled[0].id], [999])
    first, second = dbook.alerts(session)
    assert (first.status, first.sent_at, first.error) == ("sent", c.now, None)
    assert outbox.ack(session, [first.id], c.now) == ([first.id], [])  # twice: no change
    # the line never confirmed comes back after the lease, as a failed send is retried
    again = outbox.pull(session, dbook.later(c, hours=1))
    assert [p.text for p in again] == ["GEM FRGN"] and second.attempts == 2


def test_a_line_pulled_five_times_and_never_confirmed_is_failed(
    session: Session, tmp_path: Path
) -> None:
    c = dbook.ctx(tmp_path)
    pending(session, c, "GEM NWTL")
    for n in range(1, 6):
        assert len(outbox.pull(session, dbook.later(c, hours=n))) == 1
    assert outbox.pull(session, dbook.later(c, hours=6)) == []
    [row] = dbook.alerts(session)
    assert (row.status, row.attempts) == ("failed", 5)


def test_pull_keeps_quiet_hours_the_cap_and_the_more_line(session: Session, tmp_path: Path) -> None:
    night = datetime(2026, 11, 23, 21, 30)  # 23:30 in Athens
    c = dbook.ctx(tmp_path, night, env={"HUB_TRADING_TZ": "Europe/Athens"})
    pending(session, c, *(f"gem {n}" for n in range(8)))
    pending(session, c, "STOP CBFR", kind="stop")
    assert outbox.pull(session, c) == []
    morning = dbook.later(c, to=datetime(2026, 11, 24, 5, 5))
    pulled = outbox.pull(session, morning)
    session.commit()
    texts = [p.text for p in pulled]
    assert texts == ["STOP CBFR", *(f"gem {n}" for n in range(5)), "… 3 more: see Contrarian"]
    assert pulled[0].essential and pulled[0].priority == 0
    outbox.ack(session, [p.id for p in pulled], morning.now)
    session.commit()
    assert [a.status for a in dbook.alerts(session, "new_gem")][-3:] == ["suppressed"] * 3
    assert len(dbook.alerts(session, "more")) == 1
    assert outbox.sent_count(session, morning.now, morning.settings.zone) == 7


def test_alerts_pull_and_ack_from_the_command_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from homehub_trading.contrarian import cli as contrarian_cli
    from homehub_trading.contrarian.jobs import Scanner

    noon = datetime(2026, 11, 24, 12, 0)  # UTC, outside the quiet hours
    monkeypatch.setattr(
        contrarian_cli, "Scanner", lambda *a, **kw: Scanner(*a, now=lambda: noon, **kw)
    )
    db_file = tmp_path / "hub.db"
    monkeypatch.setenv("HUB_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("HUB_TRADING_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("HUB_TRADING_ALERT_CMD", raising=False)
    monkeypatch.chdir(tmp_path)
    assert main(["migrate"]) == 0
    from homehub.core.db import make_engine, make_session_factory

    engine = make_engine(make_settings(tmp_path, database_url=f"sqlite:///{db_file}"))
    now = noon - timedelta(minutes=1)
    with make_session_factory(engine)() as db:
        for n, text in enumerate(("GEM NWTL\nbuy ≤ $32.26", "STOP CBFR")):
            db.add(
                Alert(
                    key=f"k{n}",
                    kind="new_gem" if n == 0 else "stop",
                    priority=3 if n == 0 else 0,
                    essential=n == 1,
                    text=text,
                    created_at=now,
                    not_before=now,
                )
            )
        db.commit()
    capsys.readouterr()
    assert main(["contrarian", "alerts", "pull"]) == 0
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [(x["kind"], x["text"]) for x in lines] == [
        ("stop", "STOP CBFR"),
        ("new_gem", "GEM NWTL\nbuy ≤ $32.26"),  # one JSON object a line, newlines kept
    ]
    assert main(["contrarian", "alerts", "pull"]) == 0
    assert capsys.readouterr().out == ""  # handed out already
    assert main(["contrarian", "alerts", "ack", str(lines[0]["id"])]) == 0
    assert "confirmed 1" in capsys.readouterr().out
    assert main(["contrarian", "alerts", "ack", "4040"]) == 1
    assert "no alert line has the id 4040" in capsys.readouterr().out
    with make_session_factory(engine)() as db:
        assert [a.status for a in db.scalars(select(Alert).order_by(Alert.id))] == [
            "pending",
            "sent",
        ]
    engine.dispose()


# ------------------------------------------------------------- the S&P 500 list's contact


def test_the_wikipedia_user_agent_carries_the_operators_contact_and_nothing_else() -> None:
    assert wikipedia_user_agent("bot@example.org") == "HomeHub-Spider/0.1 (bot@example.org)"
    assert wikipedia_user_agent(" https://example.org/bot ").endswith("(https://example.org/bot)")
    for bad in ("", "  ", "me", "example.org", "mailto:", "a@b"):
        with pytest.raises(Exception, match="HUB_TRADING_BOT_CONTACT"):
            wikipedia_user_agent(bad)


@pytest.fixture
def wiki(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> PathWeb:
    web = PathWeb()
    web.add("en.wikipedia.org/wiki/List_of_S&P_500_companies", page(503))
    web.add("en.wikipedia.org/robots.txt", "User-agent: *\nAllow: /\n")
    monkeypatch.setattr(cli_signals, "_client", lambda settings: web.client())
    monkeypatch.setenv("HUB_TRADING_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("HUB_TRADING_BOT_CONTACT", raising=False)
    return web


def test_universe_update_without_a_contact_says_what_is_needed_and_asks_nothing(
    wiki: PathWeb, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["universe", "update"]) == 2
    out = capsys.readouterr().out
    assert NO_BOT_CONTACT in out and "us-wide" in out
    assert wiki.requests == []


def test_universe_update_sends_the_contact_to_wikipedia(
    wiki: PathWeb,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("HUB_TRADING_BOT_CONTACT", "bot@example.org")
    assert main(["universe", "update"]) == 0
    assert "503 members" in capsys.readouterr().out
    assert {r.headers["User-Agent"] for r in wiki.requests} == {
        "HomeHub-Spider/0.1 (bot@example.org)"
    }
    assert {r.url.path for r in wiki.requests} == {"/robots.txt", "/wiki/List_of_S&P_500_companies"}
    assert len(list((tmp_path / "universe").glob("sp500-*.csv"))) == 1


def test_a_403_from_wikipedia_points_at_the_contact(
    wiki: PathWeb, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HUB_TRADING_BOT_CONTACT", "https://example.org/bot")
    wiki.add("en.wikipedia.org/wiki/List_of_S&P_500_companies", lambda r: httpx.Response(403))
    assert main(["universe", "update"]) == 1
    assert "check HUB_TRADING_BOT_CONTACT" in capsys.readouterr().out
