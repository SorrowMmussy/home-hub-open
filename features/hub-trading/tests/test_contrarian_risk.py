"""Sleeve D in the risk layer: ``risk.check`` decides every suggested buy
and audits every recorded one. Pure: the plans, accounts and gates are built by hand. Made-up
numbers only: a first entry at 30.10, capital 20,000, sleeve D at 13 %.

The same rules on the Hub database: ``tests/test_contrarian_book.py``.
"""

from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from homehub_trading import risk
from homehub_trading.contrarian.params import PlanParams
from homehub_trading.contrarian.sizing import Plan, dec, loss_at_stop, make_plan
from homehub_trading.risk import (
    MAX_POSITIONS,
    STOP_SLEEVES,
    AccountRisk,
    Decision,
    RiskLimits,
    SleeveRisk,
    Tranche,
    check,
)
from homehub_trading.settings import SignalsSettings
from homehub_trading.signals.types import SLEEVES, Action, Position, Signal, Sleeve

DAY = date(2026, 11, 20)
PP = PlanParams()
ENTRY = 30.10
CAPITAL = 20_000.0
D_SETTINGS = SignalsSettings(capital_eur=CAPITAL, d_pct=0.13, risk_per_trade=0.005)
LIMITS = RiskLimits.from_settings(D_SETTINGS)
PLAN = make_plan(
    ENTRY, capital_eur=CAPITAL, risk_per_trade=0.005, sleeve_budget_eur=2_600, p=PP, size="full"
)
HALF = make_plan(
    ENTRY, capital_eur=CAPITAL, risk_per_trade=0.005, sleeve_budget_eur=2_600, p=PP, size="half"
)
BUY_PRICE = 32.26  # the worked example's buy price: every level of the plan is under it


def signal(
    price: float = ENTRY, size: float | Decimal | None = None, symbol: str = "NWTL"
) -> Signal:
    return Signal(
        "D",
        symbol,
        Action.BUY,
        price,
        DAY,
        DAY,
        stop=float(PLAN.stop),
        size_eur=float(PLAN.tranche_eur if size is None else size),
    )


def held(n: int) -> dict[str, Position]:
    return {f"H{i}": Position("D", f"H{i}", 3.0, 30.0, DAY, 98.0) for i in range(n)}


def account(
    *,
    cash: float = 2_600.0,
    equity: float = 2_600.0,
    peak: float = 2_600.0,
    paused: bool = False,
    reason: str = "",
    positions: dict[str, Position] | None = None,
    day_start: float | None = None,
    week_start: float | None = None,
    d: bool = True,
) -> AccountRisk:
    sleeves = {}
    if d:
        sleeves["D"] = SleeveRisk(
            equity_eur=equity,
            cash_eur=cash,
            peak_eur=peak,
            paused=paused,
            paused_reason=reason,
            positions=positions or {},
        )
    return AccountRisk(
        DAY,
        equity,
        equity if day_start is None else day_start,
        equity if week_start is None else week_start,
        sleeves,  # type: ignore[arg-type]
    )


def first(**fields: object) -> Tranche:
    return replace(Tranche(PLAN, PP, 1), **fields)  # type: ignore[arg-type]


def add(n: int = 2, **fields: object) -> Tranche:
    """Tranche ``n`` with the thesis gate open: valued, quality fine, 10 sessions since."""
    gate: dict[str, object] = {
        "filled_eur": float(PLAN.tranche_eur) * (n - 1),
        "buy_price": BUY_PRICE,
        "sessions_since_last": PP.add_spacing,
    }
    return replace(Tranche(PLAN, PP, n), **(gate | fields))  # type: ignore[arg-type]


def at_level(n: int) -> float:
    level = PLAN.level(n)
    assert level is not None
    return float(level)


def decide(t: Tranche | None, price: float = ENTRY, **kw: object) -> Decision:
    size = kw.pop("size", None)
    return check(signal(price, size), account(**kw), LIMITS, t)  # type: ignore[arg-type]


# --------------------------------------------------------------- the plan's own tranches


def test_a_first_tranche_inside_the_plan_is_allowed() -> None:
    d = decide(first())
    assert (d.allowed, d.rule, d.size_eur) == (True, "ok", float(PLAN.tranche_eur))


@pytest.mark.parametrize("n", [2, 3])
def test_tranche_2_and_3_at_their_level_with_the_gate_open_are_allowed_ac23(n: int) -> None:
    d = decide(add(n), at_level(n))
    assert (d.allowed, d.rule) == (True, "ok")


def test_the_level_is_compared_as_an_exact_decimal() -> None:
    """25.585 is the level: 25.585 is in, 25.59 (what the screen shows) is out."""
    assert decide(add(2), 25.585).allowed
    d = decide(add(2), 25.59)
    assert (d.allowed, d.rule) == (False, "tranche_plan")
    assert "25.59" in d.reason


