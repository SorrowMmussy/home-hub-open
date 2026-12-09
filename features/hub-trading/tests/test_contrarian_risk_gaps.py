"""Sleeve D's risk rules at their edges.

- through the daily job: TB2, TB3 and TB5 built from the filings of a held company.
- no route, request body or command can set a stage or ignore the stop.
- the kill switch at exactly 25 % under the peak, and just under it.
- the JSON paper ledger with a D budget, and the budgets of the other sleeves.
- ``paper status`` prints one D line when the database is reachable.
- the take-profit check at exactly 20 % in profit.

Every company, filing and price here is made up.
"""

import argparse
import json
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, get_args

import pytest
from fastapi.routing import APIRoute
from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import Session, sessionmaker

from homehub_trading.contrarian import (
    actions,
    api,
    book,
    follow,
    lifecycle,
    planner,
    schemas,
    store,
)
from homehub_trading.contrarian.book import Context
from homehub_trading.contrarian.facts import company_facts
from homehub_trading.contrarian.models import Company, Snapshot
from homehub_trading.contrarian.params import LifecycleParams
from homehub_trading.contrarian.valuation import OVERRIDE_FIELDS, Override
from homehub_trading.data.edgar import parse_companyfacts
from homehub_trading.data.fundamentals import Fundamentals
from homehub_trading.settings import SignalsSettings
from tests import dbook
from tests.dbook import FIRST_BUY, FRIDAY, alerts, cash, ctx, scene, sell, set_price
from tests.dcompany import PARAMS, build
from tests.dfakes import to_companyfacts
from tests.dworld import COMPANIES, World
from tests.test_cli_signals import data_dir  # noqa: F401 (fixture)
from tests.test_contrarian_book import tp_series

D = date.fromisoformat
LP = LifecycleParams()


# ------------------------------------------------- thesis breaks through the daily job

MONDAY = D("2026-11-23")
Q1_FILED, Q2_FILED, Q3_FILED = D("2026-05-05"), D("2026-08-05"), D("2026-11-05")
OPENED_AFTER_Q1 = D("2026-06-01")  # the position was opened on the 10-Q of the first quarter
OPENED_AFTER_Q2 = D("2026-09-01")
KNOWN = D("2026-11-24")  # what the daily run of Monday's session knows (the clock's date)


@pytest.fixture
def world(factory: sessionmaker[Session], tmp_path: Path) -> World:
    return World(factory, tmp_path / "data")


def northwind() -> Fundamentals:
    """Northwind Tools' filings: ten 10-Ks to 2025 and the 10-Qs of 2026 to September."""
    return build(COMPANIES["NWTL"].co)


def this_year(f: Fundamentals, filed: set[date], **changes: Any) -> Fundamentals:
    """The same filings with the running year's figures of the 10-Qs filed on ``filed``
    changed (the year-ago comparatives in those 10-Qs stay)."""
    interims = [
        replace(q, **changes) if q.filed in filed and q.end.year == 2026 else q
        for q in f.interim_versions
    ]
    return replace(f, interim_versions=interims)


def balance_at(f: Fundamentals, filed: date, **changes: Any) -> Fundamentals:
    """The same filings with the balance sheet of the filing on ``filed`` changed."""
    rows = [replace(b, **changes) if b.filed == filed else b for b in f.balance_versions]
    return replace(f, balance_versions=rows)


def published(world: World, f: Fundamentals) -> Fundamentals:
    """Put ``f`` on the fake SEC as Northwind's companyfacts; returns it as the job reads it."""
    body = to_companyfacts(f)
    world.web.add(f"data.sec.gov/api/xbrl/companyfacts/CIK{f.cik:010d}.json", body)
    return parse_companyfacts(body, f.symbol)


def run_held(world: World, f: Fundamentals, opened: date) -> Company:
    """Backfill with these filings, record a first buy on ``opened``, then run the daily job
    on Monday's session. Returns Northwind as it stands after the run."""
    published(world, f)
    scanner = world.scanner()
    try:
        scanner.backfill()
    finally:
        scanner.close()
    with world.factory() as db:
        company = store.find_company(db, symbol="NWTL")
        assert company is not None
        dbook.buy(db, world.ctx(), company, day=opened, price=26.0)
        db.commit()
    last = {s: bars[-1].close for s, bars in world.provider.bars.items()}
    world.add_session(MONDAY, last)
    world.clock.at = datetime(2026, 11, 24, 12)
    scanner = world.scanner()
    try:
        (out,) = scanner.daily()
    finally:
        scanner.close()
    assert out.status == "ok", out.lines
    with world.factory() as db:
        found = store.find_company(db, symbol="NWTL")
        assert found is not None
        db.expunge(found)
        return found


