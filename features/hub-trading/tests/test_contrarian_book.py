"""Sleeve D's book on the Hub database: the planner asks the risk
layer, recorded buys are saved with its verdict, corrections void and replace, splits give the
plan a new version, and the kill switch pauses the sleeve.

The scene is Northwind Tools (made up, see ``tests/dbook.py``): capital 20,000,
sleeve D at 13 %, a first entry at 30.10, planned position 294.91 in three tranches of 98.30.
"""

from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from homehub_trading.contrarian import (
    actions,
    book,
    follow,
    lifecycle,
    newsroom,
    planner,
    stages,
    store,
    views,
)
from homehub_trading.contrarian.actions import Invalid
from homehub_trading.contrarian.book import Context
from homehub_trading.contrarian.lifecycle import Break
from homehub_trading.contrarian.models import (
    Company,
    CompanyNews,
    Flag,
    Position,
    PositionPlan,
    Snapshot,
    SplitEvent,
    Transaction,
    ValuationVersion,
)
from homehub_trading.contrarian.params import LifecycleParams
from homehub_trading.data.bars import BarSeries
from tests import dbook
from tests.dbook import (
    FIRST_BUY,
    FRIDAY,
    NOW,
    PRICE,
    TODAY,
    TRANCHE,
    alerts,
    answers,
    buy,
    cash,
    count,
    ctx,
    held,
    scene,
    sell,
    set_price,
    stages_of,
)
from tests.series import make_series
from tests.test_contrarian_valuation import NORTHWIND

Dec = Decimal


@pytest.fixture
def c(tmp_path: Path) -> Context:
    return ctx(tmp_path)


def plan_rows(db: Session, company: Company) -> list[PositionPlan]:
    position = book.positions(db, company_id=company.id, open_only=False)[-1]
    return book.plan_rows(db, position.id)


def settle(db: Session, c: Context, company: Company, price: float, day: date = TODAY) -> None:
    """What the daily job does for one company at a new close: the snapshot, then the stages."""
    set_price(db, company, price, day)
    stages.apply(db, c, company, session=day, price=price)


def stage(db: Session, company: Company) -> tuple[str | None, str]:
    return planner.stage_of(db.get(Snapshot, company.id))


def open_flag(
    db: Session, company: Company, severity: str = "major", tag: str = "guidance"
) -> Flag:
    row = Flag(
        company_id=company.id,
        tag=tag,
        severity=severity,
        label="guidance cut",
        source="test",
        opened_at=NOW,
    )
    db.add(row)
    db.flush()
    return row


# ------------------------------------------------------------------- the planner


def test_the_planner_gives_the_plan_of_ac21(session: Session, c: Context) -> None:
    made = scene(session)
    p = planner.plan_buy(session, c, made.company, PRICE)
    assert p.tranche_no == 1 and p.has_budget
    assert (p.plan.planned_eur, p.plan.tranche_eur) == (Dec("294.91"), Dec("98.30"))
    assert p.plan.levels == (Dec("30.10"), Dec("25.585"), Dec("21.07"))
    assert p.plan.stop == Dec("16.555")
    assert (p.decision.allowed, p.decision.rule) == (True, "ok")
    assert p.quantity == Dec("98.30") / Dec("30.10")  # a rate of 1.0 in the scene
    assert round(p.worst_loss_pct_capital, 4) == 0.005


def test_the_planner_writes_nothing(session: Session, c: Context) -> None:
    made = held(session, c)
    other = scene(session, "OTHR", cik=77, name="Other Co.", core_name="Other")
    before = dbook.dump(session)
    planner.plan_buy(session, c, made.company, 25.0)
    planner.plan_buy(session, c, other.company, 10.0, "half")
    assert dbook.dump(session) == before


def test_the_checklist_has_seven_questions_with_evidence(session: Session, c: Context) -> None:
    made = scene(session)
    rows = planner.plan_buy(session, c, made.company, PRICE).checklist
    assert [r["item"] for r in rows] == list(range(1, 8))
    assert rows[3]["prefill"] == "yes" and "conservative value 37.95" in rows[3]["evidence"]
    assert rows[1]["prefill"] is None and rows[5]["prefill"] is None
    assert rows[6]["evidence"] == "-30 % on the full planned position = -EUR 88, 0.4 % of capital"


# ------------------------------------------------- a plan changes only by a version


def test_a_first_buy_freezes_the_plan_and_adds_never_change_it_ac22(
    session: Session, c: Context
) -> None:
    made = held(session, c)
    rows = plan_rows(session, made.company)
    assert [(r.version_no, r.trigger) for r in rows] == [(1, "first_buy")]
    assert rows[0].settings["capital_eur"] == 20_000.0
    settle(session, c, made.company, 25.50)
    buy(session, c, made.company, price=25.50, quantity="3.85")
    # a different capital later does not move the plan of an open position
    richer = replace(c, signals=replace(c.signals, capital_eur=40_000))
    buy(session, richer, made.company, price=21.00, quantity="4.68")
    assert [r.trigger for r in plan_rows(session, made.company)] == ["first_buy"]
    plan = book.current_plan(session, rows[0].position_id)
    assert plan is not None and plan.tranche_eur == Dec("98.30")


def test_a_plan_version_needs_one_of_its_triggers_ac22(session: Session, c: Context) -> None:
    made = held(session, c)
    position = book.open_position(session, made.company.id)
    assert position is not None
    plan = book.current_plan(session, position.id)
    assert plan is not None
    with pytest.raises(ValueError, match="trigger"):
        book.add_plan(session, position, plan, trigger="owner_wish", now=NOW)


def test_a_plan_row_cannot_be_changed(session: Session, c: Context) -> None:
    made = held(session, c)
    row = plan_rows(session, made.company)[0]
    row.stop = "1.00"
    with pytest.raises(Exception, match=r"append-only|audit|cannot"):
        session.flush()
    session.rollback()


# ------------------------------------------------------------ the thesis gate


def test_tranche_2_is_allowed_when_the_gate_is_open_ac23(session: Session, c: Context) -> None:
    made = held(session, c)
    settle(session, c, made.company, 25.50)
    p = planner.plan_buy(session, c, made.company, 25.50)
    assert p.tranche_no == 2
    assert (p.decision.allowed, p.decision.rule) == (True, "ok")


def test_tranche_2_is_denied_with_an_open_major_check_ac23(session: Session, c: Context) -> None:
    made = held(session, c)
    settle(session, c, made.company, 25.50)
    open_flag(session, made.company)
    d = planner.plan_buy(session, c, made.company, 25.50).decision
    assert (d.allowed, d.rule) == (False, "tranche_plan")
    assert "major thesis check" in d.reason
    open_flag(session, made.company, severity="minor", tag="mna")  # a minor one never blocks
    session.execute(select(Flag)).scalars().first().resolved_at = NOW  # type: ignore[union-attr]
    session.flush()
    assert planner.plan_buy(session, c, made.company, 25.50).decision.allowed