@pytest.mark.parametrize(
    ("gate", "price", "words"),
    [
        ({"open_major_check": True}, None, "a major thesis check is open"),
        ({}, 26.00, "at or below 25.59"),  # above its level
        ({"sessions_since_last": 9}, None, "10 sessions since the last one (9 so far)"),
        ({"failed_quality": ("C5",)}, None, "quality check C5 fails"),
        ({"buy_price": 25.00}, None, "at or below the buy price 25.00"),  # above the buy price
        ({"buy_price": None}, None, "not valued"),
        ({"exit_due": True}, None, "due to be sold"),
    ],
)
def test_the_thesis_gate_denies_tranche_2_and_names_its_rule_ac23(
    gate: dict[str, object], price: float | None, words: str
) -> None:
    d = decide(add(2, **gate), price if price is not None else at_level(2))
    assert (d.allowed, d.rule) == (False, "tranche_plan")
    assert words in d.reason


def test_the_gate_opens_once_every_condition_holds_ac23() -> None:
    blocked = add(2, open_major_check=True, sessions_since_last=3, failed_quality=("C2",))
    assert not decide(blocked, at_level(2)).allowed
    opened = replace(blocked, open_major_check=False, sessions_since_last=10, failed_quality=())
    assert decide(opened, at_level(2)).allowed


def test_the_first_tranche_has_no_thesis_gate() -> None:
    """The gate is for adds: a first buy with a check open is a new position, judged by the
    owner's checklist and the screen."""
    assert decide(first(open_major_check=True, sessions_since_last=0)).allowed


@pytest.mark.parametrize("n", [0, 4, 5])
def test_there_is_no_tranche_outside_the_plan_ac24(n: int) -> None:
    d = decide(add(n), at_level(3) * 0.9)
    assert (d.allowed, d.rule) == (False, "tranche_plan")
    assert f"no tranche {n}" in d.reason


def test_a_buy_without_a_plan_is_denied() -> None:
    d = decide(None)
    assert (d.allowed, d.rule) == (False, "tranche_plan")


# ------------------------------------------------------------------- sizes and the money


def test_a_suggested_tranche_over_its_planned_size_is_denied_ac24() -> None:
    d = decide(first(), size=float(PLAN.tranche_eur) + 0.02)
    assert (d.allowed, d.rule) == (False, "size_cap")
    assert decide(first(), size=float(PLAN.tranche_eur)).allowed


@pytest.mark.parametrize(("share", "allowed"), [(1.05, True), (1.051, False)])
def test_a_recorded_fill_may_be_up_to_5_percent_over_its_size_ac25(
    share: float, allowed: bool
) -> None:
    size = float(PLAN.tranche_eur) * share
    d = decide(first(suggested=False), size=size)
    assert d.allowed is allowed
    assert d.rule == ("ok" if allowed else "size_cap")


def test_the_position_never_grows_past_the_plan() -> None:
    """Three recorded tranches each 5 % over are inside; the plan's total is the limit."""
    over = float(PLAN.tranche_eur) * 1.05
    ok = add(3, suggested=False, filled_eur=2 * over)
    assert decide(ok, at_level(3), size=over).allowed
    too_much = add(3, suggested=False, filled_eur=2 * over + 10)
    d = decide(too_much, at_level(3), size=over)
    assert (d.allowed, d.rule) == (False, "size_cap")
    assert "above the planned" in d.reason


def test_a_plan_without_a_stop_under_the_price_is_denied_ac24() -> None:
    no_stop = replace(PLAN, stop=Decimal(0))
    d = decide(first(plan=no_stop))
    assert (d.allowed, d.rule) == (False, "no_stop")
    above = replace(PLAN, stop=Decimal("30.10"))  # a stop at the price protects nothing
    assert decide(first(plan=above)).rule == "no_stop"


def test_a_ninth_position_is_denied_and_an_add_to_the_eighth_is_not_ac24() -> None:
    eight = held(8)
    d = decide(first(), positions=eight)
    assert (d.allowed, d.rule) == (False, "max_positions")
    assert "8 positions" in d.reason
    assert decide(first(), positions=held(7)).allowed
    assert decide(add(2), at_level(2), positions=eight).allowed  # counted on first tranches


def test_the_max_positions_setting_is_read() -> None:
    limits = RiskLimits.from_settings(D_SETTINGS, d_max_positions=3)
    assert limits.max_positions["D"] == 3
    d = check(signal(), account(positions=held(3)), limits, first())
    assert d.rule == "max_positions"


def test_correcting_the_first_buy_of_the_eighth_position_is_not_a_ninth() -> None:
    """A corrected first buy is audited again while its own position is open: the position
    counts once, not twice."""
    eight = held(7) | {"NWTL": Position("D", "NWTL", 3.0, 30.1, DAY, 98.0)}
    assert decide(first(suggested=False), positions=eight).allowed


