"""Sleeve D's command line: the scanner list, one company's valuation, the status."""

import json
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from homehub import migrate
from homehub.core.db import make_engine, make_session_factory
from sqlalchemy.orm import Session, sessionmaker

from homehub_trading import MIGRATIONS
from homehub_trading.__main__ import main
from homehub_trading.contrarian import store
from homehub_trading.contrarian.cli import outcome_text, screen_text, status_text, value_text
from homehub_trading.contrarian.jobs import Outcome, scanner_status
from homehub_trading.settings import ContrarianSettings
from tests.conftest import make_settings
from tests.dfakes import CONTACT, PathWeb
from tests.dworld import FRIDAY, MONDAY_NOON, World
from tests.test_contrarian_io import ie_data

SETTINGS = ContrarianSettings.from_env({})


@pytest.fixture
def world(factory: sessionmaker[Session], tmp_path: Path) -> World:
    w = World(factory, tmp_path / "data")
    scanner = w.scanner()
    scanner.backfill()
    scanner.weekly()
    scanner.close()
    return w


def test_screen_lists_the_funnel_and_the_candidates_with_their_numbers(world: World) -> None:
    with world.factory() as db:
        text = screen_text(db, SETTINGS, "all", 20)
    lines = text.splitlines()
    assert lines[0] == "Contrarian scanner · as of 2026-11-20 · prices: fake"
    assert lines[1] == (
        "4 scanned · 3 crashed · 3 still growing · 3 real cash, sound debt · "
        "2 below conservative value · 1 in buy zone"
    )
    assert lines[2].startswith("Shiller P/E ")
    assert "In buy zone (1)" in text and "Below conservative value (1)" in text
    assert "Crashed quality (0)" in text and "Approaching (down 30-40 %): 0" in text
    row = next(line for line in lines if line.startswith("1  NWTL"))
    assert "Northwind Tools, Inc." in row and "26.00" in row and "65 %" in row
    assert "Under every price since" in row and "near_5y_low" in row
    with world.factory() as db:
        only = screen_text(db, SETTINGS, "near", 20)
    assert "FRGN" in only and "NWTL" not in only


def test_screen_without_prices_shows_the_quality_list(
    factory: sessionmaker[Session], tmp_path: Path
) -> None:
    w = World(factory, tmp_path / "data", env={"HUB_TRADING_D_UNIVERSE": "us-wide"})
    with w.factory() as db:
        assert screen_text(db, SETTINGS, "all", 20) == (
            "The scanner has no companies yet: run `contrarian backfill` first."
        )
    scanner = w.scanner(provider=None)
    scanner.backfill()
    scanner.close()
    with w.factory() as db:
        text = screen_text(db, SETTINGS, "all", 2)
    assert "The scanner needs a price source to find crashed prices." in text
    assert "Quality list, no prices" in text and "prices: manual" in text
    assert len([line for line in text.splitlines() if line[:1].isdigit() and "  " in line]) == 2


def test_value_explain_prints_every_row_with_this_companys_numbers(world: World) -> None:
    with world.factory() as db:
        text, code = value_text(db, "nwtl", explain=True)
        company = store.find_company(db, symbol="NWTL")
        assert company is not None
        version = store.current_version(db, company.id)
        assert version is not None
    assert code == 0
    assert text.splitlines()[0] == "NWTL · Northwind Tools, Inc. · NYSE · USD"
    assert f"Valuation v1 · initial · 2026-11-23 · settings {version.params_version}" in text
    assert "First valuation, from the 10-Q to 30 Sep 2026 (0000004242-26-000004)" in text
    for label in (
        "Revenue (last 12 months)",
        "NI: net income",
        "Disc: discontinued operations",
        "G: one-off gains",
        "H_rare: rare one-off charges",
        "m5: median margin",
        "CC3: cash conversion",
        "S: shares",
        "Dilution a year",
        "Revenue growth, 3 years",
        "Revenue growth, 5 years",
        "Guidance",
        "Own P/E band (p25 / p50 / p75)",
        "E_cons_ttm",
        "E_base_ttm",
        "E_cycle",
        "q: cash factor",
        "E_c ; E_b",
        "EPS_c ; EPS_b",
        "g_b ; g_c",
        "PE_b",
        "PE_c",
        "FV_c: conservative fair value",
        "FV_b: base fair value",
        "Buy price",
        "Sell point",
        "Near target",
        "At a price of 26.00: P/E",
        "5-year forward P/E",
        "Implied growth a year",
        "Flags",
    ):
        assert any(line.startswith(label) for line in text.splitlines()), label
    assert f"{version.fair_cons:,.2f}" in text and f"{version.sell_point:,.2f}" in text
    assert f"{version.buy_price:,.2f}" in text
    assert text.splitlines()[-1].startswith("The price assumes earnings ")