def test_tranche_2_is_denied_above_its_level_ac23(session: Session, c: Context) -> None:
    made = held(session, c)
    settle(session, c, made.company, 25.60)
    d = planner.plan_buy(session, c, made.company, 25.60).decision
    assert (d.allowed, d.rule) == (False, "tranche_plan")
    assert d.reason == "tranche 2 needs a price at or below 25.59"


def test_tranche_2_is_denied_before_ten_sessions_ac23(session: Session, tmp_path: Path) -> None:
    made = scene(session)
    first_day = date(2026, 11, 6)
    assert book.sessions_between(first_day, FRIDAY) == 10
    buy(session, ctx(tmp_path, dbook.at(first_day)), made.company, day=first_day)
    on_friday = ctx(tmp_path, dbook.at(FRIDAY))
    settle(session, on_friday, made.company, 25.50, FRIDAY)
    assert planner.plan_buy(session, on_friday, made.company, 25.50).decision.allowed
    on_thursday = ctx(tmp_path, dbook.at(date(2026, 11, 19)))
    d = planner.plan_buy(session, on_thursday, made.company, 25.50).decision
    assert (d.allowed, d.rule) == (False, "tranche_plan")
    assert "10 sessions since the last one (9 so far)" in d.reason


@pytest.mark.parametrize("failing", ["C2", "C3", "C4", "C5", "C10", "C12"])
def test_tranche_2_is_denied_when_a_hard_quality_check_fails_ac23(
    session: Session, c: Context, failing: str
) -> None:
    made = held(session, c, criteria=dbook.criteria(failing))
    settle(session, c, made.company, 25.50)
    d = planner.plan_buy(session, c, made.company, 25.50).decision
    assert (d.allowed, d.rule) == (False, "tranche_plan")
    assert f"quality check {failing} fails" in d.reason


def test_a_failing_crash_or_hype_check_does_not_block_an_add(session: Session, c: Context) -> None:
    """C1 (crashed) and C8 (hype) are about the first buy; the gate reads the quality checks."""
    made = held(session, c, criteria=dbook.criteria("C1"))
    settle(session, c, made.company, 25.50)
    assert planner.plan_buy(session, c, made.company, 25.50).decision.allowed


def test_tranche_2_is_denied_above_the_buy_price_ac23(session: Session, c: Context) -> None:
    made = held(session, c)
    snapshot = session.get(Snapshot, made.company.id)
    assert snapshot is not None
    snapshot.buy_price = 25.00  # a newer valuation lowered it under the tranche's level
    settle(session, c, made.company, 25.50)
    d = planner.plan_buy(session, c, made.company, 25.50).decision
    assert (d.allowed, d.rule) == (False, "tranche_plan")
    assert d.reason == "tranche 2 needs a price at or below the buy price 25.00"


def test_tranche_2_is_denied_when_the_company_is_no_longer_valued(
    session: Session, c: Context
) -> None:
    made = held(session, c)
    snapshot = session.get(Snapshot, made.company.id)
    assert snapshot is not None
    snapshot.valuation_status = "not_valued:losses"
    settle(session, c, made.company, 25.50)
    d = planner.plan_buy(session, c, made.company, 25.50).decision
    assert d.rule == "tranche_plan" and "not valued" in d.reason


# --------------------------------------------------------------- the plan's limits


def test_a_fourth_tranche_is_denied_ac24(session: Session, c: Context) -> None:
    made = held(session, c)
    settle(session, c, made.company, 25.50)
    buy(session, c, made.company, price=25.50, quantity="3.85", day=date(2026, 11, 9))
    buy(session, c, made.company, price=21.00, quantity="4.68")
    d = planner.plan_buy(session, c, made.company, 18.00).decision
    assert (d.allowed, d.rule) == (False, "tranche_plan")
    assert "there is no tranche 4" in d.reason
    # recorded anyway: saved, outside the plan
    done = buy(session, c, made.company, price=18.00, quantity="1")
    assert done.transaction.tranche_no == 4
    assert done.risk_check == {
        "allowed": False,
        "rule": "tranche_plan",
        "reason": "the plan has 3 tranches: there is no tranche 4",
    }


def test_a_ninth_position_is_denied_ac24(session: Session, c: Context) -> None:
    for n in range(8):
        made = scene(session, f"CO{n}", cik=100 + n, name=f"Company {n} Inc.", core_name=f"Co {n}")
        buy(session, c, made.company, day=FIRST_BUY)
    ninth = scene(session, "NINE", cik=999, name="Ninth Inc.", core_name="Ninth")
    d = planner.plan_buy(session, c, ninth.company, PRICE).decision
    assert (d.allowed, d.rule) == (False, "max_positions")
    assert d.reason == "sleeve already has 8 positions"
    done = buy(session, c, ninth.company)
    assert done.risk_check is not None and done.risk_check["rule"] == "max_positions"


def test_a_buy_that_takes_cash_under_zero_is_denied_ac24(session: Session, c: Context) -> None:
    made = scene(session)
    cash(session, c, "cash_in", 50.0)  # the owner's own cash rows: the sleeve has EUR 50
    d = planner.plan_buy(session, c, made.company, PRICE).decision
    assert (d.allowed, d.rule) == (False, "budget")
    assert d.reason.startswith("no_leverage")
    done = buy(session, c, made.company)
    assert done.risk_check is not None and done.risk_check["rule"] == "budget"
    assert book.sleeve(session, c).cash_eur is not None


def stop_out(session: Session, c: Context, made_company: Company) -> None:
    """The stop is hit on Friday and the position sold on Monday."""
    settle(session, c, made_company, 16.00, FRIDAY)
    assert stage(session, made_company) == ("sell_signal", "stop")
    sell(session, c, made_company, price=16.00, quantity=TRANCHE, lesson="The stop did its job.")