def test_a_buy_that_would_take_cash_under_zero_is_denied_ac24() -> None:
    d = decide(first(), cash=98.00)
    assert (d.allowed, d.rule) == (False, "budget")
    assert d.reason.startswith("no_leverage")
    assert decide(first(), cash=float(PLAN.tranche_eur)).allowed  # to the last cent is fine


def test_a_negative_cash_balance_is_shown_as_zero_in_the_reason() -> None:
    d = decide(first(), cash=-50.0)
    assert d.rule == "budget" and "EUR 0.00" in d.reason


def test_no_budget_set_means_no_buy_can_be_planned() -> None:
    d = check(signal(), account(d=False), RiskLimits.from_settings(SignalsSettings()), first())
    assert (d.allowed, d.rule, d.reason) == (False, "budget", "Sleeve D has no budget")


def test_a_plan_over_the_risk_budget_is_denied() -> None:
    """A plan made with 1 % per trade checked against today's 0.5 %."""
    big = make_plan(ENTRY, capital_eur=CAPITAL, risk_per_trade=0.01, sleeve_budget_eur=10_000, p=PP)
    d = decide(first(plan=big), size=float(big.tranche_eur), cash=5_000)
    assert (d.allowed, d.rule) == (False, "risk_per_trade")


# ---------------------------------------------------------------------------- reentry


def test_a_first_tranche_right_after_a_forced_exit_is_denied_ac24() -> None:
    why = "closed on a stop 12 sessions ago: a new position waits 60 sessions"
    d = decide(first(reentry=why))
    assert (d.allowed, d.rule, d.reason) == (False, "reentry", why)


def test_reentry_is_about_first_tranches_only() -> None:
    assert decide(add(2, reentry="closed on a stop"), at_level(2)).allowed


# --------------------------------------------------------------------------- caution


def test_a_caution_flag_allows_only_a_half_size_plan_ac19() -> None:
    d = decide(first(half_only=True))
    assert (d.allowed, d.rule) == (False, "risk_per_trade")
    assert "half-size" in d.reason
    ok = decide(first(plan=HALF, half_only=True), size=float(HALF.tranche_eur))
    assert ok.allowed


def test_a_half_size_plan_risks_half_the_budget() -> None:
    assert HALF.planned_eur == PLAN.planned_eur / 2 or abs(
        HALF.planned_eur * 2 - PLAN.planned_eur
    ) <= Decimal("0.01")
    assert HALF.risk_budget_eur == PLAN.risk_budget_eur / 2


# ---------------------------------------------------------------- the account's rules


def test_a_paused_sleeve_denies_every_buy_with_the_kill_switch_ac28() -> None:
    why = "down 25% from its peak: no new buys until `risk reset D`"
    for t, price in ((first(), ENTRY), (add(2), at_level(2))):
        d = decide(t, price, paused=True, reason=why)
        assert (d.allowed, d.rule, d.reason) == (False, "kill_switch", why)


@pytest.mark.parametrize("action", [Action.SELL, Action.TRIM, Action.HOLD, Action.REVIEW])
def test_sales_are_never_blocked_ac28(action: Action) -> None:
    sale = replace(signal(), action=action)
    d = check(sale, account(paused=True, reason="paused", cash=-10), LIMITS, None)
    assert d.allowed


def test_daily_and_weekly_loss_limits_apply_to_d_unchanged() -> None:
    assert decide(first(), equity=19_590, day_start=20_000).rule == "daily_loss"
    assert decide(first(), equity=19_190, day_start=19_200, week_start=20_000).rule == "weekly_loss"
    assert decide(first(), equity=19_610, day_start=20_000).allowed


def test_the_kill_switch_of_d_is_25_percent_by_default_ac28() -> None:
    assert SignalsSettings().kill_for("D") == 0.25
    assert SignalsSettings(kill_drawdown=0.15).kill_for("D") == 0.25  # D has its own default
    assert SignalsSettings().kill_for("A") == 0.10
    env = {"HUB_TRADING_KILL_DRAWDOWN_BY_SLEEVE": "D=0.3,A=0.2"}
    s = SignalsSettings.from_env(env)
    assert (s.kill_for("D"), s.kill_for("A"), s.kill_for("B")) == (0.3, 0.2, 0.10)


# ------------------------------------------------------------------ sleeves A to OH


def test_with_d_unset_the_budgets_of_a_b_c_and_oh_are_the_defaults_ac29() -> None:
    """The split shares what is left after the OH pot."""
    s = SignalsSettings()
    assert s.d_pct == 0.0 and s.budget("D") == 0.0
    expected: dict[Sleeve, float] = {
        "A": 30_600.0,
        "B": 29_700.0,
        "C": 29_700.0,
        "C_ALT": 29_700.0,
        "OH": 10_000.0,
    }
    assert {k: round(s.budget(k), 6) for k in expected} == expected
    assert SignalsSettings.from_env({}).budget("D") == 0.0