def test_value_without_explain_is_the_short_form_and_unknown_or_unvalued_say_so(
    world: World,
) -> None:
    with world.factory() as db:
        text, code = value_text(db, "NWTL", explain=False)
        assert code == 0 and "buy at or below" in text and "sell point" in text
        assert "E_cons_ttm" not in text
        assert value_text(db, "NOPE", explain=True) == ("No such company: NOPE", 1)
        losses, code = value_text(db, "LOSS", explain=True)
        assert code == 0 and losses.endswith("Not valued (not_valued:losses)")


def test_status_text_and_json_have_the_same_content(world: World) -> None:
    with world.factory() as db:
        status = scanner_status(db, SETTINGS, world.signals, MONDAY_NOON)
    assert json.loads(json.dumps(status, default=str))["universe"]["gem"] == 1
    assert set(status) == {
        "state",
        "checks",
        "sources",
        "alerts",
        "tracked",
        "as_of",
        "prices",
        "sec_contact",
        "universe",
        "funnel",
        "queue",
        "requests_today",
        "runs",
        "gauge",
    }
    assert set(status["runs"]) == {"backfill", "weekly"}
    assert status["runs"]["weekly"]["status"] == "ok" and status["queue"] == {
        "filings": 0,
        "prices": 0,
    }
    assert status["requests_today"]["data.sec.gov"]["used"] > 0
    assert status["prices"] == {"provider": "manual", "note": "Prices: typed in"}
    text = status_text(status)
    assert "4 companies · 3 valued · 1 in buy zone" in text
    assert "Prices: manual (Prices: typed in)" in text and "weekly" in text
    assert "Requests today: " in text and "Shiller P/E" in text
    empty = status_text({**status, "runs": {}, "sec_contact": False, "gauge": None})
    assert "No job has run yet." in empty and "SEC contact not set" in empty


def test_outcome_text() -> None:
    out = Outcome("daily", "2026-11-20", "partial", {"scanned": 1842, "gem": 3, "versions": 2})
    out.lines.append("request budget for data.sec.gov spent: the rest stays queued")
    out.changes += [f"S{k}: tier - -> gem" for k in range(25)]
    text = outcome_text(out, dry_run=False)
    assert text.splitlines()[0] == (
        "daily 2026-11-20: partial · 1,842 scanned · 3 in buy zone · 2 new valuation versions"
    )
    assert "  wrote: S0: tier - -> gem" in text and "... 5 more changes" in text
    dry = outcome_text(out, dry_run=True)
    assert dry.count("would write:") == 25
    assert dry.endswith("dry run: nothing was saved, no run was recorded, nothing was sent")
    failed = Outcome("weekly", "2026-W48", "failed", error="ZeroDivisionError: x")
    assert "  error: ZeroDivisionError: x" in outcome_text(failed, False)


# ------------------------------------------------------------- through __main__


@pytest.fixture
def web(monkeypatch: pytest.MonkeyPatch) -> PathWeb:
    """The command line builds its own HTTP client: give it a fake internet, never the real one."""
    fake = PathWeb({"shillerdata.com/": '<a href="/ie_data.xls">data</a>'})
    fake.add("shillerdata.com/ie_data.xls", ie_data())
    monkeypatch.setattr("homehub_trading.contrarian.jobs.make_client", fake.client)
    return fake


