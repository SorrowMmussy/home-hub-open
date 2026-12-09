"""Sleeve D: the position plan. Three equal tranches, one hard stop, sized from
the worst case on day one. Made-up numbers only: NWTL first bought at 30.10."""

import json
from dataclasses import replace
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

import pytest

from homehub_trading.contrarian.params import PlanParams
from homehub_trading.contrarian.sizing import (
    Plan,
    cents_down,
    dec,
    level_on,
    loss_at_stop,
    make_plan,
    risk_budget,
    shown,
    within,
    worst_case_share,
)

PP = PlanParams()
D = Decimal
ENTRY = 30.10


def plan(
    capital: float = 20_000.0,
    *,
    d_pct: float = 0.13,
    risk: float = 0.005,
    size: str = "full",
    entry: float | str = ENTRY,
    p: PlanParams = PP,
    sleeve_budget: float | str | None = None,
) -> Plan:
    budget = capital * d_pct if sleeve_budget is None else sleeve_budget
    return make_plan(
        entry, capital_eur=capital, risk_per_trade=risk, sleeve_budget_eur=budget, p=p, size=size
    )


def whole(eur: Decimal) -> Decimal:
    """Whole euros, as the plan table shows them."""
    return eur.quantize(D(1), rounding=ROUND_HALF_UP)


# -------------------------------------------------------------- the worked example


def test_the_plan_for_20_000_with_d_at_13_percent_and_a_first_entry_at_30_10() -> None:
    made = plan()
    assert made.size == "full" and made.tranches == 3 and made.capped_by == "risk"
    assert made.risk_budget_eur == D("100")
    assert made.planned_eur == D("294.91")  # 100 / 0.339076 = 294.9195..., rounded down
    assert made.tranche_eur == D("98.30")  # 294.91 / 3 = 98.3033..., rounded down
    assert made.first_entry == D("30.10")
    assert made.levels == (D("30.10"), D("25.585"), D("21.07"))  # exact: factor x first entry
    assert made.stop == D("16.555")
    assert [shown(level) for level in made.levels] == [D("30.10"), D("25.59"), D("21.07")]
    assert shown(made.stop) == D("16.56")


def test_the_worst_case_is_33_9_percent_of_the_planned_position() -> None:
    share = worst_case_share(PP.tranches, PP.stop)
    assert share.quantize(D("0.000001")) == D("0.339076")
    assert float(share) == pytest.approx(1 - 0.55 * (1 + 1 / 0.85 + 1 / 0.70) / 3, abs=1e-15)
    assert plan().worst_loss_share == share


@pytest.mark.parametrize(
    ("tranches", "stop", "share"),
    [
        ((1.0,), 0.55, "0.45"),  # one buy, sold 45 % lower
        ((1.0,), 0.5, "0.5"),
        ((1.0, 0.5), 0.25, "0.625"),  # 1 - 0.25 x mean(1, 2)
        ((1, "0.8"), D("0.4"), "0.55"),  # any number a person can type
    ],
)
def test_the_worst_case_share_is_one_minus_the_stop_times_the_mean_inverse_level(
    tranches: tuple[Any, ...], stop: Any, share: str
) -> None:
    assert worst_case_share(tranches, stop) == D(share)


@pytest.mark.parametrize(
    ("capital", "sleeve", "risk", "planned", "tranche", "planned_shown", "tranche_shown"),
    [
        (20_000, "2600", "100", "294.91", "98.30", "295", "98"),
        (50_000, "6500", "250", "737.29", "245.76", "737", "246"),
        (100_000, "13000", "500", "1474.59", "491.53", "1475", "492"),
    ],
)
def test_each_row_of_the_sizing_table(
    capital: int,
    sleeve: str,
    risk: str,
    planned: str,
    tranche: str,
    planned_shown: str,
    tranche_shown: str,
) -> None:
    made = plan(capital)
    assert made.settings["sleeve_budget_eur"] == float(sleeve)
    assert made.risk_budget_eur == D(risk)
    assert (made.planned_eur, made.tranche_eur) == (D(planned), D(tranche))
    assert (whole(made.planned_eur), whole(made.tranche_eur)) == (
        D(planned_shown),
        D(tranche_shown),
    )
    assert shown(made.stop) == D("16.56")  # the stop follows the first entry, never the capital
    assert made.capped_by == "risk"