def signal_of(world: World, company: Company) -> tuple[str | None, str]:
    with world.factory() as db:
        return planner.stage_of(db.get(Snapshot, company.id))


def break_alerts(world: World) -> list[str]:
    with world.factory() as db:
        return [a.text for a in alerts(db, "thesis_break")]


def test_tb2_two_filings_of_negative_free_cash_flow_break_the_thesis_ac27(world: World) -> None:
    """Free cash flow (last 12 months) was positive at entry (the first quarter's 10-Q) and
    turns negative in the second and the third quarter's 10-Q."""
    f = this_year(northwind(), {Q2_FILED, Q3_FILED}, operating_cash_flow=-2_000e6)
    company = run_held(world, f, OPENED_AFTER_Q1)
    assert signal_of(world, company) == ("sell_signal", "thesis_break")
    lines = break_alerts(world)
    assert len(lines) == 1 and "free cash flow negative two filings in a row" in lines[0]


def test_tb2_one_filing_of_negative_free_cash_flow_is_not_a_break_ac27(world: World) -> None:
    f = this_year(northwind(), {Q3_FILED}, operating_cash_flow=-2_000e6)
    company = run_held(world, f, OPENED_AFTER_Q1)
    assert signal_of(world, company) == ("held", "")
    assert break_alerts(world) == []


def test_tb2_needs_positive_free_cash_flow_at_entry_ac27(world: World) -> None:
    """Bought after the second quarter's 10-Q, when free cash flow was negative already."""
    f = this_year(northwind(), {Q2_FILED, Q3_FILED}, operating_cash_flow=-2_000e6)
    company = run_held(world, f, OPENED_AFTER_Q2)
    assert signal_of(world, company) == ("held", "")
    assert break_alerts(world) == []


def leverage(f: Fundamentals, times: float) -> Fundamentals:
    """The third quarter's balance sheet with no cash and debt of ``times`` the EBITDA of the
    last 12 months, exactly (a multiple of 4 is exact in binary)."""
    facts = company_facts(published_view(f), [], PARAMS.valuation)
    assert facts.ebitda is not None and facts.ebitda > 0
    return balance_at(f, Q3_FILED, cash=0.0, total_debt=times * facts.ebitda)


def published_view(f: Fundamentals) -> Any:
    """``f`` as the job reads it back from the companyfacts JSON, on the day it knows."""
    return parse_companyfacts(to_companyfacts(f), f.symbol).asof(KNOWN, max_years=12)


def test_tb3_net_debt_over_four_times_ebitda_breaks_the_thesis_ac27(world: World) -> None:
    f = leverage(northwind(), 4.0 * 1.01)
    company = run_held(world, f, OPENED_AFTER_Q1)
    assert signal_of(world, company) == ("sell_signal", "thesis_break")
    lines = break_alerts(world)
    assert len(lines) == 1 and "net debt is 4.0 times EBITDA (over 4)" in lines[0]


@pytest.mark.parametrize("times", [4.0, 3.5], ids=["exactly_4", "under_4"])
def test_tb3_net_debt_of_four_times_ebitda_or_less_is_not_a_break_ac27(
    world: World, times: float
) -> None:
    f = leverage(northwind(), times)
    facts = company_facts(published_view(f), [], PARAMS.valuation)
    assert facts.net_debt is not None and facts.ebitda is not None
    assert facts.net_debt / facts.ebitda == times  # the job sees exactly this ratio
    company = run_held(world, f, OPENED_AFTER_Q1)
    assert signal_of(world, company) == ("held", "")
    assert break_alerts(world) == []


LOSS = {"net_income": -3_000e6, "pretax_income": -3_000e6, "tax_expense": 0.0}


