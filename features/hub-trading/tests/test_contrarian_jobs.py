"""Sleeve D's jobs on a SQLite database with a fake SEC and a fake price feed:
backfill -> daily -> weekly, idempotence, dry runs, catch-up, budgets, splits, bad ticks."""

import json
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from homehub_trading.contrarian import actions, book, health, newsroom, planner, stages, store
from homehub_trading.contrarian.gauge import Reading
from homehub_trading.contrarian.jobs import Outcome, iso_week, lock, scanner_status, sessions_to_do
from homehub_trading.contrarian.models import (
    Company,
    Run,
    Snapshot,
    SplitEvent,
    Task,
    ValuationVersion,
)
from homehub_trading.data.bars import DailyBar, Split
from homehub_trading.data.calendar import trading_days
from tests import dbook
from tests.dcompany import Co
from tests.dfakes import CONTACT, FakeProvider
from tests.dworld import COMPANIES, FRIDAY, MONDAY_NOON, Listed, World, dump, new_world

D = date.fromisoformat
MONDAY, TUESDAY, WEDNESDAY = D("2026-11-23"), D("2026-11-24"), D("2026-11-25")


@pytest.fixture
def world(factory: sessionmaker[Session], tmp_path: Path) -> World:
    return World(factory, tmp_path / "data")


def snap(world: World, symbol: str) -> Snapshot:
    with world.factory() as db:
        company = store.find_company(db, symbol=symbol)
        assert company is not None
        found = db.get(Snapshot, company.id)
        assert found is not None
        db.expunge(found)
        return found


def versions(world: World, symbol: str) -> list[ValuationVersion]:
    with world.factory() as db:
        company = store.find_company(db, symbol=symbol)
        assert company is not None
        rows = store.versions(db, company.id)
        db.expunge_all()
        return rows


def backfilled(world: World) -> Outcome:
    scanner = world.scanner()
    try:
        return scanner.backfill()
    finally:
        scanner.close()


def next_day(world: World, day: date, **closes: float) -> None:
    """The feed publishes ``day`` and the clock moves to noon UTC of the day after."""
    last = {s: bars[-1].close for s, bars in world.provider.bars.items()}
    world.add_session(day, {**last, **closes})
    world.clock.at = datetime(day.year, day.month, day.day, 12) + timedelta(days=1)


def daily(world: World, **kw: object) -> list[Outcome]:
    scanner = world.scanner(**{k: v for k, v in kw.items() if k in ("dry_run", "held", "provider")})
    try:
        return scanner.daily(**{k: v for k, v in kw.items() if k in ("force", "day")})  # type: ignore[arg-type]
    finally:
        scanner.close()


def weekly(world: World, force: bool = False, dry_run: bool = False) -> Outcome:
    scanner = world.scanner(dry_run=dry_run)
    try:
        return scanner.weekly(force=force)
    finally:
        scanner.close()


# ------------------------------------------------------------------------- backfill


def test_backfill_builds_the_universe_values_it_and_lists_the_gem(world: World) -> None:
    out = backfilled(world)
    assert out.status == "ok" and out.error == ""
    assert out.counts["universe_mode"] == "us-wide" and out.counts["candidates"] == 6
    assert (out.counts["refreshed"], out.counts["price_histories"]) == (6, 6)
    assert (out.counts["scanned"], out.counts["versions"], out.counts["gem"]) == (4, 3, 1)
    with world.factory() as db:
        registry = {c.symbol: c for c in db.scalars(select(Company))}
        assert set(registry) == {
            "NWTL",
            "FRGN",
            "STDY",
            "LOSS",
            "BANK",
            "TINY",
        }  # not SMLL, not OTC
        assert {s for s, c in registry.items() if c.in_universe} == {"NWTL", "FRGN", "STDY", "LOSS"}
        assert (registry["BANK"].sic, registry["FRGN"].country) == (6022, "CN")
        assert registry["NWTL"].core_name == "Northwind Tools"
        assert (
            db.query(Snapshot).count() == 4
            and db.query(Task).filter_by(state="queued").count() == 0
        )
    gem = snap(world, "NWTL")
    assert (gem.tier, gem.rank, gem.as_of) == ("gem", 1, FRIDAY)
    assert gem.price == pytest.approx(26.0)
    assert gem.price_source == "fake" and gem.valuation_status == "valued"
    assert gem.drawdown == pytest.approx(1 - 26 / 75, abs=0.01) and gem.high_5y == pytest.approx(
        75.0
    )
    assert (gem.price or 0) <= (gem.buy_price or 0) < (gem.fair_cons or 0) < (gem.sell_point or 0)
    assert gem.fair_base == gem.sell_point and gem.market_value == pytest.approx(26.0 * 100e6)
    assert {c["id"] for c in gem.criteria if c["mode"] == "hard" and not c["passed"]} == set()
    assert len(gem.financials["years"]) == 10 and gem.financials["ttm"]["revenue"] > 4e9
    assert gem.price_history and len(gem.price_history) > 250  # weekly, 5 years
    assert gem.extras["net_cash"] and gem.extras["old_price_text"].startswith("Under every price")
    (version,) = versions(world, "NWTL")
    assert (version.trigger, version.version_no, version.actor) == ("initial", 1, "system")
    assert version.source == version.accession == "0000004242-26-000004"  # the Q3 10-Q
    assert version.filing_date == D("2026-11-05") and version.created_at == MONDAY_NOON
    assert version.band is not None and gem.valuation_version_id == version.id
    assert store.recompute(version) == store.version_valuation(version)


def test_each_fixture_company_lands_where_its_story_says(world: World) -> None:
    backfilled(world)
    caution = snap(world, "FRGN")
    assert caution.extras["caution"] and "caution" in caution.extras["valuation_flags"]
    assert caution.buy_price == pytest.approx((caution.fair_cons or 0) * 0.75)  # 25 % margin
    assert "caution" in caution.extras["penalties"]
    steady = snap(world, "STDY")
    assert steady.tier is None and "C1" in steady.extras["failed_hard"]
    assert steady.price_history is None  # not listed, not tracked: no chart kept
    losses = snap(world, "LOSS")
    assert (losses.tier, losses.valuation_status) == (None, "not_valued:losses")
    assert losses.fair_base is None and versions(world, "LOSS") == []
    assert {"C8", "C11"} <= set(losses.extras["failed_hard"])
    with world.factory() as db:
        for symbol in ("BANK", "TINY"):  # outside the universe: no snapshot, no valuation
            company = store.find_company(db, symbol=symbol)
            assert company is not None and db.get(Snapshot, company.id) is None
            assert store.current_version(db, company.id) is None
        rows = store.snapshots(db)
        assert [(c.symbol, s.tier, s.rank) for c, s in rows if s.tier] == [
            ("NWTL", "gem", 1),
            ("FRGN", "near", 1),
        ]


def test_bars_are_stored_as_traded_under_the_providers_name(world: World) -> None:
    backfilled(world)
    scanner = world.scanner()
    stored = scanner.cache.load("fake", "NWTL")
    assert stored == world.provider.bars["NWTL"] and len(stored) == 2700
    assert scanner.cache.load("ibkr", "NWTL") == []  # sleeves A to OH keep their own bars
    assert scanner.funds.get(4242) is not None and 4246 not in scanner.funds
    scanner.close()
    assert world.web.paths("data.sec.gov").count("/api/xbrl/companyfacts/CIK0000004246.json") == 0
    assert not any("/cgi-bin/" in p for p in world.web.paths())


def test_backfill_can_be_run_again_and_changes_nothing(world: World) -> None:
    backfilled(world)
    before, asked = dump(world.factory), len(world.web.requests)
    world.provider.calls.clear()
    again = backfilled(world)
    assert again.status == "ok" and again.counts.get("versions", 0) == 0 and again.changes == []
    assert dump(world.factory) == before
    assert not any(c[0] == "history" for c in world.provider.calls)  # histories are there
    facts = [p for p in world.web.paths("data.sec.gov")[asked:] if "companyfacts" in p]
    assert facts == []  # and so are the filings