# ------------------------------------------------------------------- size and the caps


def test_a_half_size_position_risks_half_the_budget() -> None:
    full, half = plan(), plan(size="half")
    assert half.size == "half" and half.risk_budget_eur == D("50")
    assert half.planned_eur == D("147.45") and half.tranche_eur == D("49.15")
    assert (half.levels, half.stop) == (full.levels, full.stop)  # the prices do not depend on it
    assert half.worst_loss_eur <= D("50") < full.worst_loss_eur


def test_the_half_size_share_is_a_setting() -> None:
    quarter = replace(PP, half_size=0.25)
    assert risk_budget(20_000, 0.005, "half", quarter) == D("25")
    assert risk_budget(20_000, 0.005, "full", quarter) == D("100")
    assert plan(size="half", p=quarter).planned_eur == D("73.72")


@pytest.mark.parametrize("size", ["double", "", "FULL", "quarter"])
def test_a_size_is_full_or_half_and_nothing_else(size: str) -> None:
    with pytest.raises(ValueError, match="full or half"):
        plan(size=size)


def test_the_risk_budget_is_the_modules_risk_per_trade_never_more() -> None:
    assert risk_budget(20_000, 0.005, "full", PP) == D("100")
    assert risk_budget("25000", D("0.01"), "full", PP) == D("250")
    assert risk_budget(20_000, 0.02, "full", PP) == D("400")  # the ceiling of the setting itself
    assert risk_budget(20_000, 0.02, "half", PP) == D("200")


def test_the_plan_is_capped_by_the_sleeve_budget_over_the_positions() -> None:
    capped = plan(sleeve_budget=2_000)  # 2,000 / 8 = 250 < 294.91
    assert capped.capped_by == "budget"
    assert capped.planned_eur == D("250.00") and capped.tranche_eur == D("83.33")
    assert capped.risk_budget_eur == D("100")
    assert capped.worst_loss_eur == D("250.00") * capped.worst_loss_share < D("85")


@pytest.mark.parametrize(
    ("sleeve_budget", "capped_by", "planned"),
    [
        ("2359.36", "risk", "294.91"),  # 294.92 a position: just over what the risk allows
        ("2359.28", "budget", "294.91"),  # 294.91 a position: just under it
        ("2359.20", "budget", "294.90"),
        ("0", "budget", "0.00"),
        ("-50", "budget", "0.00"),  # never a negative position
    ],
)
def test_the_cap_at_its_threshold(sleeve_budget: str, capped_by: str, planned: str) -> None:
    made = plan(sleeve_budget=sleeve_budget)
    assert (made.capped_by, made.planned_eur) == (capped_by, D(planned))


def test_more_positions_make_each_one_smaller() -> None:
    ten = plan(p=replace(PP, max_positions=10))  # 2,600 / 10 = 260
    assert (ten.capped_by, ten.planned_eur) == ("budget", D("260.00"))
    one = plan(p=replace(PP, max_positions=1))  # the risk budget decides alone
    assert (one.capped_by, one.planned_eur) == ("risk", D("294.91"))


def test_at_twice_the_risk_the_budget_decides_and_the_loss_stays_under_the_risk_budget() -> None:
    made = plan(risk=0.01)  # 200 / 0.339076 = 589.83 > 2,600 / 8
    assert (made.capped_by, made.planned_eur, made.tranche_eur) == (
        "budget",
        D("325.00"),
        D("108.33"),
    )
    assert made.worst_loss_eur < made.risk_budget_eur == D("200")
    roomy = plan(risk=0.01, d_pct=0.5)  # 10,000 / 8 = 1,250
    assert (roomy.capped_by, roomy.planned_eur) == ("risk", D("589.83"))