def test_tb5_two_filings_of_losses_break_the_thesis_ac27(world: World) -> None:
    """Normalized earnings (last 12 months) at or below zero in the second and the third
    quarter's 10-Q."""
    f = this_year(northwind(), {Q2_FILED, Q3_FILED}, **LOSS)
    company = run_held(world, f, OPENED_AFTER_Q1)
    assert signal_of(world, company) == ("sell_signal", "thesis_break")
    lines = break_alerts(world)
    assert len(lines) == 1
    assert "normalized earnings at or below zero two filings in a row" in lines[0]


def test_tb5_one_filing_of_losses_is_not_a_break_ac27(world: World) -> None:
    f = this_year(northwind(), {Q3_FILED}, **LOSS)
    company = run_held(world, f, OPENED_AFTER_Q1)
    assert signal_of(world, company) == ("held", "")
    assert break_alerts(world) == []


# ------------------------------------------------------- nothing can set a stage

BANNED = ("stage", "signal", "exit_due", "stop")  # a field or path that could set or clear one
NO_ACTION = ("ignore", "stage", "clear_stop", "unstop", "override_stop")


def models_in(annotation: Any) -> list[type[BaseModel]]:
    """Every pydantic model in a type: ``X | None``, ``list[X]``, ``Annotated[X, ...]``..."""
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return [annotation]
    return [m for arg in get_args(annotation) for m in models_in(arg)]


def all_fields(model: type[BaseModel], seen: set[type[BaseModel]] | None = None) -> set[str]:
    """The field names of a body and of every body nested in it."""
    seen = seen if seen is not None else set()
    if model in seen:
        return set()
    seen.add(model)
    names = set(model.model_fields)
    for info in model.model_fields.values():
        for inner in models_in(info.annotation):
            names |= all_fields(inner, seen)
    return names


def contrarian_routes() -> list[APIRoute]:
    routes = [r for r in api.router.routes if isinstance(r, APIRoute)]
    assert len(routes) >= 30  # the whole API, not an empty router
    return routes


def test_no_route_path_or_name_can_set_a_stage_or_ignore_the_stop_ac26() -> None:
    for route in contrarian_routes():
        path = route.path.lower()
        assert not [w for w in BANNED if w in path], route.path
        name = route.endpoint.__name__.lower()
        assert not [w for w in NO_ACTION if w in name], name


def test_no_request_body_or_query_has_a_stage_field_ac26() -> None:
    bodies = 0
    for route in contrarian_routes():
        for param in route.dependant.body_params:
            for model in models_in(param.field_info.annotation):
                bodies += 1
                fields = all_fields(model)
                assert not [f for f in fields if any(w in f.lower() for w in BANNED)], (
                    route.path,
                    sorted(fields),
                )
        params = [*route.dependant.query_params, *route.dependant.path_params]
        assert not [p.name for p in params if any(w in p.name.lower() for w in BANNED)]
    assert bodies >= 10  # transactions, plan, overrides, price, splits, ...


def test_every_schema_forbids_unknown_fields_so_a_stage_key_is_refused_ac26() -> None:
    models = [
        m
        for m in vars(schemas).values()
        if isinstance(m, type) and issubclass(m, BaseModel) and m.__module__ == schemas.__name__
    ]
    assert schemas.TransactionIn in models and schemas.CorrectIn in models
    for model in models:
        assert model.model_config.get("extra") == "forbid", model.__name__
        assert not [f for f in all_fields(model) if any(w in f.lower() for w in BANNED)]
    good = {"kind": "sell", "trade_date": "2026-11-23", "company_id": 1, "price": 16.0}
    schemas.TransactionIn.model_validate(good)
    for key, value in (("stage", "held"), ("signal", None), ("to_stage", "held")):
        with pytest.raises(ValidationError):
            schemas.TransactionIn.model_validate(good | {key: value})
        with pytest.raises(ValidationError):
            schemas.CorrectIn.model_validate({"reason": "typo", "record": good | {key: value}})


def test_no_override_field_is_a_stage_or_the_stop_ac26() -> None:
    assert not [f for f in OVERRIDE_FIELDS if any(w in f for w in BANNED)]
    for field in ("stage", "signal", "stop", "exit_due"):
        with pytest.raises(ValueError, match="unknown override field"):
            Override(field, "held")