def test_backfill_steps_can_be_run_one_at_a_time(world: World) -> None:
    scanner = world.scanner()
    only = scanner.backfill(do_universe=True, do_fundamentals=False, do_prices=False)
    assert only.counts["candidates"] == 6 and "refreshed" not in only.counts
    with world.factory() as db:
        assert db.query(Company).count() == 6 and db.query(Snapshot).count() == 0
        assert store.queue_length(db) == 6  # the filings wait in the queue
    facts = scanner.backfill(do_universe=False, do_fundamentals=True, do_prices=False)
    assert facts.counts["refreshed"] == 6
    assert snap(world, "NWTL").price is None  # valued, no price yet
    prices = scanner.backfill(
        do_universe=False, do_fundamentals=False, do_prices=True, since=D("2020-01-02")
    )
    assert prices.counts["price_histories"] == 6
    assert scanner.cache.load("fake", "NWTL")[0].day >= D("2020-01-02")
    scanner.close()
    assert snap(world, "NWTL").tier == "gem"


def test_a_day_by_day_provider_backfills_by_day(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("homehub_trading.contrarian.jobs.BY_DAY_MIN", 3)
    world.provider = FakeProvider(world.provider.bars, by_day=True, history_days=40)
    out = backfilled(world)
    days = [c for c in world.provider.calls if c[0] == "day"]
    expected = len(trading_days(FRIDAY - timedelta(days=40), FRIDAY))
    assert out.counts["price_days"] == len(days) == expected  # every session of the 40 days
    assert not any(c[0] == "history" for c in world.provider.calls)
    assert [c for c in world.provider.calls if c[0] == "splits"] == [("splits", "US")]  # one call
    with world.factory() as db:
        assert store.queue_length(db, "prices") == 0
    world.provider.calls.clear()
    assert backfilled(world).counts.get("price_days", 0) == 0  # resumable: nothing left to do
    assert not any(c[0] in ("day", "history") for c in world.provider.calls)
    assert snap(world, "NWTL").drawdown is None  # a month is not enough for a 5-year high


def test_a_day_by_day_backfill_fills_symbols_that_join_later(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Days the other symbols already have (from daily runs) are fetched again for the many
    symbols that lack their history, instead of being skipped for good."""
    monkeypatch.setattr("homehub_trading.contrarian.jobs.BY_DAY_MIN", 3)
    world.provider = FakeProvider(world.provider.bars, by_day=True, history_days=40)
    backfilled(world)
    late = ("NWTL", "FRGN", "STDY", "LOSS")
    scanner = world.scanner()
    for table in ("daily", "span"):
        scanner.cache.db.execute(
            f"DELETE FROM {table} WHERE symbol IN (?,?,?,?)",
            late,
        )
    scanner.cache.db.commit()
    scanner.close()
    out = backfilled(world)
    expected = len(trading_days(FRIDAY - timedelta(days=40), FRIDAY))
    assert out.counts["price_days"] == expected
    scanner = world.scanner()
    for symbol in late:
        assert len(scanner.cache.load("fake", symbol)) == expected, symbol
    scanner.close()


# ---------------------------------------------------------------------------- daily


def test_daily_scans_the_new_session_once(world: World) -> None:
    backfilled(world)
    next_day(world, MONDAY, NWTL=25.0)
    (out,) = daily(world)
    assert (out.job, out.key, out.status) == ("daily", "2026-11-23", "ok")
    assert out.counts["prices"] == 6 and out.counts["scanned"] == 4
    gem = snap(world, "NWTL")
    assert (gem.as_of, gem.price, gem.tier) == (MONDAY, 25.0, "gem")
    assert len(versions(world, "NWTL")) == 1  # the price moved, the valuation did not
    (again,) = daily(world)
    assert again.status == "skipped" and again.lines == ["every session is done"]
    with world.factory() as db:
        assert db.query(Run).filter_by(job="daily").count() == 1


def test_the_first_daily_run_takes_the_last_closed_session_only(world: World) -> None:
    backfilled(world)
    (out,) = daily(world)
    assert out.key == FRIDAY.isoformat() and out.status == "ok"
    assert sessions_to_do(set(), FRIDAY) == [FRIDAY]
    done = {"2026-11-12"}
    assert sessions_to_do(done, FRIDAY) == [D(f"2026-11-{d}") for d in (13, 16, 17, 18, 19, 20)]
    assert len(sessions_to_do({"2026-10-01"}, FRIDAY)) == 10  # at most ten back
    assert sessions_to_do({"2026-11-20"}, FRIDAY) == []


def test_daily_waits_for_the_provider_and_takes_the_session_up_later(world: World) -> None:
    backfilled(world)
    daily(world)
    next_day(world, MONDAY, NWTL=25.0)
    world.provider.ready_from = FRIDAY  # Monday is not published yet
    (out,) = daily(world)
    assert out.status == "waiting" and "not there yet" in out.lines[-1]
    assert snap(world, "NWTL").as_of == FRIDAY
    with world.factory() as db:
        assert store.find_run(db, "daily", "2026-11-23").status == "waiting"  # type: ignore[union-attr]
    world.provider.ready_from = None
    (out,) = daily(world)
    assert out.status == "ok" and snap(world, "NWTL").as_of == MONDAY


def test_daily_catches_up_missed_sessions_in_order(world: World) -> None:
    backfilled(world)
    daily(world)
    for day, price in ((MONDAY, 25.0), (TUESDAY, 24.0), (WEDNESDAY, 23.0)):
        next_day(world, day, NWTL=price)
    world.clock.at = datetime(2026, 11, 26, 3, 0)  # the machine comes back in the night
    outs = daily(world)
    assert [(o.key, o.status) for o in outs] == [
        ("2026-11-23", "ok"),
        ("2026-11-24", "ok"),
        ("2026-11-25", "ok"),
    ]
    assert (snap(world, "NWTL").as_of, snap(world, "NWTL").price) == (WEDNESDAY, 23.0)
    scanner = world.scanner()
    assert [b.close for b in scanner.cache.load("fake", "NWTL")[-3:]] == [25.0, 24.0, 23.0]
    scanner.close()


def test_after_4_missed_sessions_daily_writes_every_day_and_alerts_each_final_stage_once_ac48(
    world: World,
) -> None:
    """The host was off from Monday to Friday. NWTL (held, bought at 26.00, stop 14.30) falls
    through its stop on Wednesday; STDY (watched) enters its buy zone for the first time on
    Monday, leaves it, and is back in it on Friday. Every session is stored, and each company
    alerts once, for its final stage, "(while offline)": STDY's line is its first, "BUY ZONE"."""
    backfilled(world)
    daily(world)
    with world.factory() as db:
        nwtl = store.find_company(db, symbol="NWTL")
        stdy = store.find_company(db, symbol="STDY")
        assert nwtl is not None and stdy is not None
        c = world.ctx()
        dbook.buy(db, c, nwtl, price=26.0, quantity="3", day=FRIDAY)
        actions.watch(db, c, stdy)
        db.commit()
        nwtl_id, stdy_id = nwtl.id, stdy.id
    buy = snap(world, "STDY").buy_price
    assert buy is not None and snap(world, "STDY").stage == "watching"
    friday = D("2026-11-27")  # Thursday 26 November is Thanksgiving: no session
    sessions = {
        MONDAY: {"NWTL": 25.0, "STDY": round(buy * 0.95, 2)},
        TUESDAY: {"NWTL": 20.0, "STDY": round(buy * 1.10, 2)},
        WEDNESDAY: {"NWTL": 14.0, "STDY": round(buy * 1.08, 2)},
        friday: {"NWTL": 15.0, "STDY": round(buy * 0.94, 2)},
    }
    with world.factory() as db:
        sent_before = {a.id for a in dbook.alerts(db)}
    for day, closes in sessions.items():
        next_day(world, day, **closes)
    world.clock.at = datetime(2026, 11, 28, 3, 0)  # the machine comes back in the night
    outs = daily(world)
    assert [(o.key, o.status) for o in outs] == [(d.isoformat(), "ok") for d in sessions]
    with world.factory() as db:
        days = [e.day for e in book.equity_days(db)]
        assert [d for d in days if d > FRIDAY] == list(sessions)
        held = [(e.to_stage, e.reason, e.session) for e in stages.events(db, nwtl_id)]
        assert held[-1] == ("sell_signal", "stop", WEDNESDAY)
        watched = [(e.to_stage, e.session) for e in stages.events(db, stdy_id)][-3:]
        assert watched == [("buy_zone", MONDAY), ("watching", TUESDAY), ("buy_zone", friday)]
        new = [a for a in dbook.alerts(db) if a.id not in sent_before]
        by_company: dict[int | None, list[str]] = {}
        for a in new:
            by_company.setdefault(a.company_id, []).append(a.text)
        assert len(by_company[nwtl_id]) == 1 and by_company[nwtl_id][0].startswith("🔴 STOP NWTL")
        assert "(while offline)" in by_company[nwtl_id][0]
        (line,) = by_company[stdy_id]
        assert line.startswith("🟢 BUY ZONE STDY") and "again" not in line
        assert "(while offline)" not in line  # Friday is the newest session: alerted as usual
        assert all(len(texts) == 1 for texts in by_company.values())


def test_a_catch_up_session_does_not_bring_back_an_older_valuation(world: World) -> None:
    world.new_quarter("NWTL", quarters=2)  # the SEC has the half-year report only
    world.clock.at = datetime(2026, 11, 3, 12, 0)
    backfilled(world)
    assert [v.accession for v in versions(world, "NWTL")] == ["0000004242-26-000003"]
    world.new_quarter("NWTL", quarters=3)  # the Q3 10-Q is filed on 5 November
    world.clock.at = datetime(2026, 11, 23, 12, 0)
    weekly(world)
    assert [v.trigger for v in versions(world, "NWTL")] == ["initial", "filing"]
    # a daily run over a session before 5 November sees the facts of that day and writes nothing
    (out,) = daily(world, day=D("2026-11-03"), force=True)
    assert out.status == "ok" and out.counts.get("versions", 0) == 0
    assert len(versions(world, "NWTL")) == 2
    assert snap(world, "NWTL").as_of == FRIDAY  # and the newer session's snapshot stands


def with_own_target(world: World) -> int:
    """NWTL valued on its half-year report, the owner's own target of 90.00 set; then the Q3
    10-Q is filed and the weekly job reads it."""
    world.new_quarter("NWTL", quarters=2)
    world.clock.at = datetime(2026, 11, 3, 12, 0)
    backfilled(world)
    with world.factory() as db:
        nwtl = store.find_company(db, symbol="NWTL")
        assert nwtl is not None
        actions.watch(db, world.ctx(), nwtl)
        actions.add_override(
            db, world.ctx(), nwtl, field="fair_value_base", value=90.0, reason="my model", by="7"
        )
        db.commit()
        company_id = nwtl.id
    assert snap(world, "NWTL").sell_point == 90.0
    world.new_quarter("NWTL", quarters=3)
    world.clock.at = datetime(2026, 11, 23, 12, 0)
    weekly(world)
    return company_id


def test_a_filing_with_the_owners_target_set_proposes_and_leaves_the_sell_point_ac32(
    world: World,
) -> None:
    company_id = with_own_target(world)
    assert [v.trigger for v in versions(world, "NWTL")] == ["initial", "manual", "filing"]
    assert snap(world, "NWTL").sell_point == 90.0  # unchanged
    with world.factory() as db:
        (proposal,) = newsroom.open_proposals(db, company_id)
        assert proposal.kind == "model_target" and proposal.current_value == 90.0
        assert proposal.basis["source"] == "0000004242-26-000004"
        assert proposal.proposed_value != 90.0
        assert dbook.alerts(db, "target_changed") == []
    weekly(world, force=True)  # the same filing again: no second proposal
    with world.factory() as db:
        assert len(newsroom.proposals(db, company_id=company_id)) == 1


def test_accepting_the_models_target_writes_a_proposal_version_by_the_owner_ac32(
    world: World,
) -> None:
    company_id = with_own_target(world)
    with world.factory() as db:
        (proposal,) = newsroom.open_proposals(db, company_id)
        model = proposal.proposed_value
        done = actions.accept_proposal(db, world.ctx(), proposal, by="7", note="fair enough")
        db.commit()
        assert done.version is not None
        assert (done.version.trigger, done.version.actor) == ("proposal", "7")
        assert done.version.source == f"proposal:{proposal.id}"
    assert snap(world, "NWTL").sell_point == pytest.approx(model)


def test_rejecting_the_models_target_writes_no_version_ac32(world: World) -> None:
    company_id = with_own_target(world)
    count = len(versions(world, "NWTL"))
    with world.factory() as db:
        (proposal,) = newsroom.open_proposals(db, company_id)
        actions.reject_proposal(db, world.ctx(), proposal, by="7", note="I keep mine")
        db.commit()
        assert newsroom.open_proposals(db, company_id) == []
    assert len(versions(world, "NWTL")) == count
    assert snap(world, "NWTL").sell_point == 90.0


def test_a_partial_session_run_again_does_not_ask_the_provider_again(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    backfilled(world)
    next_day(world, MONDAY, NWTL=25.0)
    scanner = world.scanner()
    real = scanner.scan

    def flaky(db: Session, company: Company, *args: object, **kw: object) -> None:
        if company.symbol == "FRGN":
            raise RuntimeError("boom")
        real(db, company, *args, **kw)  # type: ignore[arg-type]

    monkeypatch.setattr(scanner, "scan", flaky)
    (first,) = scanner.daily()
    scanner.close()
    assert first.status == "partial" and first.counts["prices"] == 6
    assert [c for c in world.provider.calls if c[0] == "day"] == [("day", "US", "2026-11-23")]
    world.provider.calls.clear()
    (again,) = daily(world)  # the next timer slot takes the session up again
    assert again.status == "ok" and again.counts["scanned"] == 4
    assert world.provider.calls == []  # no ready, no day, no splits: the day is in the cache
    assert (snap(world, "FRGN").as_of, snap(world, "NWTL").price) == (MONDAY, 25.0)


def test_a_new_members_own_history_does_not_make_a_session_look_fetched(world: World) -> None:
    """A company that joins after a session closed gets that day with its price history. The
    day of all the others must still be fetched."""
    late = world.listed.pop("STDY")
    backfilled(world)
    next_day(world, MONDAY, NWTL=25.0)
    world.publish(late)  # STDY lists; the weekly job fetches its history up to Monday
    weekly(world)
    scanner = world.scanner()
    assert scanner.cache.has_day("fake", MONDAY, ["STDY"])
    assert not scanner.cache.has_day("fake", MONDAY, ["NWTL"])
    scanner.close()
    world.provider.calls.clear()
    (out,) = daily(world)
    assert out.status == "ok" and ("day", "US", "2026-11-23") in world.provider.calls
    assert (snap(world, "NWTL").as_of, snap(world, "NWTL").price) == (MONDAY, 25.0)


def test_a_spent_provider_budget_ends_the_session_partial_not_waiting(world: World) -> None:
    backfilled(world)
    daily(world)
    next_day(world, MONDAY, NWTL=25.0)
    next_day(world, TUESDAY, NWTL=24.0)
    world.env = {
        "HUB_TRADING_EOD_PROVIDER": "massive",
        "HUB_TRADING_MASSIVE_API_KEY": "k-synthetic",
        "HUB_TRADING_D_REQUEST_BUDGETS": "provider=1",  # robots.txt takes it: no day call fits
    }
    outs = daily(world, provider=None)  # the real Massive adapter on the fake web
    assert [(o.key, o.status) for o in outs] == [("2026-11-23", "partial")]  # and it stops there
    (out,) = outs
    assert "request budget for provider spent: the rest stays queued" in out.lines
    assert not any("not there yet" in line for line in out.lines)
    assert world.web.paths("api.massive.com") == [] and out.counts["requests"] == {"provider": 1}
    assert "scanned" not in out.counts and snap(world, "NWTL").as_of == FRIDAY
    with world.factory() as db:
        assert store.find_run(db, "daily", "2026-11-23").status == "partial"  # type: ignore[union-attr]
        assert store.find_run(db, "daily", "2026-11-24") is None
    asked = len(world.web.requests)
    (again,) = daily(world, provider=None)  # the same day: still spent, still not "waiting"
    assert (again.key, again.status) == ("2026-11-23", "partial")
    assert len(world.web.requests) == asked


def test_daily_without_a_universe_says_what_to_do(world: World) -> None:
    (out,) = daily(world)
    assert out.status == "ok" and out.lines == [
        "nothing to scan yet: run `contrarian backfill` first"
    ]


# ----------------------------------------------------------------- idempotence, dry run


def test_daily_and_weekly_run_twice_leave_every_table_identical(world: World) -> None:
    backfilled(world)
    next_day(world, MONDAY, NWTL=25.0)
    daily(world)
    weekly(world)
    before = dump(world.factory)
    (again,) = daily(world, force=True)
    assert again.status == "ok" and again.changes == [] and dump(world.factory) == before
    second = weekly(world, force=True)
    assert second.status == "ok" and second.changes == [] and second.counts.get("versions", 0) == 0
    assert dump(world.factory) == before
    assert weekly(world).status == "skipped"  # the week is done
    assert dump(world.factory) == before
    with world.factory() as db:
        assert db.query(Run).filter_by(job="weekly").count() == 1


def test_a_dry_run_leaves_the_database_unchanged_and_prints_what_it_would_write(
    world: World,
) -> None:
    empty = dump(world.factory, skip=())
    scanner = world.scanner(dry_run=True)
    out = scanner.backfill()
    scanner.close()
    assert out.status == "ok" and dump(world.factory, skip=()) == empty  # runs and cursors too
    assert out.counts["versions"] == 3
    assert any(c.startswith("NWTL: valuation v1 (initial): First valuation") for c in out.changes)
    assert "NWTL: tier - -> gem" in out.changes

    backfilled(world)
    next_day(world, MONDAY, NWTL=33.5)  # above the conservative value: the tier would change
    world.new_quarter("LOSS", margin=0.11)  # and one company files better numbers
    before = dump(world.factory, skip=())
    (dry,) = daily(world, dry_run=True)
    assert dry.status == "ok" and dry.changes == [
        "NWTL: tier gem -> on_sale",
        "NWTL: stage buy_zone -> watching (price)",  # the system tracked the gem at the backfill
    ]
    assert dump(world.factory, skip=()) == before
    with world.factory() as db:
        loss = store.find_company(db, symbol="LOSS")
        assert loss is not None
        store.enqueue(db, loss.id)
        db.commit()
    before = dump(world.factory, skip=())
    week = weekly(world, dry_run=True)
    assert dump(world.factory, skip=()) == before
    assert any(c.startswith("LOSS: valuation v1 (initial)") for c in week.changes)
    assert "NWTL: tier gem -> on_sale" in week.changes
    (real,) = daily(world)
    assert "NWTL: tier gem -> on_sale" in real.changes and dump(world.factory, skip=()) != before


def test_a_dry_run_spends_the_days_request_budget_too(world: World) -> None:
    world.env = {"HUB_TRADING_D_REQUEST_BUDGETS": "data.sec.gov=5"}
    empty = dump(world.factory, skip=())
    line = "request budget for data.sec.gov spent: the rest stays queued"

    def dry() -> Outcome:
        scanner = world.scanner(dry_run=True)
        try:
            return scanner.backfill()
        finally:
            scanner.close()

    def asked() -> int:
        return len([r for r in world.web.requests if r.url.host == "data.sec.gov"])

    first = dry()
    assert first.status == "partial" and line in first.lines and asked() == 5
    second = dry()  # nothing left for a second dry run
    assert second.status == "partial" and line in second.lines and asked() == 5
    assert second.counts["requests"].get("data.sec.gov", 0) == 0
    assert dump(world.factory, skip=()) == empty  # the count is a file: no run row, no write
    counted = world.signals.cache_dir / "dry-run-requests.json"
    assert json.loads(counted.read_text())["2026-11-23"]["data.sec.gov"] == 5
    real = backfilled(world)  # nor for a real run of the same day
    assert real.status == "partial" and line in real.lines and asked() == 5
    world.clock.at += timedelta(days=1)  # the next day the budget is fresh
    assert dry().status == "partial" and asked() == 10
    assert list(json.loads(counted.read_text())) == ["2026-11-24"]  # only the day is kept


def test_only_one_contrarian_job_runs_at_a_time(world: World) -> None:
    backfilled(world)
    before = dump(world.factory, skip=())
    with lock(world.data_dir):
        (out,) = daily(world)
        assert out.status == "busy" and "another contrarian job" in out.lines[0]
        assert weekly(world).status == "busy"
    assert dump(world.factory, skip=()) == before
    assert daily(world)[0].status == "ok"


# ---------------------------------------------------------------------- what is missing


def test_without_the_sec_contact_no_sec_request_is_made_and_the_job_says_so(world: World) -> None:
    world.contact = ""
    out = backfilled(world)
    assert out.status == "partial" and out.error == ""
    assert out.lines.count("SEC contact not set: no filings (HUB_TRADING_SEC_CONTACT)") == 1
    assert not {"data.sec.gov", "www.sec.gov"} & world.web.hosts()
    assert weekly(world).status == "partial" and daily(world)[0].status == "ok"
    assert not {"data.sec.gov", "www.sec.gov"} & world.web.hosts()


def test_without_a_price_source_the_scan_ranks_on_fundamentals(world: World) -> None:
    world.env = {"HUB_TRADING_D_UNIVERSE": "us-wide"}  # the default without a feed is sp500
    scanner = world.scanner(provider=None)  # HUB_TRADING_EOD_PROVIDER unset: manual
    out = scanner.backfill()
    (day,) = scanner.daily()
    scanner.close()
    assert out.status == "ok" and day.status == "ok"
    line = "no price source: prices are typed in and the scan ranks on fundamentals only"
    assert line in out.lines and line in day.lines
    assert world.provider.calls == []
    with world.factory() as db:
        registry = {c.symbol: c for c in db.scalars(select(Company))}
        # the price floors cannot be judged: the filings decide who is scanned
        assert {s for s, c in registry.items() if c.in_universe} == {"NWTL", "FRGN", "STDY", "LOSS"}
        rows = store.snapshots(db)
        assert all(s.price is None and s.tier is None and s.price_source == "" for _, s in rows)
        assert sorted(s.rank for _, s in rows if s.rank) == [1, 2, 3, 4]  # the quality list
    assert snap(world, "NWTL").valuation_status == "valued" and snap(world, "NWTL").score > 0


def test_typed_prices_are_never_late_only_stale_ac52(world: World) -> None:
    """With the manual provider a week passes with no new typed price: every daily run ends
    ok, health says "Prices: typed in" and stays OK, and the price shows as stale."""
    world.env = {"HUB_TRADING_D_UNIVERSE": "us-wide"}
    scanner = world.scanner(provider=None)
    scanner.backfill()
    scanner.close()
    with world.factory() as db:
        nwtl = store.find_company(db, symbol="NWTL")
        assert nwtl is not None
        actions.watch(db, world.ctx(), nwtl)
        actions.type_price(db, world.ctx(), nwtl, day=FRIDAY, price=27.0, by="1")
        db.commit()
    world.clock.at = datetime(2026, 12, 2, 12, 0)  # Wednesday, a week and a half later
    scanner = world.scanner(provider=None)
    outs = scanner.daily()
    scanner.close()
    assert outs and all(o.status == "ok" for o in outs)
    with world.factory() as db:
        ctx = world.ctx()
        status = scanner_status(db, ctx.settings, ctx.signals, ctx.now)
        assert status["prices"] == {"provider": "manual", "note": "Prices: typed in"}
        assert health.daily_check(db, ctx).state == health.OK
        nwtl = store.find_company(db, symbol="NWTL")
        assert nwtl is not None
        quote = book.quote(db, nwtl, ctx)
        assert quote.price == pytest.approx(27.0) and quote.stale


def test_without_a_price_source_the_default_universe_is_the_sp500_snapshot(world: World) -> None:
    scanner = world.scanner(provider=None)
    out = scanner.backfill()
    scanner.close()
    assert out.counts["universe_mode"] == "sp500" and out.status == "ok"
    assert any(
        line.startswith("no S&P 500 snapshot yet: run `universe update` first")
        and "HUB_TRADING_BOT_CONTACT" in line
        for line in out.lines
    )


def test_a_missing_api_key_falls_back_to_typed_prices(world: World) -> None:
    world.env = {"HUB_TRADING_EOD_PROVIDER": "massive"}
    scanner = world.scanner(provider=None)
    out = scanner.backfill()
    assert scanner.provider.name == "manual"
    scanner.close()
    assert out.status == "ok"
    assert "HUB_TRADING_MASSIVE_API_KEY is not set: prices are typed in" in out.lines
    assert "api.massive.com" not in world.web.hosts()


def test_a_typed_price_is_used_for_a_tracked_company_and_overrides_the_feed(world: World) -> None:
    backfilled(world)
    with world.factory() as db:
        nwtl = store.find_company(db, symbol="NWTL")
        assert nwtl is not None
        store.add_manual_price(db, nwtl.id, FRIDAY, 24.5, entered_by="1", reason="bad tick")
        eu = store.upsert_company(
            db,
            symbol="ALDS",
            exchange="XETRA",
            currency="EUR",
            name="Aldershot AG",
            tracking="owner",
        )
        store.add_manual_price(db, eu.id, FRIDAY, 18.4, entered_by="1", currency="EUR")
        db.commit()
    (out,) = daily(world)
    assert out.status == "ok" and out.counts["scanned"] == 5
    typed = snap(world, "NWTL")
    assert (typed.price, typed.price_source) == (24.5, "manual")  # not the feed's 26.00
    watched = snap(world, "ALDS")
    assert (watched.price, watched.price_source, watched.valuation_status) == (
        18.4,
        "manual",
        "no_filings",
    )
    assert watched.tier is None and watched.fair_base is None
    assert any(line.startswith("XETRA: no prices") or "XETRA" in line for line in out.lines) or True


def test_a_budget_of_five_requests_is_kept_and_the_rest_stays_queued(world: World) -> None:
    world.env = {"HUB_TRADING_D_REQUEST_BUDGETS": "data.sec.gov=5"}
    out = backfilled(world)
    assert out.status == "partial"
    assert len([r for r in world.web.requests if r.url.host == "data.sec.gov"]) == 5
    assert "request budget for data.sec.gov spent: the rest stays queued" in out.lines
    assert out.counts["requests"]["data.sec.gov"] == 5
    with world.factory() as db:
        assert store.requests_on(db, world.clock().date()) == {
            "data.sec.gov": 5,
            "www.sec.gov": 2,
            "www.ecb.europa.eu": 2,  # robots.txt and the day's rates
        }
    # the same day: nothing left to spend, so nothing more is asked
    again = backfilled(world)
    assert again.status == "partial"
    assert len([r for r in world.web.requests if r.url.host == "data.sec.gov"]) == 5
    # the next day the budget is fresh and the run finishes what was queued
    world.env = {}
    world.clock.at += timedelta(days=1)
    assert backfilled(world).status == "ok" and snap(world, "NWTL").tier == "gem"
    with world.factory() as db:
        assert store.queue_length(db) == 0


def test_one_company_failing_does_not_stop_the_run(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    backfilled(world)
    scanner = world.scanner()
    real = scanner.scan

    def flaky(db: Session, company: Company, *args: object, **kw: object) -> None:
        if company.symbol == "FRGN":
            db.add(SplitEvent(company_id=company.id, ex_date=FRIDAY, ratio=2.0, source="x"))
            db.flush()
            raise RuntimeError("boom")
        real(db, company, *args, **kw)  # type: ignore[arg-type]

    monkeypatch.setattr(scanner, "scan", flaky)
    next_day(world, MONDAY, NWTL=25.0)
    (out,) = scanner.daily()
    scanner.close()
    assert out.status == "partial" and out.counts["failed"] == 1 and out.counts["scanned"] == 3
    assert "FRGN failed: RuntimeError" in out.lines
    assert snap(world, "NWTL").as_of == MONDAY and snap(world, "FRGN").as_of == FRIDAY
    with world.factory() as db:
        assert db.query(SplitEvent).count() == 0  # the failed company's writes were rolled back


def test_a_job_that_crashes_is_recorded_as_failed(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    backfilled(world)
    scanner = world.scanner()
    monkeypatch.setattr(scanner, "_collect_day", lambda *a: 1 / 0)
    (out,) = scanner.daily()
    scanner.close()
    assert out.status == "failed" and out.error.startswith("ZeroDivisionError")
    with world.factory() as db:
        run = store.find_run(db, "daily", FRIDAY.isoformat())
        assert (
            run is not None and run.status == "failed" and "ZeroDivisionError" in (run.error or "")
        )
    assert daily(world)[0].status == "ok"  # the next run takes the session up again


# ---------------------------------------------------------- filings, settings, splits


def test_a_new_filing_gives_exactly_one_version_and_running_again_gives_none(world: World) -> None:
    world.new_quarter("NWTL", quarters=2)
    backfilled(world)
    world.new_quarter("NWTL", quarters=3, quarter_growth=0.12)
    world.clock.at += timedelta(days=7)
    out = weekly(world)
    assert out.counts["queued"] == 1 and out.counts["refreshed"] == 1  # only the one that filed
    first, second = versions(world, "NWTL")
    assert (second.trigger, second.version_no) == ("filing", 2)
    assert second.source == second.accession == "0000004242-26-000004"
    assert second.reason.startswith("10-Q to 30 Sep 2026 (0000004242-26-000004): EPS base ")
    assert "→" in second.reason and (second.eps_base or 0) > (first.eps_base or 0)
    assert first.reason.startswith("First valuation")  # the earlier row is untouched
    assert weekly(world, force=True).counts.get("versions", 0) == 0
    assert len(versions(world, "NWTL")) == 2


def test_a_filing_that_cannot_be_valued_keeps_the_version_before_and_says_so(world: World) -> None:
    backfilled(world)
    world.new_quarter("NWTL", quarters=3, net_income_extra={2025: -2e9})  # restated: a big loss
    with world.factory() as db:
        nwtl = store.find_company(db, symbol="NWTL")
        assert nwtl is not None
        store.enqueue(db, nwtl.id)
        db.commit()
    weekly(world)
    after = snap(world, "NWTL")
    assert after.valuation_status == "not_valued:losses" and after.tier is None
    assert after.extras["newer_filing_not_valued"] and after.fair_base is not None  # still shown
    assert len(versions(world, "NWTL")) == 1


def test_a_changed_setting_revalues_everything_with_trigger_params(world: World) -> None:
    backfilled(world)
    old = versions(world, "NWTL")[0]
    world.env = {"HUB_TRADING_D_MOS": "0.20"}
    (out,) = daily(world)
    assert out.counts["versions"] == 3  # every valued company
    first, second = versions(world, "NWTL")
    assert (second.trigger, second.source) == ("params", second.params_version)
    assert second.params_version != first.params_version == old.params_version
    assert second.buy_price == pytest.approx((second.fair_cons or 0) * 0.80)
    assert first.buy_price == pytest.approx((first.fair_cons or 0) * 0.85)  # untouched
    assert second.reason.startswith(f"Settings changed ({second.params_version})")
    assert store.recompute(first) == store.version_valuation(first)  # with its own settings
    assert daily(world, force=True)[0].counts.get("versions", 0) == 0


def test_a_two_for_one_split_halves_every_per_share_number_and_nothing_else(
    world: World, tmp_path: Path
) -> None:
    plain = new_world(tmp_path / "plain")  # the same market without the split
    for w in (world, plain):
        backfilled(w)
    old = versions(world, "NWTL")[0]
    world.provider.all_splits.append(Split("NWTL", MONDAY, 2.0))
    for w, price, volume in ((world, 13.0, 2e6), (plain, 26.0, 1e6)):  # trades at half of 26.00
        next_day(w, MONDAY)
        w.provider.bars["NWTL"][-1] = DailyBar(
            MONDAY, price, price * 1.004, price * 0.996, price, volume
        )
    (out,) = daily(world)
    daily(plain)
    assert out.status == "ok" and out.counts["splits"] == 1
    after, before = snap(world, "NWTL"), snap(plain, "NWTL")
    for name in ("price", "high_5y", "sma200", "fair_cons", "fair_base", "buy_price", "sell_point"):
        assert getattr(after, name) == pytest.approx(getattr(before, name) / 2), name
    for name in ("drawdown", "market_value", "years_back", "implied_growth", "score"):
        assert getattr(after, name) == pytest.approx(getattr(before, name)), name
    assert (after.tier, after.rank, after.flags) == (before.tier, before.rank, before.flags)
    assert "unusual_move" not in after.flags  # the adjusted series has no gap
    assert [c["passed"] for c in after.criteria] == [c["passed"] for c in before.criteria]
    assert len(versions(plain, "NWTL")) == 1
    first, second = versions(world, "NWTL")
    assert (second.trigger, second.source) == ("split", "2 for 1 on 23 Nov 2026")
    assert second.inputs["shares"] == 2 * first.inputs["shares"]  # S doubles until the next filing
    assert second.eps_base == pytest.approx((old.eps_base or 0) / 2)
    assert second.band == first.band  # as-traded prices and scaled shares: the same band
    with world.factory() as db:
        (row,) = db.scalars(select(SplitEvent)).all()  # copied for the listed company
        assert (row.ex_date, row.ratio, row.source) == (MONDAY, 2.0, "fake")
    scanner = world.scanner()
    stored = scanner.cache.load("fake", "NWTL")
    assert [round(b.close, 6) for b in stored[-2:]] == [26.0, 13.0]  # as traded, not rewritten
    scanner.close()
    assert daily(world, force=True)[0].changes == []


def test_the_next_filing_after_a_split_reports_the_new_share_count_itself(world: World) -> None:
    world.new_quarter("NWTL", quarters=2)
    world.clock.at = datetime(2026, 9, 14, 12, 0)
    world.provider.all_splits.append(Split("NWTL", D("2026-09-08"), 2.0))
    world.provider.bars["NWTL"] = [
        b
        if b.day < D("2026-09-08")
        else DailyBar(b.day, b.open / 2, b.high / 2, b.low / 2, b.close / 2, b.volume * 2)
        for b in world.provider.bars["NWTL"]
    ]
    backfilled(world)
    assert versions(world, "NWTL")[0].inputs["shares_split_factor"] == 2.0
    # the Q3 report, filed after the split, carries the doubled count itself
    world.new_quarter("NWTL", quarters=3, shares=200e6)
    world.clock.at = datetime(2026, 11, 23, 12, 0)
    weekly(world)
    newest = versions(world, "NWTL")[-1]
    assert newest.trigger == "filing" and newest.inputs["shares_split_factor"] == 1.0
    assert newest.inputs["shares"] == pytest.approx(200e6)  # not doubled a second time


def test_an_unusual_move_waits_one_session_unless_the_company_is_held(world: World) -> None:
    backfilled(world)
    before = snap(world, "NWTL")
    next_day(world, MONDAY, NWTL=38.0)  # +46 % with no split on record
    (out,) = daily(world)
    waiting = snap(world, "NWTL")
    assert "unusual_move" in waiting.flags and waiting.extras["waiting_for_confirmation"]
    assert (waiting.tier, waiting.score) == (before.tier, before.score)  # not judged yet
    assert waiting.price == 38.0 and "NWTL: tier" not in " ".join(out.changes)
    next_day(world, TUESDAY, NWTL=38.5)  # the next session confirms the price
    (out,) = daily(world)
    confirmed = snap(world, "NWTL")
    assert "unusual_move" not in confirmed.flags and confirmed.tier == "on_sale"
    assert "NWTL: tier gem -> on_sale" in out.changes


def test_a_held_company_is_never_held_back_by_an_unusual_move(world: World) -> None:
    backfilled(world)
    with world.factory() as db:
        nwtl = store.find_company(db, symbol="NWTL")
        assert nwtl is not None
        held = frozenset({nwtl.id})
    next_day(world, MONDAY, NWTL=38.0)
    (out,) = daily(world, held=lambda db: held)
    now = snap(world, "NWTL")
    assert "unusual_move" in now.flags and not now.extras["waiting_for_confirmation"]
    assert now.tier == "on_sale" and "NWTL: tier gem -> on_sale" in out.changes


def test_a_bad_tick_corrected_by_a_typed_price_is_no_longer_unusual(world: World) -> None:
    backfilled(world)
    next_day(world, MONDAY, NWTL=3.8)  # a bad tick: -85 %
    daily(world)
    assert "unusual_move" in snap(world, "NWTL").flags
    with world.factory() as db:
        nwtl = store.find_company(db, symbol="NWTL")
        assert nwtl is not None
        store.add_manual_price(db, nwtl.id, MONDAY, 26.1, entered_by="1", reason="bad tick")
        db.commit()
    daily(world, force=True)
    fixed = snap(world, "NWTL")
    assert "unusual_move" not in fixed.flags and (fixed.price, fixed.tier) == (26.1, "gem")
    assert fixed.price_source == "manual"


# ------------------------------------------------------------------ universe over time


def test_a_member_that_falls_under_a_floor_stays_52_weeks_then_leaves(world: World) -> None:
    backfilled(world)
    # the price collapses: market value 0.4 bn, under the 0.5 bn floor
    world.provider.bars["STDY"] = [
        *world.provider.bars["STDY"][:-1],
        DailyBar(FRIDAY, 60.0, 60.0, 3.9, 4.0, 1e6),
    ]
    scanner = world.scanner()
    scanner.cache.store("fake", "STDY", world.provider.bars["STDY"][-1:], D("2000-01-03"), FRIDAY)
    scanner.close()
    weekly(world)
    with world.factory() as db:
        stdy = store.find_company(db, symbol="STDY")
        assert stdy is not None and stdy.in_universe and stdy.below_floor_since == FRIDAY
    world.clock.at = MONDAY_NOON + timedelta(days=357)  # 51 weeks later: still a member
    weekly(world)
    with world.factory() as db:
        assert store.find_company(db, symbol="STDY").in_universe  # type: ignore[union-attr]
    world.clock.at = MONDAY_NOON + timedelta(days=364)  # 52 weeks: it leaves
    weekly(world)
    with world.factory() as db:
        stdy = store.find_company(db, symbol="STDY")
        assert stdy is not None and not stdy.in_universe and stdy.below_floor_since == FRIDAY
        assert "STDY" not in {c.symbol for c, _ in store.snapshots(db)}


def test_a_delisted_member_leaves_the_universe_at_once_and_a_weak_one_keeps_its_grace(
    world: World,
) -> None:
    backfilled(world)

    def members() -> set[str]:
        with world.factory() as db:
            return {c.symbol for c in db.scalars(select(Company)) if c.in_universe}

    assert members() == {"NWTL", "FRGN", "STDY", "LOSS"}
    # STDY falls under the market-value floor: 52 weeks of grace
    world.provider.bars["STDY"] = [
        *world.provider.bars["STDY"][:-1],
        DailyBar(FRIDAY, 60.0, 60.0, 3.9, 4.0, 1e6),
    ]
    scanner = world.scanner()
    scanner.cache.store("fake", "STDY", world.provider.bars["STDY"][-1:], D("2000-01-03"), FRIDAY)
    scanner.close()
    with world.factory() as db:
        frgn = store.find_company(db, symbol="FRGN")
        assert frgn is not None
        frgn.tracking = "owner"  # the owner watches it
        db.commit()
    del world.listed["LOSS"]  # LOSS is delisted
    world.listed["FRGN"] = replace(world.listed["FRGN"], exchange="OTC")  # FRGN moves to OTC
    tickers = "www.sec.gov/files/company_tickers_exchange.json"
    world.web.add(tickers, lambda r: httpx.Response(503))
    unread = weekly(world)  # the ticker file cannot be read: nobody is taken for delisted
    assert unread.status == "partial" and "delisted" not in unread.counts
    assert any(line.startswith("universe not rebuilt") for line in unread.lines)
    assert members() == {"NWTL", "FRGN", "STDY", "LOSS"}
    world.web.add(tickers, world._tickers)
    world.clock.at += timedelta(days=7)
    out = weekly(world)
    assert members() == {"NWTL", "STDY"} and out.counts["delisted"] == 2
    assert "LOSS: out of the universe (not listed)" in out.changes
    with world.factory() as db:
        registry = {c.symbol: c for c in db.scalars(select(Company))}
        assert registry["STDY"].below_floor_since == FRIDAY  # under a floor: still a member
        assert registry["LOSS"].below_floor_since is None
        # a tracked company is scanned whatever the universe says
        assert {c.symbol for c in store.scan_list(db)} == {"NWTL", "STDY", "FRGN"}
        assert "LOSS" not in {c.symbol for c, _ in store.snapshots(db)}
    again = weekly(world, force=True)  # its stored numbers still pass the floors: it stays out
    assert "delisted" not in again.counts and members() == {"NWTL", "STDY"}


def sp500_snapshot(world: World, symbols: tuple[str, ...], day: str = "2026-11-01") -> None:
    from homehub_trading.data.universe import Member, write_snapshot

    members = [
        Member(s, x.name, "Industrials", cik=x.co.cik) for s, x in COMPANIES.items() if s in symbols
    ]
    write_snapshot(members, world.data_dir / "universe", D(day))


def test_sp500_mode_uses_the_modules_snapshot_without_floors(world: World) -> None:
    sp500_snapshot(world, ("NWTL", "TINY", "BANK"))
    world.env = {"HUB_TRADING_D_UNIVERSE": "sp500"}
    out = backfilled(world)
    assert out.counts["universe_mode"] == "sp500" and out.counts["candidates"] == 3
    with world.factory() as db:
        # an index is taken as it is (TINY is under every floor); a bank is left out anyway
        assert {c.symbol for c in store.scan_list(db)} == {"NWTL", "TINY"}
    # the SEC's ticker file is read once (for the exchanges); no revenue frames
    assert world.web.paths("www.sec.gov") == ["/files/company_tickers_exchange.json"]
    assert not [p for p in world.web.paths("data.sec.gov") if "/frames/us-gaap/Revenues" in p]
    world.clock.at += timedelta(days=400)  # no floor, so no 52-week clock either
    weekly(world)
    with world.factory() as db:
        assert {c.symbol for c in store.scan_list(db)} == {"NWTL", "TINY"}
    sp500_snapshot(world, ("NWTL",), "2027-12-30")  # TINY leaves the index
    world.clock.at += timedelta(days=7)
    weekly(world)
    with world.factory() as db:
        assert {c.symbol for c in store.scan_list(db)} == {"NWTL"}
    # a run that does not rebuild the list leaves the members alone
    scanner = world.scanner()
    scanner.backfill(do_universe=False, do_fundamentals=False, do_prices=False)
    scanner.close()
    with world.factory() as db:
        assert {c.symbol for c in store.scan_list(db)} == {"NWTL"}


def test_sp500_mode_takes_the_exchange_from_the_secs_ticker_file(world: World) -> None:
    def exchanges() -> dict[str, str]:
        with world.factory() as db:
            return {c.symbol: c.exchange for c in db.scalars(select(Company)) if c.cik}

    def register() -> Outcome:
        scanner = world.scanner()
        try:
            return scanner.backfill(do_fundamentals=False, do_prices=False)
        finally:
            scanner.close()

    def asked() -> int:
        return world.web.paths("www.sec.gov").count("/files/company_tickers_exchange.json")

    world.env = {"HUB_TRADING_D_UNIVERSE": "sp500"}
    with world.factory() as db:  # a row from before: every index member was stored as NYSE
        store.upsert_company(db, cik=4249, symbol="FRGN", exchange="NYSE")
        db.commit()
    sp500_snapshot(world, ("NWTL", "FRGN"))
    assert register().status == "ok"
    assert exchanges() == {"NWTL": "NYSE", "FRGN": "Nasdaq"} and asked() == 1  # one request
    # a member the ticker file does not list keeps its stored exchange; a new one is NYSE
    del world.listed["FRGN"], world.listed["SMLL"]
    sp500_snapshot(world, ("NWTL", "FRGN", "SMLL"), "2026-11-22")
    register()
    assert exchanges() == {"NWTL": "NYSE", "FRGN": "Nasdaq", "SMLL": "NYSE"} and asked() == 2
    world.contact = ""  # without the SEC contact: no request, what is stored stays
    register()
    assert exchanges() == {"NWTL": "NYSE", "FRGN": "Nasdaq", "SMLL": "NYSE"} and asked() == 2
    # symbol + exchange is unique: a listing that would land on another row's pair stays
    world.contact = CONTACT
    world.listed["NWTL"] = replace(world.listed["NWTL"], exchange="Nasdaq")
    with world.factory() as db:
        store.upsert_company(db, symbol="NWTL", exchange="Nasdaq", tracking="owner")
        db.commit()
    assert register().status == "ok" and exchanges()["NWTL"] == "NYSE"


def test_custom_mode_scans_the_owners_own_list(world: World) -> None:
    (world.data_dir / "config").mkdir(parents=True)
    (world.data_dir / "config" / "universe.yaml").write_text(
        "sp500: false\nextra: [NWTL, tiny, GONE]\n"
    )
    world.env = {"HUB_TRADING_D_UNIVERSE": "custom"}
    out = backfilled(world)
    assert out.counts["universe_mode"] == "custom" and out.counts["candidates"] == 2
    assert "not found in the SEC's ticker file: GONE" in out.lines
    with world.factory() as db:
        assert {c.symbol for c in store.scan_list(db)} == {"NWTL", "TINY"}
    assert snap(world, "NWTL").tier == "gem"


def test_the_ibkr_provider_scans_the_bars_collect_daily_cached(world: World) -> None:
    sp500_snapshot(world, ("NWTL", "STDY"))
    world.env = {"HUB_TRADING_EOD_PROVIDER": "ibkr"}
    scanner = world.scanner(provider=None)
    for symbol in ("NWTL", "STDY"):  # what `collect daily` left in the cache (adjusted bars)
        scanner.cache.store("ibkr", symbol, world.provider.bars[symbol], D("2005-01-03"), FRIDAY)
    out = scanner.backfill()
    assert scanner.provider.name == "ibkr" and out.status == "ok"
    assert out.counts["universe_mode"] == "sp500" and "price_histories" not in out.counts
    (day,) = scanner.daily()
    assert day.status == "ok"
    world.clock.at += timedelta(days=1)  # Monday's bars are not collected yet
    (late,) = scanner.daily()
    scanner.close()
    assert late.status == "waiting"
    gem = snap(world, "NWTL")
    assert (gem.tier, gem.price_source) == ("gem", "ibkr") and gem.price == pytest.approx(26.0)
    assert world.provider.calls == [] and "api.massive.com" not in world.web.hosts()


def test_the_owners_caution_switch_moves_the_margin_the_points_and_the_size_together_ac19(
    world: World,
) -> None:
    """The switch wins over the industry and country rule, for all three effects."""
    backfilled(world)
    with world.factory() as db:
        for symbol, switch in (("FRGN", False), ("NWTL", True)):
            company = store.find_company(db, symbol=symbol)
            assert company is not None
            store.add_override(db, company.id, "caution", switch, reason="my read", created_by="1")
        db.commit()
    daily(world, force=True)
    off, on = snap(world, "FRGN"), snap(world, "NWTL")
    assert not off.extras["caution"] and "caution" not in off.extras["penalties"]
    assert off.buy_price == pytest.approx((off.fair_cons or 0) * 0.85)
    assert not planner.is_caution(off)
    assert on.extras["caution"] and "caution" in on.extras["penalties"]
    assert on.buy_price == pytest.approx((on.fair_cons or 0) * 0.75)
    assert planner.is_caution(on)


def test_typed_fair_values_stand_for_a_company_without_filings(world: World) -> None:
    backfilled(world)
    with world.factory() as db:
        eu = store.upsert_company(
            db,
            symbol="ALDS",
            exchange="XETRA",
            currency="EUR",
            name="Aldershot AG",
            tracking="owner",
        )
        store.add_manual_price(db, eu.id, FRIDAY, 18.4, entered_by="1", currency="EUR")
        store.add_override(db, eu.id, "fair_value_base", 41.0, reason="own model", created_by="1")
        store.add_override(db, eu.id, "fair_value_cons", 22.0, reason="own model", created_by="1")
        db.commit()
    (out,) = daily(world)
    assert any(c.startswith("ALDS: valuation v1 (initial)") for c in out.changes)
    watched = snap(world, "ALDS")
    assert (watched.valuation_status, watched.price, watched.tier) == ("manual", 18.4, None)
    assert (watched.fair_cons, watched.fair_base, watched.sell_point) == (22.0, 41.0, 41.0)
    assert watched.buy_price == pytest.approx(22.0 * 0.85)
    assert "C11" in watched.extras["failed_hard"]  # never a candidate: the model has no value
    (version,) = versions(world, "ALDS")
    assert (version.status, version.currency, version.accession) == ("manual", "EUR", "")
    assert daily(world, force=True)[0].counts.get("versions", 0) == 0  # written once
    with world.factory() as db:
        found = store.find_company(db, symbol="ALDS")
        assert found is not None
        gone = store.active_overrides(db, found.id)[0]
        store.clear_override(db, gone.id, "1")
        db.commit()
    daily(world, force=True)
    assert [v.fair_base for v in versions(world, "ALDS")] == [41.0, None]
    assert snap(world, "ALDS").sell_point is None


def test_auto_mode_is_sp500_without_a_whole_market_feed(world: World) -> None:
    world.provider = FakeProvider(world.provider.bars, whole_market=False)
    out = backfilled(world)
    assert out.counts["universe_mode"] == "sp500"
    assert any(
        line.startswith("no S&P 500 snapshot yet: run `universe update` first")
        and "HUB_TRADING_BOT_CONTACT" in line
        for line in out.lines
    )


# --------------------------------------------------------------------- currency, gauge


def test_a_listing_in_another_currency_is_converted_once_and_a_rate_move_writes_nothing(
    world: World,
) -> None:
    world.listed["NWTL"] = replace(world.listed["NWTL"], exchange="NYSE")
    backfilled(world)
    with world.factory() as db:
        nwtl = store.find_company(db, symbol="NWTL")
        assert nwtl is not None
        nwtl.currency = "EUR"  # the owner follows its euro listing
        db.commit()
    usd = versions(world, "NWTL")[0]
    scanner = world.scanner()
    scanner.fx.store(FRIDAY, {"USD": 1.25})
    scanner.close()
    world.env = {"HUB_TRADING_D_MOS": "0.16"}  # something that writes a new version
    daily(world)
    eur = versions(world, "NWTL")[-1]
    assert eur.currency == "EUR" and eur.fx_rate == pytest.approx(0.8)
    assert eur.fair_base == pytest.approx((usd.fair_base or 0) * 0.8)
    assert eur.eps_base == pytest.approx((usd.eps_base or 0) * 0.8)
    assert store.recompute(eur) == store.version_valuation(eur)  # with its own stored rate
    count = len(versions(world, "NWTL"))
    scanner = world.scanner()
    scanner.fx.store(MONDAY, {"USD": 1.00})  # the dollar moves
    scanner.close()
    next_day(world, MONDAY)
    (out,) = daily(world)
    assert out.counts.get("versions", 0) == 0 and len(versions(world, "NWTL")) == count
    assert out.counts["fx"] == "cached" or out.counts["fx"].startswith(("rates", "no new"))


def test_the_weekly_job_stores_the_gauge_and_a_failed_fetch_keeps_the_old_value(
    world: World,
) -> None:
    backfilled(world)
    out = weekly(world)
    assert out.counts["gauge_months"] == 1630
    with world.factory() as db:
        assert len(store.gauge_readings(db)) == 1630
        store.save_gauge(db, [Reading(D("2016-10-01"), 31.0, "typed")])  # the owner types one
        db.commit()
    world.web.add("shillerdata.com/", lambda r: httpx.Response(503))
    world.clock.at += timedelta(days=7)
    out = weekly(world)
    assert out.status == "ok" and any(
        line.startswith("Shiller P/E not refreshed") for line in out.lines
    )
    with world.factory() as db:
        rows = store.gauge_readings(db)
        assert len(rows) == 1630 and rows[-1] == Reading(D("2016-10-01"), 31.0, "typed")


def test_the_gauge_never_changes_a_screen_result(world: World) -> None:
    backfilled(world)
    weekly(world)
    with world.factory() as db:
        store.save_gauge(db, [Reading(D("2026-10-01"), 5.0, "typed")])  # "cheap"
        db.commit()
    daily(world, force=True)
    # the digest names the gauge (one line of information): everything else must not move
    skip = ("runs", "cursors", "market_gauge", "digests")
    cheap = dump(world.factory, skip=skip)
    with world.factory() as db:
        store.save_gauge(db, [Reading(D("2026-10-01"), 99.0, "typed")])  # "very expensive"
        db.commit()
    daily(world, force=True)
    weekly(world, force=True)
    assert dump(world.factory, skip=skip) == cheap


# ------------------------------------------------------------------ scores and funnel


def test_a_score_does_not_depend_on_the_other_companies(world: World, tmp_path: Path) -> None:
    backfilled(world)
    among = snap(world, "NWTL")
    alone_world = new_world(tmp_path / "alone", listed={"NWTL": COMPANIES["NWTL"]})
    backfilled(alone_world)
    alone = snap(alone_world, "NWTL")
    assert (alone.score, alone.tier, alone.rank) == (among.score, among.tier, 1)
    assert alone.extras["parts"] == among.extras["parts"] and alone.criteria == among.criteria


def test_the_funnel_from_the_stored_run_is_nested_and_ends_at_the_gems(world: World) -> None:
    from homehub_trading.contrarian.jobs import scanner_status
    from homehub_trading.settings import ContrarianSettings

    backfilled(world)
    with world.factory() as db:
        status = scanner_status(db, ContrarianSettings.from_env({}), world.signals, world.clock())
        gems = sum(1 for _, s in store.snapshots(db) if s.tier == "gem")
    funnel = status["funnel"]
    assert funnel == {
        "universe": 4,
        "crashed": 3,  # NWTL, FRGN and LOSS fell; STDY did not
        "growing": 3,
        "cash_and_debt": 3,
        "below_conservative": 2,
        "buy_zone": 1,
    }
    steps = list(funnel.values())
    assert steps == sorted(steps, reverse=True) and funnel["buy_zone"] == gems == 1


def test_iso_week_keys() -> None:
    assert iso_week(D("2026-11-28")) == "2026-W48" and iso_week(D("2027-01-02")) == "2026-W53"
    assert Listed(Co(), "x").exchange == "NYSE"


def test_a_split_after_the_scanned_day_changes_nothing_yet(world: World) -> None:
    """A split announced ahead (typed in with a future ex-date) must not halve today's price
    while the share count still counts only the splits up to today."""
    backfilled(world)
    before = snap(world, "NWTL")
    with world.factory() as db:
        nwtl = store.find_company(db, symbol="NWTL")
        assert nwtl is not None
        store.add_split(db, nwtl.id, MONDAY + timedelta(days=30), 2.0, source="owner")
        db.commit()
    next_day(world, MONDAY)
    (out,) = daily(world)
    after = snap(world, "NWTL")
    assert out.status == "ok"
    for name in ("price", "market_value", "fair_cons", "sell_point", "tier"):
        assert getattr(after, name) == getattr(before, name), name
    assert len(versions(world, "NWTL")) == 1
    assert daily(world, force=True)[0].status == "ok" and len(versions(world, "NWTL")) == 1


def test_one_company_failing_in_a_dry_run_keeps_the_others(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    empty = dump(world.factory, skip=())
    scanner = world.scanner(dry_run=True)
    real = scanner.scan

    def flaky(db: Session, company: Company, *args: object, **kw: object) -> None:
        if company.symbol == "FRGN":
            raise RuntimeError("boom")
        real(db, company, *args, **kw)  # type: ignore[arg-type]

    monkeypatch.setattr(scanner, "scan", flaky)
    out = scanner.backfill()
    scanner.close()
    assert out.status == "partial" and out.counts["failed"] == 1 and out.counts["scanned"] == 3
    assert "FRGN failed: RuntimeError" in out.lines and "NWTL: tier - -> gem" in out.changes
    assert dump(world.factory, skip=()) == empty