@pytest.mark.parametrize("capital", [1_000, 19_999.99, 20_000, 33_333, 250_000])
@pytest.mark.parametrize("size", ["full", "half"])
def test_the_worst_case_never_costs_more_than_the_risk_budget(capital: float, size: str) -> None:
    made = plan(capital, size=size)
    assert made.worst_loss_eur == made.planned_eur * made.worst_loss_share
    assert made.worst_loss_eur <= made.risk_budget_eur
    assert made.tranche_eur * made.tranches <= made.planned_eur  # three equal parts, rounded down
    assert made.planned_eur - made.tranche_eur * made.tranches < D("0.03")


def test_the_plan_remembers_the_settings_it_was_made_with() -> None:
    assert plan().settings == {
        "capital_eur": 20_000.0,
        "risk_per_trade": 0.005,
        "sleeve_budget_eur": 2_600.0,
        "max_positions": 8,
        "tranches": [1.0, 0.85, 0.70],
        "stop": 0.55,
        "half_size": 0.5,
        "size_tolerance": 0.05,
    }


@pytest.mark.parametrize("entry", [0, -1, "0.00", -30.10])
def test_the_first_entry_price_must_be_above_zero(entry: float | str) -> None:
    with pytest.raises(ValueError, match="above zero"):
        plan(entry=entry)


def test_other_tranche_factors_give_other_levels() -> None:
    two = plan(p=PlanParams(tranches=(1.0, 0.8), stop=0.5), entry="40")
    assert two.levels == (D("40.0"), D("32.0")) and two.stop == D("20.0") and two.tranches == 2
    assert two.worst_loss_share == D("0.4375")  # 1 - 0.5 x mean(1, 1.25)
    assert two.planned_eur == D("228.57") and two.tranche_eur == D("114.28")


# ------------------------------------------------------------------- exact numbers


@pytest.mark.parametrize(
    ("value", "exact"),
    [(30.1, "30.1"), (25.585, "25.585"), (0.1, "0.1"), ("30.10", "30.10"), (3, "3")],
)
def test_dec_is_the_number_a_person_would_type(value: float | str, exact: str) -> None:
    assert dec(value) == D(exact) and str(dec(value)) == exact


def test_dec_leaves_a_decimal_alone() -> None:
    value = D("16.555")
    assert dec(value) is value


@pytest.mark.parametrize(
    ("level", "displayed"),
    [
        ("25.585", "25.59"),  # half up ...
        (25.585, "25.59"),  # ... also for the float a price arrives as
        ("16.555", "16.56"),
        ("21.07", "21.07"),
        ("25.5849", "25.58"),
        ("0.125", "0.13"),  # not half even
        ("0.135", "0.14"),
        ("30.1", "30.10"),
    ],
)
def test_a_level_is_shown_half_up_to_the_cent(level: float | str, displayed: str) -> None:
    assert str(shown(level)) == displayed


@pytest.mark.parametrize(
    ("eur", "down"),
    [("98.3033", "98.30"), ("98.309", "98.30"), ("294.9195", "294.91"), ("0.019", "0.01")],
)
def test_eur_sizes_are_rounded_down_to_the_cent(eur: str, down: str) -> None:
    assert str(cents_down(D(eur))) == down


@pytest.mark.parametrize(
    ("price", "level", "inside"),
    [
        (25.585, "25.585", True),  # at the level
        (25.5851, "25.585", False),  # a hundredth of a cent over
        (25.5849, "25.585", True),
        ("25.585", 25.585, True),
        (25.59, "25.585", False),  # what the level is shown as is already over it
        (16.555, "16.555", True),
        (21.07, "21.07", True),
        (21.070001, "21.07", False),
    ],
)
def test_within_compares_exact_decimals(
    price: float | str, level: float | str, inside: bool
) -> None:
    assert within(price, level) is inside