def test_a_new_position_right_after_a_stop_exit_waits_60_sessions_ac24(
    session: Session, c: Context
) -> None:
    made = held(session, c)
    stop_out(session, c, made.company)
    d = planner.plan_buy(session, c, made.company, 15.00).decision
    assert (d.allowed, d.rule) == (False, "reentry")
    assert d.reason == "closed on a stop 0 sessions ago: a new position waits 60 sessions"
    sixty = dbook.later(c, to=dbook.at(dbook.sessions(TODAY, 60)))
    d = planner.plan_buy(session, sixty, made.company, 15.00).decision
    assert (d.allowed, d.rule) == (False, "reentry")
    assert d.reason == "closed on a stop: no filing newer than the exit has been valued yet"
    dbook.valued(
        session,
        made.company,
        replace(NORTHWIND, revenue=4_100e6),
        accession="0000004242-27-000001",
        filed=dbook.sessions(TODAY, 30).isoformat(),
    )
    assert planner.plan_buy(session, sixty, made.company, 15.00).decision.allowed


def test_a_sale_while_the_stop_stands_waits_whatever_reason_is_typed_ac24(
    session: Session, c: Context
) -> None:
    """Choosing "other" as the reason does not skip the wait: the stage at the sale decides."""
    made = held(session, c)
    settle(session, c, made.company, 16.00, FRIDAY)
    sell(
        session,
        c,
        made.company,
        price=16.00,
        quantity=TRANCHE,
        sale_reason="other",
        lesson="Sold, for my own reasons.",
    )
    position = book.last_exit(session, made.company.id)
    assert position is not None and position.exit_reason == "other"  # the owner's words stay
    d = planner.plan_buy(session, c, made.company, 15.00).decision
    assert (d.allowed, d.rule) == (False, "reentry")
    assert d.reason.startswith("closed on a stop 0 sessions ago")


def test_the_reentry_wait_ends_after_exactly_60_sessions_ac24(session: Session, c: Context) -> None:
    made = held(session, c)
    stop_out(session, c, made.company)
    dbook.valued(
        session,
        made.company,
        replace(NORTHWIND, revenue=4_100e6),
        accession="0000004242-27-000001",
        filed=dbook.sessions(TODAY, 30).isoformat(),
    )
    fifty_nine = dbook.later(c, to=dbook.at(dbook.sessions(TODAY, 59)))
    d = planner.plan_buy(session, fifty_nine, made.company, 15.00).decision
    assert d.reason == "closed on a stop 59 sessions ago: a new position waits 60 sessions"
    sixty = dbook.later(c, to=dbook.at(dbook.sessions(TODAY, 60)))
    assert planner.plan_buy(session, sixty, made.company, 15.00).decision.rule != "reentry"


def test_a_sale_at_the_sell_point_lets_a_new_position_start_at_once(
    session: Session, c: Context
) -> None:
    made = held(session, c)
    sell(session, c, made.company, price=74.0, quantity=TRANCHE, lesson="Sold at fair value.")
    assert planner.plan_buy(session, c, made.company, PRICE).decision.rule != "reentry"


def test_a_thesis_break_exit_also_waits(session: Session, c: Context) -> None:
    made = held(session, c)
    flag = open_flag(session, made.company)
    actions.resolve_flag(
        session, c, flag, outcome="broken", note="The guidance cut is real.", by="1"
    )
    assert stage(session, made.company) == ("sell_signal", "thesis_break")
    sell(session, c, made.company, price=28.0, quantity=TRANCHE, lesson="Fear was right.")
    position = book.last_exit(session, made.company.id)
    assert position is not None and position.exit_reason == "thesis_break"
    d = planner.plan_buy(session, c, made.company, 25.00).decision
    assert d.rule == "reentry" and "a thesis break" in d.reason


# ------------------------------------------------------------- a recorded break


def test_a_recorded_buy_outside_the_plan_is_saved_with_one_risk_alert_ac25(
    session: Session, c: Context
) -> None:
    made = held(session, c)
    settle(session, c, made.company, 27.00)
    done = buy(session, c, made.company, price=27.00, quantity="3.6")
    row = done.transaction
    assert row.id is not None and row.kind == "add" and row.tranche_no == 2
    assert done.risk_check == {
        "allowed": False,
        "rule": "tranche_plan",
        "reason": "tranche 2 needs a price at or below 25.59",
    }
    assert row.rule_breaks == ["outside_plan: tranche_plan"]
    risk_lines = alerts(session, "risk")
    assert len(risk_lines) == 1
    assert "NWTL" in risk_lines[0].text and "tranche_plan" in risk_lines[0].text
    holding = views.holdings(session, c)["rows"][0]
    assert holding["outside_plan"] == ["outside_plan: tranche_plan"]


def test_a_fill_up_to_5_percent_over_its_size_is_inside_the_plan_ac25(
    session: Session, c: Context
) -> None:
    made = scene(session)
    # 98.30 x 1.05 = 103.215: 3.42 shares at 30.10 = 102.94 is inside
    done = buy(session, c, made.company, quantity="3.42")
    assert done.risk_check is not None and done.risk_check["allowed"] is True
    assert done.transaction.rule_breaks == []
    assert alerts(session, "risk") == []


def test_a_fill_more_than_5_percent_over_is_outside(session: Session, c: Context) -> None:
    made = scene(session)
    done = buy(session, c, made.company, quantity="3.5")  # 105.35 > 103.215
    assert done.risk_check is not None
    assert (done.risk_check["allowed"], done.risk_check["rule"]) == (False, "size_cap")
    assert len(alerts(session, "risk")) == 1


def test_checklist_answers_and_rule_breaks_are_stored_not_refused(
    session: Session, c: Context
) -> None:
    made = scene(session, high_5y=32.0)  # within 10 % of the 5-year high: the hype guard
    done = buy(session, c, made.company, price=33.0, quantity="2.9", checklist=answers(4, 5))
    breaks = done.transaction.rule_breaks
    assert "checklist: 4, 5" in breaks and "above_buy_price" in breaks and "hype_guard" in breaks
    stored = done.transaction.checklist
    assert stored is not None and [r["answer"] for r in stored][3:5] == ["no", "no"]


def test_a_first_buy_needs_the_thesis_and_reasoning(session: Session, c: Context) -> None:
    made = scene(session)
    with pytest.raises(Invalid) as e:
        buy(session, c, made.company, thesis=None)
    assert e.value.field == "thesis"
    with pytest.raises(Invalid) as e:
        buy(session, c, made.company, reasoning="short")
    assert e.value.field == "reasoning"


# ------------------------------------------------------- the stop and the adds


def test_a_close_at_the_stop_raises_the_stop_signal_and_blocks_adds_ac26(
    session: Session, c: Context
) -> None:
    made = held(session, c)
    settle(session, c, made.company, 16.555, FRIDAY)  # exactly at the stop
    assert stage(session, made.company) == ("sell_signal", "stop")
    assert len(alerts(session, "stop")) == 1
    d = planner.plan_buy(session, c, made.company, 16.555).decision
    assert (d.allowed, d.rule) == (False, "tranche_plan")
    assert "due to be sold" in d.reason
    # a later, higher close does not clear it
    settle(session, c, made.company, 31.00, TODAY)
    assert stage(session, made.company) == ("sell_signal", "stop")
    assert stages_of(session, made.company)[-1] == ("sell_signal", "stop", "stop")