def test_no_command_sets_a_stage_or_ignores_the_stop_ac26() -> None:
    from homehub_trading import cli_signals
    from homehub_trading.contrarian import cli as contrarian_cli

    words: list[str] = []

    def walk(parser: argparse.ArgumentParser) -> None:
        for action in parser._actions:
            words.extend(action.option_strings)
            if isinstance(action, argparse._SubParsersAction):
                for name, child in action.choices.items():
                    words.append(name)
                    walk(child)

    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command")
    cli_signals.add_parsers(sub)
    contrarian_cli.add_parser(sub)
    walk(parser)
    assert "contrarian" in words and "reset" in words  # the walk found the commands
    assert not [w for w in words if any(b in w for b in NO_ACTION)]


# ----------------------------------------------------- the kill switch at the edge


def peak_of_300(session: Session, c: Context) -> Company:
    """EUR 300 in, ten shares bought at 30.00 (no cash left): the sleeve is worth 300 at its
    peak on 13 November. Every price below moves it by exactly 10 x the price."""
    made = scene(session, price=30.0)
    cash(session, c, "cash_in", 300.0, day=FIRST_BUY)
    dbook.buy(session, c, made.company, quantity="10", price=30.0, day=FIRST_BUY)
    follow.sleeve_day(
        session, c, date(2026, 11, 13), 1.0, newest=False, offline=False, notes=follow.Notes()
    )
    assert book.sleeve(session, c).peak_eur == Decimal("300.00")
    return made.company


def close_at(session: Session, c: Context, company: Company, price: float) -> book.Sleeve:
    set_price(session, company, price)
    follow.sleeve_day(session, c, FRIDAY, 1.0, newest=True, offline=False, notes=follow.Notes())
    return book.sleeve(session, c)


@pytest.fixture
def c(tmp_path: Path) -> Context:
    return ctx(tmp_path)


def test_exactly_25_percent_under_the_peak_pauses_the_sleeve_ac28(
    session: Session, c: Context
) -> None:
    company = peak_of_300(session, c)
    assert c.signals.kill_by_sleeve == {}  # no setting: D's code default
    view = close_at(session, c, company, 22.50)  # 225.00 of 300.00
    assert book.drawdown(view) == Decimal("0.25") and view.paused
    assert [e.kind for e in book.risk_events(session)] == ["paused"]
    d = planner.plan_buy(session, c, company, 22.50).decision
    assert (d.allowed, d.rule) == (False, "kill_switch")


def test_24_99_percent_under_the_peak_does_not_pause_ac28(session: Session, c: Context) -> None:
    company = peak_of_300(session, c)
    view = close_at(session, c, company, 22.503)  # 225.03 of 300.00
    assert book.drawdown(view) == Decimal("0.2499") and not view.paused
    assert book.risk_events(session) == []
    assert planner.plan_buy(session, c, company, 22.503).decision.rule != "kill_switch"


def test_a_sale_is_allowed_while_paused_and_reset_d_clears_the_pause_ac28(
    session: Session, c: Context
) -> None:
    company = peak_of_300(session, c)
    assert close_at(session, c, company, 22.50).paused
    done = sell(session, c, company, price=22.50, quantity="4")
    assert done.risk_check == {"allowed": True, "rule": "ok", "reason": "exits are always allowed"}
    assert book.sleeve(session, c).paused  # a sale does not end the pause
    event = actions.risk_reset(session, c, "1")
    assert event is not None and (event.kind, event.by) == ("reset", "1")
    view = book.sleeve(session, c)
    assert not view.paused and view.peak_eur == view.equity_eur
    assert planner.plan_buy(session, c, company, 22.50).decision.rule != "kill_switch"


# ------------------------------------------- the JSON paper ledger and the budgets


def test_budgets_with_d_off_the_top_ac29() -> None:
    s = SignalsSettings(d_pct=0.2)
    shares = {k: s.budget(k) / s.capital_eur for k in ("A", "B", "C", "OH", "D")}
    assert shares == pytest.approx({"A": 0.238, "B": 0.231, "C": 0.231, "OH": 0.1, "D": 0.2})
    assert sum(shares.values()) == pytest.approx(1.0)


def test_budgets_without_d_are_the_defaults_ac29() -> None:
    for s in (SignalsSettings(), SignalsSettings.from_env({})):
        today = {k: s.budget(k) for k in ("A", "B", "C", "OH", "D")}
        assert today == pytest.approx(
            {"A": 30_600.0, "B": 29_700.0, "C": 29_700.0, "OH": 10_000.0, "D": 0.0}
        )