def test_the_levels_of_a_plan_by_tranche_number() -> None:
    made = plan()
    assert [made.level(n) for n in (1, 2, 3)] == [D("30.10"), D("25.585"), D("21.07")]
    assert made.level(0) is None and made.level(4) is None and made.level(-1) is None
    assert within(25.585, made.levels[1]) and not within(25.59, made.levels[1])


# ------------------------------------------------------------------- JSON and splits


@pytest.mark.parametrize("size", ["full", "half"])
def test_a_plan_survives_json(size: str) -> None:
    made = plan(size=size)
    assert Plan.from_json(made.to_json()) == made
    stored = json.loads(json.dumps(made.to_json()))  # as the database column holds it
    assert Plan.from_json(stored) == made
    assert stored["levels"] == ["30.10", "25.585", "21.07"] and stored["stop"] == "16.555"
    assert stored["planned_eur"] == "294.91" if size == "full" else stored["planned_eur"]


def test_a_plan_read_without_settings_has_none() -> None:
    data = plan().to_json()
    del data["settings"]
    assert Plan.from_json(data) == replace(plan(), settings={})


def test_a_two_for_one_split_halves_the_stop_and_the_levels_and_leaves_the_euros() -> None:
    before = plan()
    after = before.after_split(2)
    assert after.first_entry == D("15.05")
    assert after.levels == (D("15.05"), D("12.7925"), D("10.535"))
    assert after.stop == D("8.2775")
    for name in ("planned_eur", "tranche_eur", "risk_budget_eur", "worst_loss_eur"):
        assert getattr(after, name) == getattr(before, name), name
    assert (after.size, after.capped_by, after.worst_loss_share, after.settings) == (
        before.size,
        before.capped_by,
        before.worst_loss_share,
        before.settings,
    )
    # every ratio is unchanged: the stop is still 55 % of the first entry
    assert after.stop / after.first_entry == D("0.55")


@pytest.mark.parametrize("ratio", [2, "2", 2.0, D(2)])
def test_a_split_ratio_may_be_typed_any_way(ratio: float | str | Decimal) -> None:
    assert plan().after_split(ratio).stop == D("8.2775")


def test_a_reverse_split_raises_the_prices_and_undoes_a_split() -> None:
    before = plan()
    assert before.after_split("0.1").stop == D("165.55")
    assert before.after_split(2).after_split("0.5") == before
    assert before.after_split(1) == before


@pytest.mark.parametrize("ratio", [0, -2, "0.0"])
def test_a_split_ratio_must_be_above_zero(ratio: float | str) -> None:
    with pytest.raises(ValueError, match="split ratio"):
        plan().after_split(ratio)


@pytest.mark.parametrize(
    ("level", "ratios", "then"),
    [
        ("12.7925", [2], "25.585"),  # a level of today on the basis before a 2-for-1 split
        ("12.7925", [], "12.7925"),
        ("2", [2, 3], "12"),  # two splits since
        ("165.55", ["0.1"], "16.555"),  # a reverse split
    ],
)
def test_a_level_on_the_price_basis_of_an_earlier_day(
    level: str, ratios: list[float | str], then: str
) -> None:
    assert level_on(level, ratios) == D(then)


def test_level_on_undoes_after_split() -> None:
    before = plan()
    after = before.after_split(2)
    assert [level_on(level, [2]) for level in after.levels] == list(before.levels)
    assert level_on(after.stop, [2]) == before.stop


# ------------------------------------------------------------------- the loss at the stop


def test_the_loss_at_the_stop_of_the_whole_plan_is_inside_the_risk_budget() -> None:
    made = plan()
    fills = [(made.tranche_eur, level) for level in made.levels]
    loss = loss_at_stop(fills, made.stop)
    assert abs(loss - made.tranche_eur * 3 * made.worst_loss_share) < D("1e-20")
    assert D("99.99") < loss <= made.risk_budget_eur
    assert loss <= made.worst_loss_eur  # the tranches are rounded down, the plan is not