def test_with_a_budget_d_is_taken_off_the_top() -> None:
    s = SignalsSettings(d_pct=0.2)
    assert s.budget("D") == 20_000.0
    assert {k: round(s.budget(k), 6) for k in ("A", "B", "C", "OH")} == {
        "A": 23_800.0,
        "B": 23_100.0,
        "C": 23_100.0,
        "OH": 10_000.0,
    }


def test_d_is_a_stop_sleeve_with_eight_positions_but_never_a_paper_book_ac29() -> None:
    assert "D" in STOP_SLEEVES and MAX_POSITIONS["D"] == 8
    assert "D" not in SLEEVES  # the JSON ledger and the backtests know A to OH only


def test_the_rules_of_sleeves_a_to_oh_ignore_a_tranche() -> None:
    """The other sleeves keep their own rules: ``no_adding`` stays theirs."""
    c = Signal("C", "NVDA", Action.BUY, 100.0, DAY, DAY + timedelta(days=3), stop=92, size_eur=400)
    s = SignalsSettings()
    sleeves = {
        "C": SleeveRisk(
            2_000, 2_000, 2_000, positions={"NVDA": Position("C", "NVDA", 1, 90, DAY, 90)}
        )
    }
    acct = AccountRisk(DAY, 6_000, 6_000, 6_000, sleeves)  # type: ignore[arg-type]
    assert check(c, acct, RiskLimits.from_settings(s), first()).rule == "no_adding"


# ------------------------------------------------------------------------- property 7


@settings(max_examples=300, deadline=None)
@given(
    capital=st.floats(1_000, 1_000_000),
    d_pct=st.floats(0.05, 0.5),
    risk_share=st.floats(0.001, 0.02),
    entry=st.decimals("0.50", "2000", places=2),
    size=st.sampled_from(["full", "half"]),
    positions=st.integers(1, 10),
    fills=st.lists(st.tuples(st.floats(0.0, 1.0), st.floats(0.3, 1.0)), min_size=0, max_size=3),
    recorded=st.booleans(),
)
def test_the_loss_at_the_stop_never_exceeds_the_risk_budget_property_7_ac22(
    capital: float,
    d_pct: float,
    risk_share: float,
    entry: Decimal,
    size: str,
    positions: int,
    fills: list[tuple[float, float]],
    recorded: bool,
) -> None:
    """For any fills at or under the tranche levels and of at most the planned sizes, the loss
    at the stop is at most the risk budget plus 1 cent (times 1.05 for recorded fills inside
    the size tolerance)."""
    p = replace(PP, max_positions=positions)
    made = make_plan(
        entry,
        capital_eur=capital,
        risk_per_trade=risk_share,
        sleeve_budget_eur=capital * d_pct,
        p=p,
        size=size,
    )
    room = Decimal(1) + dec(p.size_tolerance) if recorded else Decimal(1)
    paid = []
    for n, (size_share, price_share) in enumerate(fills, start=1):
        level = made.level(n)
        assert level is not None
        price = level * dec(price_share)  # at or under the level
        if price <= 0:
            continue
        paid.append((made.tranche_eur * room * dec(size_share), price))
    loss = loss_at_stop(paid, made.stop)
    assert loss <= made.risk_budget_eur * room + Decimal("0.01")


@settings(max_examples=200, deadline=None)
@given(
    price_share=st.floats(0.3, 1.0),
    n=st.integers(1, 3),
    size_share=st.floats(0.01, 1.0),
)
def test_what_the_risk_layer_allows_stays_inside_the_risk_budget(
    price_share: float, n: int, size_share: float
) -> None:
    """Every tranche ``risk.check`` allows keeps the plan's worst case inside the budget."""
    level = PLAN.level(n)
    assert level is not None
    price = float(level) * price_share
    size = float(PLAN.tranche_eur) * size_share
    t = add(n) if n > 1 else first()
    d = check(signal(price, size), account(), LIMITS, t)
    if d.allowed:
        filled = [(PLAN.tranche_eur, lvl) for lvl in PLAN.levels[: n - 1]]
        loss = loss_at_stop([*filled, (dec(size), dec(price))], PLAN.stop)
        assert loss <= PLAN.risk_budget_eur + Decimal("0.01")


def test_the_plan_of_ac21_is_what_the_risk_layer_sees() -> None:
    p: Plan = PLAN
    assert (p.planned_eur, p.tranche_eur) == (Decimal("294.91"), Decimal("98.30"))
    assert risk.check(signal(), account(), LIMITS, first()).allowed