def test_a_close_a_cent_over_the_stop_is_not_a_stop(session: Session, c: Context) -> None:
    made = held(session, c)
    settle(session, c, made.company, 16.56, FRIDAY)
    assert stage(session, made.company) == ("held", "")


def test_the_stop_signal_ends_with_the_sale_ac26(session: Session, c: Context) -> None:
    made = held(session, c)
    settle(session, c, made.company, 16.00, FRIDAY)
    done = sell(session, c, made.company, price=16.00, quantity=TRANCHE, lesson="Cut it.")
    assert done.closed
    assert done.transaction.sale_reason == "stop"  # prefilled from the open signal
    after_sale = [s[0] for s in stages_of(session, made.company)][-3:]
    assert after_sale == ["closed", "watching", "buy_zone"]  # 16.00 is under the buy price
    position = book.last_exit(session, made.company.id)
    assert position is not None and position.exit_reason == "stop"
    assert position.result_eur is not None and position.result_eur < 0


def test_the_stop_signal_ends_with_a_corrected_first_buy_ac26(session: Session, c: Context) -> None:
    """The first buy was mistyped at 31.10 instead of 30.10's stop basis: corrected to 28.00,
    the stop falls to 15.40 and the close of 16.00 no longer holds it."""
    made = scene(session)
    first_buy = buy(session, c, made.company, day=FIRST_BUY, price=30.10).transaction
    settle(session, c, made.company, 16.00, FRIDAY)
    assert stage(session, made.company) == ("sell_signal", "stop")
    fixed = dbook.entry(
        "buy", made.company, trade_date=FIRST_BUY, quantity="3.51", price=28.00, reasoning=dbook.WHY
    )
    actions.correct(session, c, first_buy, fixed, reason="Typed the wrong price", by="1")
    assert stage(session, made.company) == ("held", "")
    assert stages_of(session, made.company)[-1] == ("held", "", "correction")


def test_there_is_no_ignore_the_stop_action() -> None:
    names = {n for n in dir(actions) if not n.startswith("_")}
    assert not {n for n in names if "ignore" in n or "set_stage" in n or "clear_stop" in n}


# ---------------------------------------------------------- thesis-break rules


LP = LifecycleParams()


@pytest.mark.parametrize(
    ("facts", "rule"),
    [
        ({"items": ("1.03",)}, "TB1"),
        ({"items": ("4.02",)}, "TB1"),
        ({"fcf": -1.0, "fcf_before": -2.0, "fcf_at_entry": 5.0}, "TB2"),
        ({"net_debt": 401.0, "ebitda": 100.0}, "TB3"),
        ({"net_debt": 10.0, "ebitda": -1.0}, "TB3"),
        ({"revenue": 84.9, "revenue_year_ago": 100.0}, "TB4"),
        ({"earnings": 0.0, "earnings_before": -1.0}, "TB5"),
    ],
)
def test_each_thesis_break_rule_fires_on_its_fixture_ac27(facts: dict[str, Any], rule: str) -> None:
    out = lifecycle.thesis_breaks(**facts, p=LP)
    assert [b.rule for b in out] == [rule]


@pytest.mark.parametrize(
    "facts",
    [
        {"items": ("2.02", "5.02", "1.01")},  # results, a CFO, a contract: not a break
        {"fcf": -1.0, "fcf_before": 2.0, "fcf_at_entry": 5.0},  # one bad filing only
        {"fcf": -1.0, "fcf_before": -2.0, "fcf_at_entry": -5.0},  # negative at entry already
        {"fcf": -1.0, "fcf_before": -2.0, "fcf_at_entry": None},
        {"net_debt": 400.0, "ebitda": 100.0},  # exactly 4.0: not above
        {"net_debt": -10.0, "ebitda": -1.0},  # net cash
        {"revenue": 85.0, "revenue_year_ago": 100.0},  # exactly 15 % below
        {"earnings": 0.01, "earnings_before": -1.0},  # one filing at or below zero only
        {"earnings": -1.0, "earnings_before": 0.01},
        {"earnings": -1.0},  # the filing before is unknown
        {},
    ],
)
def test_each_thesis_break_rule_has_a_near_miss_ac27(facts: dict[str, Any]) -> None:
    assert lifecycle.thesis_breaks(**facts, p=LP) == []


def test_a_rule_that_fires_raises_the_thesis_break_signal_ac27(
    session: Session, c: Context
) -> None:
    made = held(session, c)
    notes = follow.Notes()
    follow.after_scan(
        session,
        c,
        made.company,
        day=FRIDAY,
        price=29.0,
        tier_before="gem",
        criteria_before=dbook.criteria(),
        breaks=[Break("TB4", "revenue 16% below a year ago")],
        notes=notes,
    )
    assert stage(session, made.company) == ("sell_signal", "thesis_break")
    lines = alerts(session, "thesis_break")
    assert len(lines) == 1 and "revenue 16% below a year ago" in lines[0].text
    # it never clears by a price, and adds are blocked
    follow.after_scan(
        session,
        c,
        made.company,
        day=TODAY,
        price=31.0,
        tier_before="gem",
        criteria_before=dbook.criteria(),
        notes=follow.Notes(),
    )
    assert stage(session, made.company) == ("sell_signal", "thesis_break")
    assert planner.plan_buy(session, c, made.company, 25.0).decision.rule == "tranche_plan"


def test_no_break_on_the_near_miss_keeps_the_position_held(session: Session, c: Context) -> None:
    made = held(session, c)
    follow.after_scan(
        session,
        c,
        made.company,
        day=FRIDAY,
        price=29.0,
        tier_before="gem",
        criteria_before=dbook.criteria(),
        breaks=lifecycle.thesis_breaks(revenue=85.0, revenue_year_ago=100.0, p=LP),
        notes=follow.Notes(),
    )
    assert stage(session, made.company) == ("held", "")


def test_an_8k_item_1_03_breaks_the_thesis_of_a_held_company_ac27(
    session: Session, c: Context
) -> None:
    made = held(session, c)
    row = CompanyNews(
        company_id=made.company.id,
        origin="filing",
        story_key="filing:0000004242-26-000099",
        url="https://www.sec.gov/Archives/edgar/data/4242/x.htm",
        title="8-K: bankruptcy",
        summary="",
        published_at=NOW,
        relevance=100,
        matched_by=["own filing"],
        tags=[],
        kind="about",
        form="8-K",
        items=["1.03"],
        accession="0000004242-26-000099",
        created_at=NOW,
    )
    session.add(row)
    session.flush()
    sent = newsroom._filing_effects(session, c, made.company, row)
    assert stage(session, made.company) == ("sell_signal", "thesis_break")
    assert [a.kind for a in sent] == ["thesis_break"]
    assert "bankruptcy filing (8-K item 1.03)" in sent[0].text