@pytest.mark.parametrize(
    ("fills", "stop", "loss"),
    [
        ([(100, 20)], 10, "50"),  # half the price gone, half the money gone
        ([(100, 20), (100, 12.5)], 10, "70"),  # 50 + 20
        ([(98.30, 30.10)], 16.555, "44.2350"),  # the first tranche alone: 45 %
        ([(100, 10)], 10, "0"),  # bought at the stop
        ([(100, 8)], 10, "-25"),  # bought under it: sold at the stop is a gain
        ([], 16.555, "0"),
        ([("98.30", "30.10")], "0", "98.30"),  # no stop: everything
    ],
)
def test_loss_at_stop(fills: list[tuple[Any, Any]], stop: Any, loss: str) -> None:
    assert loss_at_stop(fills, stop) == D(loss)


def test_a_cheaper_fill_loses_less_at_the_stop() -> None:
    made = plan()
    at_level = loss_at_stop([(made.tranche_eur, made.levels[1])], made.stop)
    below = loss_at_stop([(made.tranche_eur, "24.00")], made.stop)
    assert below < at_level


# ------------------------------------------------------------------- settings


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"max_positions": 0}, "MAX_POSITIONS must be between 1 and 10"),
        ({"max_positions": 11}, "MAX_POSITIONS must be between 1 and 10"),
        ({"tranches": ()}, "TRANCHES must start at 1.0 and fall"),
        ({"tranches": (0.9, 0.8)}, "TRANCHES must start at 1.0 and fall"),
        ({"tranches": (1.0, 0.85, 0.85)}, "TRANCHES must start at 1.0 and fall"),
        ({"tranches": (1.0, 0.85, 0.9)}, "TRANCHES must start at 1.0 and fall"),
        ({"tranches": (1.0, 1.1)}, "TRANCHES must start at 1.0 and fall"),
        ({"stop": 0.0}, "STOP must be above 0 and under the lowest tranche"),
        ({"stop": -0.1}, "STOP must be above 0 and under the lowest tranche"),
        ({"stop": 0.70}, "STOP must be above 0 and under the lowest tranche"),
        ({"stop": 0.75}, "STOP must be above 0 and under the lowest tranche"),
        ({"half_size": 0.0}, "HALF_SIZE must be above 0 and at most 1"),
        ({"half_size": 1.01}, "HALF_SIZE must be above 0 and at most 1"),
        ({"size_tolerance": -0.01}, "SIZE_TOLERANCE must be between 0 and 1"),
        ({"size_tolerance": 1.0}, "SIZE_TOLERANCE must be between 0 and 1"),
        ({"reentry_sessions": -1}, "must not be negative"),
        ({"add_spacing": -1}, "must not be negative"),
        ({"max_weight": 0.0}, "MAX_WEIGHT must be above 0 and at most 1"),
        ({"max_weight": 1.01}, "MAX_WEIGHT must be above 0 and at most 1"),
    ],
)
def test_plan_settings_outside_their_range_are_refused(
    change: dict[str, Any], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        replace(PP, **change)


@pytest.mark.parametrize(
    "change",
    [
        {"max_positions": 1},
        {"max_positions": 10},
        {"tranches": (1.0,)},
        {"stop": 0.69},
        {"stop": 0.01},
        {"half_size": 1.0},
        {"size_tolerance": 0.0},
        {"size_tolerance": 0.99},
        {"reentry_sessions": 0, "add_spacing": 0},
        {"max_weight": 1.0},
    ],
)
def test_plan_settings_at_the_edge_of_their_range_are_accepted(change: dict[str, Any]) -> None:
    assert replace(PP, **change) != PP


def test_the_defaults_are_the_spec_s() -> None:
    assert (PP.max_positions, PP.tranches, PP.stop) == (8, (1.0, 0.85, 0.70), 0.55)
    assert (PP.half_size, PP.size_tolerance) == (0.5, 0.05)
    assert (PP.reentry_sessions, PP.add_spacing, PP.max_weight) == (60, 10, 0.20)