@pytest.mark.parametrize("d_pct", ["0.2", None], ids=["d_20", "d_unset"])
def test_the_json_paper_ledger_never_gets_a_d_book_ac29(
    data_dir: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    d_pct: str | None,
) -> None:
    from homehub_trading.cli_signals import make_live

    monkeypatch.delenv("HUB_TRADING_CAPITAL", raising=False)
    monkeypatch.delenv("HUB_TRADING_SPLIT", raising=False)
    monkeypatch.delenv("HUB_TRADING_OH_PCT", raising=False)
    if d_pct is None:
        monkeypatch.delenv("HUB_TRADING_D_PCT", raising=False)
    else:
        monkeypatch.setenv("HUB_TRADING_D_PCT", d_pct)
    live = make_live(SignalsSettings.from_env())
    ledger = live.load_ledger()
    expected = (
        {"A": 23_800.0, "B": 23_100.0, "C": 23_100.0, "OH": 10_000.0}
        if d_pct
        else {"A": 30_600.0, "B": 29_700.0, "C": 29_700.0, "OH": 10_000.0}
    )
    assert {s: b.equity_eur for s, b in ledger.books.items()} == pytest.approx(expected)
    ledger.save(live.ledger_path)
    saved = json.loads(live.ledger_path.read_text(encoding="utf-8"))
    assert "D" not in saved["books"] and set(saved["books"]) == {"A", "B", "C", "OH"}
    again = make_live(SignalsSettings.from_env()).load_ledger()  # loaded back from the file
    assert "D" not in again.books
    again.save(live.ledger_path)
    assert "D" not in json.loads(live.ledger_path.read_text(encoding="utf-8"))["books"]


# ---------------------------------------------------------- paper status: the one D line


def test_paper_status_prints_one_d_line_when_the_database_is_reachable(
    data_dir: Path,  # noqa: F811
    session: Session,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from homehub_trading.__main__ import main

    c = ctx(tmp_path)
    made = scene(session)
    cash(session, c, "cash_in", 500.0, day=FIRST_BUY)
    dbook.buy(session, c, made.company, quantity="10", price=30.0, day=FIRST_BUY)
    session.commit()
    monkeypatch.setenv("HUB_DATABASE_URL", f"sqlite:///{tmp_path / 'test.db'}")
    monkeypatch.setenv("HUB_TRADING_D_PCT", "0.13")
    assert main(["paper", "status"]) == 0
    out = capsys.readouterr().out
    d_lines = [line for line in out.splitlines() if line.startswith("[D]")]
    # 500 in, 300 spent on 10 shares that the snapshot prices at 30.10: 200 + 301 = 501
    assert d_lines == [
        "[D] equity EUR 501.00  cash EUR 200.00  peak EUR 501.00  "
        "1 positions (the owner's own records, not paper)"
    ]
    assert "[A]" in out  # the paper books are printed above it


def test_paper_status_has_no_d_line_without_sleeve_ds_tables(
    data_dir: Path,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from homehub_trading.__main__ import main

    monkeypatch.setenv("HUB_DATABASE_URL", f"sqlite:///{tmp_path / 'empty.db'}")
    monkeypatch.setenv("HUB_TRADING_D_PCT", "0.13")
    assert main(["paper", "status"]) == 0
    out = capsys.readouterr().out
    assert "[A]" in out and "[D]" not in out


# --------------------------------------------------- take profit at exactly 20 %


def test_the_take_profit_check_fires_at_exactly_20_percent_in_profit_ac19() -> None:
    """Volatile, after a spike, at resistance (the fixture of the book tests)."""
    gain = float(Decimal("120.00") / Decimal("100.00") - 1)  # as the follow-up computes it
    assert gain == 0.2
    hit = lifecycle.take_profit(tp_series(), gain, LP)
    assert hit is not None and hit.sessions == 10


@pytest.mark.parametrize("gain", [0.199, 0.19999, None])
def test_the_take_profit_check_does_not_fire_under_20_percent_ac19(gain: float | None) -> None:
    assert lifecycle.take_profit(tp_series(), gain, LP) is None