def test_the_owner_calling_a_check_broken_is_the_sixth_way(session: Session, c: Context) -> None:
    made = held(session, c)
    flag = open_flag(session, made.company)
    done = actions.resolve_flag(
        session, c, flag, outcome="broken", note="Guidance cut twice.", by="1"
    )
    assert stage(session, made.company) == ("sell_signal", "thesis_break")
    assert [a.kind for a in done.alerts] == ["thesis_break"]


# ------------------------------------------------------------ the kill switch


def a_bad_quarter(session: Session, c: Context) -> Company:
    """The owner's own cash rows: EUR 300 in. Nine shares at 30.10 (outside the plan's size,
    recorded anyway). The sleeve's peak is 300 on 13 Nov; at 20.00 it is down 30 %."""
    made = scene(session)
    cash(session, c, "cash_in", 300.0, day=FIRST_BUY)
    buy(session, c, made.company, quantity="9", day=FIRST_BUY)
    follow.sleeve_day(
        session, c, date(2026, 11, 13), 1.0, newest=False, offline=False, notes=follow.Notes()
    )
    set_price(session, made.company, 20.0)
    return made.company


def friday_close(session: Session, c: Context) -> follow.Notes:
    notes = follow.Notes()
    follow.sleeve_day(session, c, FRIDAY, 1.0, newest=True, offline=False, notes=notes)
    return notes


def test_the_sleeve_is_paused_25_percent_under_its_peak_ac28(session: Session, c: Context) -> None:
    company = a_bad_quarter(session, c)
    assert c.signals.kill_by_sleeve == {}  # no setting: D's code default of 25 %
    notes = friday_close(session, c)
    events = book.risk_events(session)
    assert [(e.kind, e.by, e.peak_eur) for e in events] == [("paused", "system", 300.0)]
    assert "sleeve D paused" in " ".join(notes.changes)
    lines = [a for a in alerts(session, "risk") if "paused" in a.text]
    assert len(lines) == 1 and lines[0].essential  # the other one: nine shares, outside plan
    assert lines[0].text == "⚠️ RISK sleeve D paused: down 25% from its peak"
    view = book.sleeve(session, c)
    assert view.paused and float(book.drawdown(view)) == pytest.approx(0.303, abs=0.001)
    other = scene(session, "OTHR", cik=77, name="Other Co.", core_name="Other").company
    for co, price in ((other, 10.0), (company, 20.0)):
        d = planner.plan_buy(session, c, co, price).decision
        assert (d.allowed, d.rule) == (False, "kill_switch")
    # a second close at the same level pauses nothing again
    friday_close(session, dbook.later(c, days=1))
    assert len(book.risk_events(session)) == 1 and len(alerts(session, "risk")) == 2


def test_24_percent_under_the_peak_is_not_paused(session: Session, c: Context) -> None:
    a_bad_quarter(session, c)
    snapshot = set_price(session, session.scalars(select(Company)).one(), 22.15)
    assert snapshot.price == 22.15  # 9 x 22.15 + 29.10 = 228.45: 23.9 % down
    friday_close(session, c)
    assert book.risk_events(session) == [] and not book.sleeve(session, c).paused


def test_a_paused_sleeve_still_records_sales_ac28(session: Session, c: Context) -> None:
    company = a_bad_quarter(session, c)
    friday_close(session, c)
    done = sell(session, c, company, price=20.0, quantity="4")
    assert done.risk_check == {"allowed": True, "rule": "ok", "reason": "exits are always allowed"}
    assert book.sleeve(session, c).paused


def test_risk_reset_d_ends_the_pause_and_starts_the_peak_again_ac28(
    session: Session, c: Context
) -> None:
    company = a_bad_quarter(session, c)
    assert actions.risk_reset(session, c, "1") is None  # not paused: nothing to reset
    friday_close(session, c)
    event = actions.risk_reset(session, c, "1")
    assert event is not None and (event.kind, event.by) == ("reset", "1")
    assert event.peak_eur == pytest.approx(9 * 20.0 + 300 - 9 * 30.10)
    view = book.sleeve(session, c)
    assert not view.paused and float(view.peak_eur) == pytest.approx(event.peak_eur)
    assert planner.plan_buy(session, c, company, 20.0).decision.rule != "kill_switch"
    assert [e.kind for e in book.risk_events(session)] == ["paused", "reset"]  # both kept