@pytest.fixture
def cli(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, web: PathWeb) -> Path:
    db = tmp_path / "cli.db"
    monkeypatch.setenv("HUB_DATABASE_URL", f"sqlite:///{db}")
    monkeypatch.setenv("HUB_TRADING_DATA_DIR", str(tmp_path / "data"))
    for name in ("HUB_TRADING_SEC_CONTACT", "HUB_TRADING_EOD_PROVIDER", "HUB_TRADING_D_UNIVERSE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)
    return db


def test_the_commands_need_the_migration_first(
    cli: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["contrarian", "status"]) == 2
    assert "run `python -m homehub_trading migrate`" in capsys.readouterr().out
    engine = make_engine(make_settings(cli.parent, database_url=f"sqlite:///{cli}"))
    migrate.upgrade(engine)  # the core only
    from alembic import command

    command.upgrade(migrate.make_config(engine, {"trading": MIGRATIONS}), "trading0003")
    engine.dispose()
    assert main(["contrarian", "screen"]) == 2  # the spider's tables are there, sleeve D's not
    assert "migrate" in capsys.readouterr().out


def test_a_fresh_install_with_no_keys_runs_every_command_and_says_what_is_missing(
    cli: Path, capsys: pytest.CaptureFixture[str], web: PathWeb
) -> None:
    assert main(["migrate"]) == 0
    capsys.readouterr()
    assert main(["contrarian", "status"]) == 0
    out = capsys.readouterr().out
    assert "0 companies" in out and "Prices: manual (Prices: typed in)" in out
    assert "SEC contact not set" in out and "No job has run yet." in out
    assert main(["contrarian", "status", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["universe"]["companies"] == 0
    assert main(["contrarian", "screen"]) == 0
    assert "no companies yet" in capsys.readouterr().out
    assert main(["contrarian", "value", "NWTL", "--explain"]) == 1
    assert "No such company" in capsys.readouterr().out
    for job in ("backfill", "weekly", "daily"):
        assert main(["contrarian", job]) == 0, job
        out = capsys.readouterr().out
        assert "no price source" in out or "nothing to scan yet" in out, job
    assert main(["contrarian", "events"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("events ") and "SEC contact not set" in out
    # no contact and no price feed: the only host asked is the public Shiller file (weekly)
    assert web.hosts() == {"shillerdata.com"} and len(web.paths()) == 2
    assert main(["contrarian", "status"]) == 0
    assert "Shiller P/E " in capsys.readouterr().out
    assert main(["contrarian", "weekly", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "SEC contact not set" in out and out.rstrip().endswith("nothing was sent")
    assert main(["contrarian", "daily", "--dry-run", "--day", "2026-11-20"]) == 0
    capsys.readouterr()


def test_a_bad_setting_is_a_message_not_a_traceback(
    cli: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    assert main(["migrate"]) == 0
    monkeypatch.setenv("HUB_TRADING_EOD_PROVIDER", "yahoo")
    assert main(["contrarian", "status"]) == 2
    assert "HUB_TRADING_EOD_PROVIDER must be one of" in capsys.readouterr().out
    monkeypatch.delenv("HUB_TRADING_EOD_PROVIDER")
    assert main(["contrarian", "daily", "--day", "tomorrow"]) == 2


def test_the_cli_reads_what_the_jobs_stored(
    cli: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    assert main(["migrate"]) == 0
    engine = make_engine(make_settings(cli.parent, database_url=f"sqlite:///{cli}"))
    world = World(make_session_factory(engine), cli.parent / "data")
    scanner = world.scanner()
    scanner.backfill()
    scanner.close()
    engine.dispose()
    monkeypatch.setenv("HUB_TRADING_SEC_CONTACT", CONTACT)
    capsys.readouterr()
    assert main(["contrarian", "screen", "--tier", "gem", "--limit", "5"]) == 0
    assert "1  NWTL" in capsys.readouterr().out
    assert main(["contrarian", "value", "NWTL", "--explain"]) == 0
    out = capsys.readouterr().out
    assert "FV_b: base fair value" in out and "Implied growth a year" in out
    assert main(["contrarian", "status", "--json"]) == 0
    status = json.loads(capsys.readouterr().out)
    assert status["universe"]["gem"] == 1 and status["sec_contact"] is True
    assert status["runs"]["backfill"]["status"] == "ok"


def test_daily_exits_0_while_the_provider_has_not_published_the_session(
    cli: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """a provider that is not ready is "waiting", not a failure: the timer's next slot
    tries again."""
    from homehub_trading.contrarian import cli as contrarian_cli
    from homehub_trading.contrarian.jobs import Scanner

    assert main(["migrate"]) == 0
    engine = make_engine(make_settings(cli.parent, database_url=f"sqlite:///{cli}"))
    world = World(make_session_factory(engine), cli.parent / "data")
    scanner = world.scanner()
    scanner.backfill()
    scanner.close()
    engine.dispose()
    world.provider.ready_from = FRIDAY  # Monday's bars are not out yet
    world.clock.at = datetime(2026, 11, 24, 0, 30)

    def with_the_fake_feed(*args: Any, **kwargs: Any) -> Scanner:
        return Scanner(*args, provider=world.provider, now=world.clock, **kwargs)

    monkeypatch.setattr(contrarian_cli, "Scanner", with_the_fake_feed)
    monkeypatch.setenv("HUB_TRADING_SEC_CONTACT", CONTACT)
    capsys.readouterr()
    assert main(["contrarian", "daily"]) == 0
    out = capsys.readouterr().out
    assert "daily 2026-11-23: waiting" in out
    assert "prices for 2026-11-23 are not there yet: waiting" in out
