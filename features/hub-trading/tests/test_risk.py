"""Every risk rule blocks with its reason; exits always pass; sizes never grow after losses."""

from dataclasses import replace
from datetime import date, timedelta

import pytest

from homehub_trading.risk import (
    AccountRisk,
    RiskLimits,
    SleeveRisk,
    check,
    size_for_risk,
)
from homehub_trading.settings import SignalsSettings
from homehub_trading.signals.types import Action, Position, Signal, Sleeve

DAY = date(2026, 11, 20)
SETTINGS = SignalsSettings(capital_eur=11_000.0)
LIMITS = RiskLimits.from_settings(SETTINGS)


def buy(
    sleeve: Sleeve = "C",
    symbol: str = "NVDA",
    size: float = 400.0,
    stop: float | None = 92.0,
    price: float = 100.0,
) -> Signal:
    return Signal(
        sleeve, symbol, Action.BUY, price, DAY, DAY + timedelta(days=3), stop=stop, size_eur=size
    )


def account(
    equity: float = 11_000.0,
    day_start: float = 11_000.0,
    week_start: float = 11_000.0,
    **sleeve: object,
) -> AccountRisk:
    s = SETTINGS
    sleeves: dict[Sleeve, SleeveRisk] = {}
    keys: tuple[Sleeve, ...] = ("A", "B", "C", "OH")
    for k in keys:
        b = s.budget(k)
        sleeves[k] = SleeveRisk(equity_eur=b, cash_eur=b, peak_eur=b)
    for name, value in sleeve.items():
        setattr(sleeves["C"], name, value)
    return AccountRisk(DAY, equity, day_start, week_start, sleeves)


def test_a_normal_buy_is_allowed() -> None:
    d = check(buy(), account(), LIMITS)
    assert d.allowed and d.rule == "ok" and d.size_eur == 400.0


def test_exits_and_holds_are_always_allowed() -> None:
    acct = account(equity=8_000, paused=True)
    for action in (Action.SELL, Action.TRIM, Action.HOLD, Action.REVIEW):
        sig = replace(buy(), action=action)
        assert check(sig, acct, LIMITS).allowed


@pytest.mark.parametrize(
    ("acct", "sig", "rule"),
    [
        (account(paused=True, paused_reason="drawdown 10%"), buy(), "kill_switch"),
        (account(equity=10_770, day_start=11_000), buy(), "daily_loss"),
        (account(equity=10_550, day_start=10_560, week_start=11_000), buy(), "weekly_loss"),
        (
            account(positions={"NVDA": Position("C", "NVDA", 1, 90.0, DAY, 90.0)}),
            buy(),
            "no_adding",
        ),
        (account(), buy(stop=None), "no_stop"),
        (account(), buy(stop=101.0), "no_stop"),
        (
            account(
                positions={f"S{k}": Position("C", f"S{k}", 1, 1.0, DAY, 1.0) for k in range(6)}
            ),
            buy(),
            "max_positions",
        ),
        (account(pending_buys=6), buy(), "max_positions"),
        (account(), buy(size=400.0, stop=70.0), "risk_per_trade"),
        (account(), buy(size=600.0, stop=99.0), "size_cap"),
        (account(cash_eur=100.0), buy(size=400.0), "budget"),
    ],
)
def test_each_rule_blocks_with_its_reason(acct: AccountRisk, sig: Signal, rule: str) -> None:
    d = check(sig, acct, LIMITS)
    assert not d.allowed and d.rule == rule and d.reason


def test_budget_cut_to_cash_when_at_least_half_fits() -> None:
    d = check(buy(size=400.0), account(cash_eur=300.0), LIMITS)
    assert d.allowed and d.size_eur == 300.0 and "cut" in d.reason


def test_pending_sells_free_cash_for_a_switch() -> None:
    acct = account()
    a = acct.sleeves["A"]
    a.cash_eur, a.pending_release_eur, a.pending_sells = 0.0, 3_000.0, 1
    a.positions = {"EXUS": Position("A", "EXUS", 1, 1.0, DAY, 3_000.0)}
    d = check(buy("A", "CSPX", size=3_000.0, stop=None), acct, LIMITS)
    assert d.allowed and d.size_eur == 3_000.0


def test_oh_pot_is_never_refilled_from_other_sleeves() -> None:
    acct = account()
    acct.sleeves["OH"].cash_eur = 50.0  # the pot lost most of its money
    d = check(buy("OH", size=250.0, stop=95.0), acct, LIMITS)
    assert not d.allowed and d.rule == "budget"


def test_risk_per_trade_hard_ceiling() -> None:
    with pytest.raises(ValueError):
        RiskLimits(risk_per_trade=0.025)
    with pytest.raises(ValueError):
        SignalsSettings(risk_per_trade=0.03)


def test_sizes_come_from_capital_not_from_results() -> None:
    """No martingale: the size for a given stop is the same after a loss, a win or nothing."""
    first = size_for_risk(LIMITS, "C", 0.08)
    assert first == min(LIMITS.base_size("C"), 100.0 / 0.08)
    after_loss = size_for_risk(LIMITS, "C", 0.08)
    assert after_loss == first
    assert size_for_risk(LIMITS, "OH", 0.05) == min(LIMITS.base_size("OH"), 100 / 0.05)
    assert size_for_risk(LIMITS, "C", 0.0) == 0.0


def test_budgets_split_after_the_oh_pot() -> None:
    s = SignalsSettings()
    assert s.budget("OH") == 10_000.0
    assert s.budget("A") == pytest.approx(30_600.0)
    assert s.budget("B") == pytest.approx(29_700.0) == s.budget("C") == s.budget("C_ALT")
    keys: tuple[Sleeve, ...] = ("A", "B", "C", "OH")
    assert sum(s.budget(k) for k in keys) == pytest.approx(100_000.0)


def test_kill_switch_threshold_per_sleeve_from_env() -> None:
    s = SignalsSettings.from_env({"HUB_TRADING_KILL_DRAWDOWN_BY_SLEEVE": "A=0.3,b=0.2"})
    assert s.kill_for("A") == 0.3 and s.kill_for("B") == 0.2 and s.kill_for("C") == 0.10
    with pytest.raises(ValueError):
        SignalsSettings.from_env({"HUB_TRADING_KILL_DRAWDOWN_BY_SLEEVE": "A=2"})