def test_the_cli_risk_reset_d_writes_the_reset_row_ac28(
    session: Session,
    c: Context,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from homehub_trading.__main__ import main

    a_bad_quarter(session, c)
    friday_close(session, c)
    session.commit()
    monkeypatch.setenv("HUB_DATABASE_URL", f"sqlite:///{tmp_path / 'test.db'}")
    monkeypatch.setenv("HUB_TRADING_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("HUB_TRADING_D_PCT", "0.13")
    assert main(["risk", "reset", "D"]) == 0
    assert "sleeve D reset: buys resume" in capsys.readouterr().out
    session.expire_all()
    assert [e.kind for e in book.risk_events(session)] == ["paused", "reset"]
    assert main(["risk", "reset", "D"]) == 0
    assert "sleeve D is not paused" in capsys.readouterr().out


def test_a_cash_row_moves_the_peak_by_its_amount_ac28(session: Session, c: Context) -> None:
    company = a_bad_quarter(session, c)
    set_price(session, company, 30.10)
    friday_close(session, c)
    assert book.sleeve(session, c).peak_eur == Dec("300.00")
    # a deposit cannot hide a drawdown: the peak rises by it
    cash(session, c, "cash_in", 200.0)
    view = book.sleeve(session, c)
    assert view.peak_eur == Dec("500.00") and view.equity_eur == Dec("500.00")
    # a withdrawal cannot trip the switch: the peak falls by it
    cash(session, c, "cash_out", 220.0)
    view = book.sleeve(session, c)
    assert view.peak_eur == Dec("280.00") and book.drawdown(view) == 0
    friday_close(session, dbook.later(c, days=1))
    assert book.risk_events(session) == []


def test_no_budget_means_no_kill_switch(session: Session, tmp_path: Path) -> None:
    c0 = ctx(tmp_path, d_pct=0.0)
    made = scene(session)
    buy(session, c0, made.company, quantity="9", day=FIRST_BUY)
    set_price(session, made.company, 10.0)
    follow.sleeve_day(session, c0, FRIDAY, 1.0, newest=True, offline=False, notes=follow.Notes())
    assert book.risk_events(session) == [] and alerts(session, "risk") == []


# --------------------------------------------------------- the other sleeves


def test_the_live_paper_ledger_never_gets_a_d_book_ac29() -> None:
    from types import SimpleNamespace

    from homehub_trading.engine import Live
    from homehub_trading.settings import SignalsSettings

    for d_pct in (0.0, 0.13):
        live = SimpleNamespace(settings=SignalsSettings(capital_eur=20_000.0, d_pct=d_pct))
        assert "D" not in Live.live_sleeves(live)  # type: ignore[arg-type]


def test_recording_sleeve_d_writes_no_paper_ledger(session: Session, c: Context) -> None:
    held(session, c)
    assert not (c.signals.data_dir / "paper").exists()


# ------------------------------------------------------------- caution: half size


def test_a_caution_flag_allows_a_half_size_plan_only_ac19(session: Session, c: Context) -> None:
    made = scene(session, extras={"caution": True})
    full = planner.plan_buy(session, c, made.company, PRICE)
    assert (full.decision.allowed, full.decision.rule) == (False, "risk_per_trade")
    assert "half-size" in full.decision.reason
    half = planner.plan_buy(session, c, made.company, PRICE, "half")
    assert half.decision.allowed and half.plan.planned_eur == Dec("147.45")
    assert half.checklist[5]["evidence"] == "caution flag"
    done = buy(session, c, made.company, quantity="3.26")  # full size anyway: outside the plan
    assert done.risk_check is not None and done.risk_check["rule"] == "risk_per_trade"
    later = scene(
        session, "HALF", cik=55, name="Half Co.", core_name="Half", extras={"caution": True}
    )
    ok = buy(session, c, later.company, quantity="1.63", size="half")
    assert ok.risk_check is not None and ok.risk_check["allowed"] is True


def test_the_caution_flag_is_the_one_the_scan_applied(session: Session, c: Context) -> None:
    """The scan stores the flag with the owner's switch applied: the planner reads only that."""
    made = scene(session, extras={"caution": False, "valuation_flags": []})
    assert planner.plan_buy(session, c, made.company, PRICE).decision.allowed


def test_a_position_over_20_percent_of_the_sleeve_alerts_once_ac19(
    session: Session, c: Context
) -> None:
    made = scene(session)
    cash(session, c, "cash_in", 400.0)  # 98.13 of 400 = 24.5 %
    buy(session, c, made.company, day=FIRST_BUY)
    for days in (0, 1, 2):
        friday_close(session, dbook.later(c, days=days))
    lines = alerts(session, "position_large")
    assert len(lines) == 1
    assert lines[0].text == "🟡 LARGE POSITION NWTL 25% of the sleeve (limit 20%) · trim?"
    assert views.holdings(session, c)["rows"][0]["large"] is True


def test_a_position_at_20_percent_is_not_large(session: Session, c: Context) -> None:
    made = scene(session)
    cash(session, c, "cash_in", 490.65)  # 98.13 of 490.65 = 20.0 %
    buy(session, c, made.company, day=FIRST_BUY)
    friday_close(session, c)
    assert alerts(session, "position_large") == []
    assert views.holdings(session, c)["rows"][0]["large"] is False


def tp_closes(high: float = 50.0, low: float = 36.0, end: float = 49.5) -> list[float]:
    """Flat at ``high`` for a year, a fall to ``low``, a week there, ten sessions of spike."""
    out = [high] * 260
    out += [high + (low - high) * (k + 1) / 20 for k in range(20)]
    out += [low] * 5
    out += [low + (end - low) * (k + 1) / 10 for k in range(10)]
    return out


def tp_series(spread: float = 0.02, **kw: float) -> BarSeries:
    return make_series("NWTL", tp_closes(**kw), spread=spread)


def test_the_take_profit_check_fires_on_its_fixture_ac19() -> None:
    hit = lifecycle.take_profit(tp_series(), 0.64, LP)
    assert hit is not None
    assert hit.sessions == 10 and hit.rise == pytest.approx(0.375)
    assert hit.words.startswith("+38% in 10 days into")


@pytest.mark.parametrize(
    ("series", "gain"),
    [
        ({"spread": 0.001}, 0.64),  # not volatile
        ({"low": 40.0}, 0.64),  # no spike: 49.5 is 24 % over 40
        ({"high": 60.0}, 0.64),  # not at resistance
        ({}, 0.19),  # under 20 % in profit
    ],
    ids=["not_volatile", "no_spike", "no_resistance", "under_20_percent"],
)
def test_the_take_profit_check_misses_each_near_miss_ac19(
    series: dict[str, float], gain: float
) -> None:
    assert lifecycle.take_profit(tp_series(**series), gain, LP) is None


def test_the_take_profit_alert_goes_once_per_level_in_30_days_ac19(
    session: Session, c: Context
) -> None:
    made = held(session, c)
    hit = lifecycle.take_profit(tp_series(), 0.64, LP)
    assert hit is not None
    first_line = stages.take_profit_alert(session, c, made.company, hit, FRIDAY)
    assert first_line is not None and first_line.kind == "take_profit"
    assert first_line.text.startswith("🟡 TAKE-PROFIT CHECK NWTL +38% in 10 days into")
    for days in (1, 29):
        again = dbook.later(c, days=days)
        assert stages.take_profit_alert(session, again, made.company, hit, again.today) is None
    month = dbook.later(c, days=31)
    assert stages.take_profit_alert(session, month, made.company, hit, month.today) is not None
    assert len(alerts(session, "take_profit")) == 2


def test_the_scan_runs_the_take_profit_check_for_a_held_company(
    session: Session, c: Context
) -> None:
    made = held(session, c)
    set_price(session, made.company, 49.5)
    follow.after_scan(
        session,
        c,
        made.company,
        day=FRIDAY,
        price=49.5,
        tier_before="gem",
        criteria_before=dbook.criteria(),
        series=tp_series(),
        notes=follow.Notes(),
    )
    assert len(alerts(session, "take_profit")) == 1
    assert stage(session, made.company) == ("held", "")  # an alert, never a stage


# ------------------------------------------------------- a corrected price


def test_a_typed_price_closes_a_stop_signal_that_rested_on_a_bad_tick_ac36(
    session: Session, c: Context
) -> None:
    made = held(session, c)
    settle(session, c, made.company, 16.00, FRIDAY)  # a bad tick under the stop (16.555)
    assert stage(session, made.company) == ("sell_signal", "stop")
    events_before = [e.id for e in dbook.stage_events(session, made.company)]
    done = actions.type_price(
        session, c, made.company, day=FRIDAY, price=29.50, reason="bad tick", by="1"
    )
    assert (done.stage, done.signal) == ("held", "")
    assert stages_of(session, made.company)[-1] == ("held", "", "price_corrected")
    # the stop event and every earlier one are still there
    assert [e.id for e in dbook.stage_events(session, made.company)][: len(events_before)] == (
        events_before
    )
    # adds are no longer blocked by an exit due
    reason = planner.plan_buy(session, c, made.company, 25.00).decision.reason
    assert "due to be sold" not in reason


def test_a_typed_price_closes_a_sell_point_signal_from_a_spike_inside_its_band_ac36(
    session: Session, c: Context
) -> None:
    """A spike to 110.00 raised the sell signal (sell point 73.27); the right close, 72.00, is
    inside the signal's 3 % band: the correction still closes it (the stage is worked out again
    from before the spike), with no new alert."""
    made = held(session, c)
    settle(session, c, made.company, 110.00, FRIDAY)
    assert stage(session, made.company) == ("sell_signal", "sell_point")
    lines = len(alerts(session))
    done = actions.type_price(
        session, c, made.company, day=FRIDAY, price=72.00, reason="bad tick", by="1"
    )
    assert (done.stage, done.signal) == ("near_target", "")
    assert stages_of(session, made.company)[-1] == ("near_target", "", "price_corrected")
    assert ("sell_signal", "sell_point", "sell_point") in stages_of(session, made.company)
    assert len(alerts(session)) == lines
    # typing the same price again changes nothing
    n = len(dbook.stage_events(session, made.company))
    actions.type_price(session, c, made.company, day=FRIDAY, price=72.00, reason="again", by="1")
    assert len(dbook.stage_events(session, made.company)) == n


# ------------------------------------------------------- a corrected first buy


def test_correcting_the_first_buy_writes_a_correction_plan_and_keeps_the_rows_ac36(
    session: Session, c: Context
) -> None:
    made = scene(session)
    old = buy(session, c, made.company, day=FIRST_BUY).transaction
    fixed = dbook.entry(
        "buy", made.company, trade_date=FIRST_BUY, quantity="3.5", price=28.00, reasoning=dbook.WHY
    )
    done = actions.correct(session, c, old, fixed, reason="Typed 30.10 for 28.00", by="1")
    assert old.voided_at == NOW and old.voided_reason == "Typed 30.10 for 28.00"
    assert done.transaction.corrects_id == old.id and done.transaction.tranche_no == 1
    rows = plan_rows(session, made.company)
    assert [(r.version_no, r.trigger) for r in rows] == [(1, "first_buy"), (2, "correction")]
    assert (rows[0].first_entry, rows[1].first_entry) == ("30.1", "28.0")
    assert Dec(rows[1].stop) == Dec("15.400")
    assert count(session, Transaction, kind="buy") == 2  # the void one is still there
    position = book.open_position(session, made.company.id)
    assert position is not None
    assert book.position_state(session, position).quantity == Dec("3.5")
    assert count(session, Position) == 1


def test_correcting_an_add_keeps_the_plan(session: Session, c: Context) -> None:
    made = held(session, c)
    settle(session, c, made.company, 25.50)
    add = buy(session, c, made.company, price=25.50, quantity="3.85").transaction
    fixed = dbook.entry("add", made.company, quantity="3.80", price=25.50, reasoning=dbook.WHY)
    done = actions.correct(session, c, add, fixed, reason="Fewer shares filled", by="1")
    assert done.transaction.tranche_no == 2 and done.transaction.kind == "add"
    assert [r.trigger for r in plan_rows(session, made.company)] == ["first_buy"]


def test_a_record_is_corrected_once(session: Session, c: Context) -> None:
    made = scene(session)
    old = buy(session, c, made.company, day=FIRST_BUY).transaction
    fixed = dbook.entry("buy", made.company, trade_date=FIRST_BUY, quantity="3.2", price=30.10)
    new = actions.correct(session, c, old, fixed, reason="first fix", by="1").transaction
    with pytest.raises(actions.Conflict):
        actions.correct(session, c, old, fixed, reason="again", by="1")
    with pytest.raises(Invalid):
        actions.correct(session, c, new, replace(fixed, kind="sell"), reason="x", by="1")
    with pytest.raises(Invalid):
        actions.correct(session, c, new, fixed, reason=" ", by="1")


# ------------------------------------------------------------------ a split


def holding_numbers(session: Session, c: Context) -> dict[str, object]:
    row = views.holdings(session, c)["rows"][0]
    return {k: row[k] for k in ("value_eur", "cost_eur", "pnl_eur", "pnl_pct", "weight", "stage")}


def test_a_typed_2_for_1_split_halves_the_levels_and_moves_no_euro_ac38(
    session: Session, c: Context
) -> None:
    made = held(session, c)
    settle(session, c, made.company, 30.00, FRIDAY)
    before = holding_numbers(session, c)
    versions = count(session, ValuationVersion)
    ex = date(2026, 11, 23)
    done = actions.record_split(
        session, c, made.company, ex_date=ex, ratio=2, reason="2-for-1 on 23 Nov", by="1"
    )
    assert count(session, SplitEvent) == 1 and done.split.source == "owner"
    # one valuation version with trigger split: the share count doubles until the next filing
    assert count(session, ValuationVersion) == versions + 1
    assert done.version is not None and done.version.trigger == "split"
    assert done.version.inputs["shares"] == 2 * NORTHWIND.shares  # type: ignore[operator]
    assert done.version.sell_point == pytest.approx(73.27 / 2, abs=0.01)
    # one plan version with trigger split: the stop and the levels halve
    rows = plan_rows(session, made.company)
    assert [(r.version_no, r.trigger) for r in rows] == [(1, "first_buy"), (2, "split")]
    assert done.plan is not None and Dec(done.plan.stop) == Dec("16.555") / 2
    assert [Dec(x) for x in done.plan.levels] == [Dec("15.05"), Dec("12.7925"), Dec("10.535")]
    assert (done.plan.planned_eur, done.plan.tranche_eur) == (
        rows[0].planned_eur,
        rows[0].tranche_eur,
    )
    # the next close is on the new basis: quantity doubles, euros and the stage do not move
    settle(session, c, made.company, 15.00, TODAY)
    row = views.holdings(session, c)["rows"][0]
    assert row["quantity"] == "6.52" and row["stop"] == 8.28
    assert holding_numbers(session, c) == before
    # the records themselves are untouched
    assert session.scalars(select(Transaction.quantity).where(Transaction.kind == "buy")).all() == [
        TRANCHE
    ]


def test_a_split_recorded_before_the_first_close_on_the_new_basis_raises_no_signal_ac38(
    session: Session, c: Context
) -> None:
    """Friday's close of 40.00 is on the old basis; the split halves the sell point to 36.63.
    Compared as they are, 40.00 would be over the sell point: no signal, no line, no euro moves
    (the snapshot's price is put on the new basis with the levels)."""
    made = held(session, c)
    settle(session, c, made.company, 40.00, FRIDAY)
    before = holding_numbers(session, c)
    lines = len(alerts(session))
    done = actions.record_split(
        session, c, made.company, ex_date=TODAY, ratio=2, reason="2-for-1 on 23 Nov", by="1"
    )
    assert done.version is not None and done.version.trigger == "split"
    assert stage(session, made.company) == ("held", "")
    assert len(alerts(session)) == lines  # neither "sell point" nor "target changed"
    assert holding_numbers(session, c) == before
    row = views.holdings(session, c)["rows"][0]
    assert row["price"]["value"] == pytest.approx(20.00) and row["quantity"] == "6.52"


def test_the_same_split_is_recorded_once(session: Session, c: Context) -> None:
    made = held(session, c)
    kw = {"ex_date": date(2026, 11, 23), "ratio": 2.0, "reason": "2-for-1", "by": "1"}
    actions.record_split(session, c, made.company, **kw)  # type: ignore[arg-type]
    with pytest.raises(actions.Conflict):
        actions.record_split(session, c, made.company, **kw)  # type: ignore[arg-type]
    assert count(session, PositionPlan) == 2


def test_a_split_from_the_provider_gives_the_plan_its_version_once_ac38(
    session: Session, c: Context
) -> None:
    made = held(session, c)
    row = store.add_split(session, made.company.id, date(2026, 11, 23), 2.0, source="massive")
    assert row is not None
    for _ in range(2):
        notes = follow.Notes()
        follow.split_plans(session, c, made.company, TODAY, notes)
    rows = plan_rows(session, made.company)
    assert [r.trigger for r in rows] == ["first_buy", "split"]
    assert rows[1].source == f"split:{row.id}" and Dec(rows[1].stop) == Dec("8.2775")


def test_a_split_before_the_first_buy_changes_no_plan(session: Session, c: Context) -> None:
    made = scene(session)
    store.add_split(session, made.company.id, date(2026, 10, 1), 2.0, source="massive")
    buy(session, c, made.company, day=FIRST_BUY)
    follow.split_plans(session, c, made.company, TODAY, follow.Notes())
    assert [r.trigger for r in plan_rows(session, made.company)] == ["first_buy"]


def test_a_recorded_split_closes_a_stop_signal_that_rested_on_the_unsplit_price(
    session: Session, c: Context
) -> None:
    """The feed halved the price on the ex-date but nobody recorded the split: 15.00 looked
    like a stop. Recording the split closes the signal (cause ``split_corrected``)."""
    made = held(session, c)
    settle(session, c, made.company, 15.00, FRIDAY)
    assert stage(session, made.company) == ("sell_signal", "stop")
    actions.record_split(
        session, c, made.company, ex_date=FRIDAY, ratio=2, reason="missed split", by="1"
    )
    assert stage(session, made.company) == ("held", "")
    assert stages_of(session, made.company)[-1] == ("held", "", "split_corrected")


# -------------------------------------------------------------- no budget set


def test_with_no_budget_a_buy_is_saved_not_checked_ac59(session: Session, tmp_path: Path) -> None:
    c0 = ctx(tmp_path, d_pct=0.0)
    made = scene(session)
    p = planner.plan_buy(session, c0, made.company, PRICE)
    assert not p.has_budget
    assert (p.decision.allowed, p.decision.rule, p.decision.reason) == (
        False,
        "budget",
        "Sleeve D has no budget",
    )
    done = buy(session, c0, made.company, quantity="10")
    assert done.risk_check == {"allowed": None, "rule": "", "reason": "not checked: no budget set"}
    assert done.transaction.rule_breaks == []
    assert count(session, Transaction, kind="cash_in") == 0
    assert alerts(session) == []
    second = scene(session, "SCND", cik=66, name="Second Co.", core_name="Second", price=20.0)
    buy(session, c0, second.company, quantity="5", price=20.0)
    out = views.holdings(session, c0)
    assert out["sleeve"]["cash_eur"] is None
    weights = sorted(r["weight"] for r in out["rows"])
    assert weights == [pytest.approx(100 / 401, abs=1e-4), pytest.approx(301 / 401, abs=1e-4)]
    # the next close: weights are shares of the invested value, so 75 % is no "large
    # position" (the sleeve is not known), and no risk line goes out
    friday_close(session, c0)
    assert alerts(session) == []


# ------------------------------------------------------------ void and replace


def test_a_correction_voids_and_replaces_and_the_totals_follow_ac60(
    session: Session, c: Context
) -> None:
    made = scene(session)
    old = buy(session, c, made.company, day=FIRST_BUY).transaction
    cash_before = book.sleeve(session, c).cash_eur
    assert cash_before == Dec("2600") - Dec(TRANCHE) * Dec("30.10")
    fixed = dbook.entry(
        "buy", made.company, trade_date=FIRST_BUY, quantity="3.0", price=30.10, fees_eur=1.0
    )
    new = actions.correct(session, c, old, fixed, reason="3 shares, 1 EUR fee", by="1").transaction
    assert book.sleeve(session, c).cash_eur == Dec("2600") - Dec("90.30") - Dec("1")
    journal = views.journal(session)
    by_id = {r["id"]: r for r in journal["rows"]}
    assert set(by_id) >= {old.id, new.id}
    assert by_id[old.id]["voided_reason"] == "3 shares, 1 EUR fee"
    assert by_id[new.id]["corrects_id"] == old.id
    position = book.open_position(session, made.company.id)
    assert position is not None
    assert book.position_state(session, position).cost_eur == Dec("91.30")


def test_a_corrected_cash_row_moves_the_cash(session: Session, c: Context) -> None:
    row = cash(session, c, "cash_in", 300.0).transaction
    assert book.sleeve(session, c).cash_eur == Dec("300")
    fixed = actions.Entry("cash_in", TODAY, amount_eur=350.0, reasoning="cash row")
    actions.correct(session, c, row, fixed, reason="It was 350", by="1")
    assert book.sleeve(session, c).cash_eur == Dec("350")
    assert count(session, Transaction, kind="cash_in") == 2
