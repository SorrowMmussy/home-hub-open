"""Sleeve D: criteria C1-C13, tiers, the score, the funnel, floors and the caution flag."""

from dataclasses import replace
from datetime import date
from typing import Any

import pytest

from homehub_trading.contrarian.facts import Facts
from homehub_trading.contrarian.params import (
    DEFAULT_CRITERIA,
    ContrarianParams,
    Criterion,
    ScorePart,
    ScreenParams,
    UniverseParams,
)
from homehub_trading.contrarian.screen import (
    CRITERIA_NAMES,
    FloorCheck,
    ScreenInputs,
    caution_flag,
    evaluate,
    floors,
    funnel,
    hard_passes,
    membership,
    old_price_text,
    rank_key,
    ranks,
    screen,
)
from homehub_trading.contrarian.technicals import Technicals
from homehub_trading.contrarian.valuation import appraise
from homehub_trading.data.bars import BarSeries
from tests.dcompany import PARAMS, Co, bars, build, path

D = date.fromisoformat
SP = ScreenParams()
# A gem: every criterion passes with room and the price is under the buy price.
GEM = ScreenInputs(
    price=30.10,
    drawdown=0.62,
    revenue=4_000e6,
    revenue_at_high=3_500e6,
    growth_3y=0.09,
    fcf=440e6,
    operating_cash_flow=580e6,
    operating_cash_flow_then=470e6,
    fcf_positive_years=5,
    net_debt=200e6,
    ebitda=760e6,
    cash_and_investments=400e6,
    total_debt=300e6,
    total_debt_then=300e6,
    eps_base=4.674,
    years_back=7.5,
    revenue_multiple=2.4,
    cash_conversion=1.15,
    valued=True,
    roic=0.20,
    fair_cons=37.95,
    buy_price=32.26,
    market_value=3_010e6,
)


def but(**changes: object) -> ScreenInputs:
    return replace(GEM, **changes)  # type: ignore[arg-type]


def passed(cid: str, **changes: object) -> bool:
    return screen(but(**changes), SP).passed(cid)


def test_the_base_fixture_is_a_gem_with_every_criterion_passing() -> None:
    r = screen(GEM, SP)
    assert r.tier == "gem" and all(c.passed for c in r.criteria)
    assert [c.id for c in r.criteria] == list(CRITERIA_NAMES) == list(DEFAULT_CRITERIA)
    assert {c.id: c.mode for c in r.criteria if c.mode == "score"} == dict.fromkeys(
        ("C3b", "C6", "C7", "C9", "C13"), "score"
    )


# Each criterion: (field values that just pass, field values that just fail).
JUST: dict[str, list[tuple[dict[str, Any], dict[str, Any]]]] = {
    "C1": [({"drawdown": 0.40}, {"drawdown": 0.3999}), ({"drawdown": 0.80}, {"drawdown": 0.8001})],
    "C2": [
        ({"growth_3y": 0.03}, {"growth_3y": 0.0299}),
        ({"revenue_at_high": 3_999e6}, {"revenue_at_high": 4_000e6}),  # must be above
    ],
    "C3": [({"fcf": 1.0}, {"fcf": 0.0})],
    "C3b": [({"operating_cash_flow": 470e6}, {"operating_cash_flow": 469e6})],
    "C4": [({"fcf_positive_years": 4}, {"fcf_positive_years": 3})],
    "C5": [
        ({"net_debt": 2.5 * 760e6}, {"net_debt": 2.5001 * 760e6}),
        ({"net_debt": -1.0}, {"net_debt": -1.0, "ebitda": 0.0}),  # net cash passes, no EBITDA fails
    ],
    "C6": [({"cash_and_investments": 300e6}, {"cash_and_investments": 299e6})],
    "C7": [({"total_debt": 345e6}, {"total_debt": 345.1e6})],
    "C8": [({"price": 60 * 4.674}, {"price": 60.01 * 4.674})],
    "C9": [
        ({"revenue_multiple": 1.5}, {"revenue_multiple": 1.49}),
        ({"years_back": 3.0}, {"years_back": 2.99}),
    ],
    "C10": [({"cash_conversion": 0.5}, {"cash_conversion": 0.4999})],
    "C11": [({"valued": True}, {"valued": False})],
    "C12": [({"distress": ()}, {"distress": ("accounting",)})],
    "C13": [({"roic": 0.10}, {"roic": 0.0999})],
}


@pytest.mark.parametrize("cid", list(JUST))
def test_each_criterion_just_passes_and_just_fails(cid: str) -> None:
    for ok, bad in JUST[cid]:
        assert passed(cid, **ok), (cid, ok)
        assert not passed(cid, **bad), (cid, bad)


@pytest.mark.parametrize("cid", list(JUST))
def test_a_failing_hard_criterion_leaves_every_tier_and_a_score_one_never_changes_it(
    cid: str,
) -> None:
    for ok, bad in JUST[cid]:
        fine, failing = screen(but(**ok), SP), screen(but(**bad), SP)
        mode = DEFAULT_CRITERIA[cid].mode
        if mode == "score":
            assert failing.tier == fine.tier and failing.failed_hard == ()
        elif cid == "C1" and bad["drawdown"] == 0.3999:
            assert failing.tier == "approaching"  # the one hard miss that is still counted
        else:
            assert failing.tier is None and cid in failing.failed_hard  # C8 needs C11 too
        assert fine.tier in ("gem", "near", "on_sale")


def test_unknown_values_fail_except_where_failing_needs_evidence() -> None:
    unknown = ScreenInputs()
    r = screen(unknown, SP)
    assert {c.id for c in r.criteria if c.passed} == {"C3b", "C7", "C10", "C12"}
    assert r.tier is None and r.score == 0.0
    assert screen(but(cash_conversion=None), SP).passed("C10")  # the check does not apply
    assert screen(but(total_debt=0.0, cash_and_investments=0.0), SP).passed("C6")  # no debt
    assert not screen(but(total_debt=None, net_debt=None), SP).passed("C5")  # debt not reported
    rising = screen(but(total_debt_then=0.0), SP)
    assert not rising.passed("C7")  # debt appeared
    assert screen(but(total_debt_then=0.0, net_debt=-5.0), SP).passed("C7")  # or net cash


def test_modes_and_thresholds_are_settings() -> None:
    lax = replace(SP, criteria={**DEFAULT_CRITERIA, "C13": Criterion(0.10, "hard")})
    assert screen(but(roic=0.05), lax).tier is None
    soft = replace(SP, criteria={**DEFAULT_CRITERIA, "C5": Criterion(4.0, "score")})
    assert screen(but(net_debt=3.9 * 760e6), soft).passed("C5")
    assert screen(but(net_debt=9 * 760e6), soft).tier == "gem"  # shown as failed, tier kept
    with pytest.raises(ValueError, match="CRITERIA"):
        ScreenParams(criteria={"C1": Criterion(0.4, "hard")})
    with pytest.raises(ValueError, match="DRAWDOWN"):
        ScreenParams(drawdown_max=0.3)


def test_tiers_follow_the_price_against_the_buy_price_and_the_conservative_value() -> None:
    assert screen(but(price=32.26), SP).tier == "gem"  # at the buy price
    assert screen(but(price=32.27), SP).tier == "near"
    assert screen(but(price=37.95), SP).tier == "near"  # at the conservative value
    assert screen(but(price=37.96), SP).tier == "on_sale"
    assert screen(but(drawdown=0.35), SP).tier == "approaching"
    assert screen(but(drawdown=0.30), SP).tier == "approaching"
    assert screen(but(drawdown=0.29), SP).tier is None
    assert screen(but(drawdown=0.35, fcf=-1.0), SP).tier is None  # another hard check fails
    assert screen(but(drawdown=0.85), SP).tier is None  # distress, not "approaching"


def test_score_parts_are_linear_between_their_anchors_and_clamped() -> None:
    part = ScorePart(30.0, 1.20, 0.60)
    assert part.of(1.20) == 0.0 and part.of(0.60) == 30.0 and part.of(0.90) == pytest.approx(15.0)
    assert part.of(2.0) == 0.0 and part.of(0.1) == 30.0 and part.of(None) == 0.0

    def parts(**changes: object) -> dict[str, float]:
        return dict(screen(but(**changes), SP).parts)

    assert parts(price=0.60 * 37.95)["cheapness"] == pytest.approx(30.0)
    assert parts(price=1.20 * 37.95)["cheapness"] == pytest.approx(0.0)
    assert parts(revenue_multiple=1.0)["old_price"] == 0.0
    assert parts(revenue_multiple=3.0)["old_price"] == 20.0
    assert parts(revenue_multiple=2.0)["old_price"] == pytest.approx(10.0)
    assert parts(revenue_multiple=3.0, years_back=2.9)["old_price"] == 0.0  # needs 3 years back
    assert parts(fcf=0.02 * 3_010e6)["fcf_yield"] == pytest.approx(0.0)
    assert parts(fcf=0.10 * 3_010e6)["fcf_yield"] == pytest.approx(10.0)
    assert parts(net_debt=2.5 * 760e6)["balance"] == pytest.approx(0.0)
    assert parts(net_debt=0.0)["balance"] == 10.0 and parts(net_debt=-9e9)["balance"] == 10.0
    assert parts(net_debt=1.25 * 760e6)["balance"] == pytest.approx(5.0)
    assert parts(roic=0.05)["returns"] == 0.0 and parts(roic=0.25)["returns"] == 10.0
    assert parts(growth_3y=0.0)["growth"] == 0.0 and parts(growth_3y=0.12)["growth"] == 10.0
    assert parts(cash_conversion=0.5)["cash"] == 0.0 and parts(cash_conversion=1.0)["cash"] == 5.0
    assert parts(cash_conversion=None)["cash"] == 0.0
    assert parts(timing_ok=True)["timing"] == 5.0 and parts()["timing"] == 0.0
    best = but(
        price=20.0,
        revenue_multiple=3.5,
        fcf=400e6,
        market_value=2_000e6,
        net_debt=-1.0,
        roic=0.3,
        growth_3y=0.2,
        timing_ok=True,
    )
    assert screen(best, SP).score == 100.0


def test_penalties_cost_five_points_each_and_the_score_never_goes_below_zero() -> None:
    base = screen(GEM, SP).score
    for change, name in (
        ({"operating_cash_flow": 400e6}, "cash_flow_falling"),
        ({"total_debt": 400e6}, "debt_rising"),
        ({"peak_margins": True}, "peak_margins"),
        ({"dilution": True}, "dilution"),
        ({"caution": True}, "caution"),
    ):
        r = screen(but(**change), SP)
        assert r.penalties == (name,) and r.score == pytest.approx(base - 5.0), name
    worst = ScreenInputs(
        peak_margins=True, dilution=True, caution=True, total_debt=2.0, total_debt_then=1.0
    )
    assert screen(worst, SP).score == 0.0


def test_timing_never_changes_a_tier_and_moves_the_score_by_at_most_five() -> None:
    for inputs in (GEM, but(price=35.0), but(price=45.0), but(drawdown=0.35), but(fcf=-1.0)):
        off, on = screen(inputs, SP), screen(replace(inputs, timing_ok=True), SP)
        assert on.tier == off.tier and [c.passed for c in on.criteria] == [
            c.passed for c in off.criteria
        ]
        assert 0 <= on.score - off.score <= 5.0


def test_ties_break_by_market_value_then_ticker() -> None:
    rows = [
        ("a", "gem", 80.0, 5e9, "ZED"),
        ("b", "gem", 80.0, 9e9, "YAK"),
        ("c", "gem", 80.0, 9e9, "ABC"),
        ("d", "gem", 90.0, 1e9, "LOW"),
        ("e", "near", 99.0, 1e9, "NEAR"),
        ("f", None, 10.0, None, "NONE"),
    ]
    assert ranks(rows) == {"d": 1, "c": 2, "b": 3, "a": 4, "e": 1, "f": 1}
    assert rank_key(80.0, None, "X") > rank_key(80.0, 1.0, "X")


def test_a_score_is_the_same_alone_and_among_two_thousand_others() -> None:
    alone = screen(GEM, SP)
    others = [
        but(
            price=20 + (k % 37),
            roic=0.01 * (k % 30),
            growth_3y=0.005 * (k % 40),
            fcf=1e6 * (k % 900),
        )
        for k in range(2000)
    ]
    results = [screen(o, SP) for o in others]
    assert screen(GEM, SP) == alone
    table = [
        (k, r.tier, r.score, o.market_value, f"S{k:04d}")
        for k, (o, r) in enumerate(zip(others, results, strict=True))
    ]
    placed = ranks([*table, ("me", alone.tier, alone.score, GEM.market_value, "NWTL")])
    better = sum(1 for _, tier, score, _, _ in table if tier == alone.tier and score > alone.score)
    tied = sum(
        1
        for _, tier, score, _, sym in table
        if tier == alone.tier and score == alone.score and sym < "NWTL"
    )
    assert placed["me"] == better + tied + 1


def test_the_funnel_is_nested_and_ends_at_the_gems() -> None:
    cases = [
        GEM,
        but(price=35.0),  # near
        but(price=45.0),  # on sale
        but(drawdown=0.35),  # approaching: not crashed
        but(growth_3y=0.0),  # crashed, not growing
        but(fcf=-1.0),  # crashed and growing, no cash
        but(valued=False),  # sound, not valued
        but(roic=0.01),  # a score miss: still a gem
        ScreenInputs(),
    ]
    results = [screen(c, SP) for c in cases]
    counts = funnel((hard_passes(r), r.tier) for r in results)
    assert counts == {
        "universe": 9,
        "crashed": 7,
        "growing": 6,
        "cash_and_debt": 5,
        "below_conservative": 3,
        "buy_zone": 2,
    }
    steps = list(counts.values())
    assert steps == sorted(steps, reverse=True)
    assert counts["buy_zone"] == sum(1 for r in results if r.tier == "gem")
    # with C2 in score mode a gem that misses it still counts in every step
    soft = replace(SP, criteria={**DEFAULT_CRITERIA, "C2": Criterion(0.03, "score")})
    r = screen(but(growth_3y=0.0), soft)
    assert r.tier == "gem" and funnel([(hard_passes(r), r.tier)])["buy_zone"] == 1


# ----------------------------------------------------------------- floors and caution


def facts_for(co: Co | None = None) -> Facts:
    return appraise(build(co or Co()), [], [], D("2026-03-01"), PARAMS.valuation, PARAMS.band).facts


def test_universe_floors() -> None:
    up, facts = UniverseParams(), facts_for()
    assert floors(facts, 30.0, 3e9, 5e6, 3559, up) == FloorCheck(True)
    assert floors(facts, None, None, None, 3559, up).passed  # no price: judged on the filings
    small = facts_for(Co(revenue0=100e6))
    assert floors(small, 30.0, 3e9, 5e6, 3559, up).failed == ("revenue",)
    assert floors(facts, 2.99, 3e9, 5e6, 3559, up).failed == ("price",)
    assert floors(facts, 3.0, 500e6, 2e6, 3559, up).passed  # at each floor
    assert floors(facts, 30.0, 499e6, 1.9e6, 3559, up).failed == ("market value", "turnover")
    young = facts_for(Co(years=2, first_year=2024, revenue0=3e9))
    assert floors(young, 30.0, 3e9, 5e6, 3559, up).failed == ("fiscal years",)
    assert floors(None, 30.0, 3e9, 5e6, 3559, up).failed == ("revenue", "fiscal years")
    for sic in (6000, 6022, 6311, 6798, 6799):  # banks, insurers, REITs
        check = floors(facts, 30.0, 3e9, 5e6, sic, up)
        assert not check.passed and check.excluded
    assert (
        floors(facts, 30.0, 3e9, 5e6, 5999, up).passed
        and floors(facts, 30.0, 3e9, 5e6, 6800, up).passed
    )


def test_a_member_under_a_floor_stays_52_weeks_then_leaves() -> None:
    ok, under = FloorCheck(True), FloorCheck(False, ("market value",))
    day = D("2026-01-05")
    assert membership(ok, False, None, day, 364) == (True, None)
    assert membership(under, False, None, day, 364) == (False, None)  # never a member: left out
    assert membership(under, True, None, day, 364) == (True, day)  # the clock starts
    assert membership(under, True, day, D("2027-01-03"), 364) == (True, day)  # day 363
    assert membership(under, True, day, D("2027-01-04"), 364) == (False, day)  # 52 weeks: leaves
    assert membership(ok, True, day, D("2026-06-01"), 364) == (True, None)  # back above: reset
    bank = FloorCheck(False, ("industry",), excluded=True)
    assert membership(bank, True, None, day, 364) == (False, None)  # no grace for an industry


def test_caution_flag_from_industry_or_country() -> None:
    for sic in (2300, 2399, 3021, 3140, 3149, 5600, 5699):
        assert caution_flag(sic, "US", SP), sic
    for other in (2299, 2400, 3020, 3150, 5700, None):
        assert not caution_flag(other, "US", SP), other
    assert caution_flag(7372, "CN", SP) and caution_flag(7372, "hk", SP)
    assert not caution_flag(7372, "DE", SP) and not caution_flag(7372, "", SP)


# ---------------------------------------------------------------- one company, end to end


def crashed(growth: float = 0.07) -> tuple[Co, BarSeries]:
    """Ten years of filings and a price that fell 60 % from its high of a year ago."""
    closes = path((1500, 30.0), (750, 75.0), (250, 30.0))
    return Co(growth=growth, quarters=3), BarSeries("NWTL", bars(closes, end=D("2026-11-20")))


def test_evaluate_builds_the_screen_from_filings_bars_and_the_valuation() -> None:
    co, series = crashed()
    f, day = build(co), D("2026-11-20")
    a = appraise(f, series.bars(), [], day, PARAMS.valuation, PARAMS.band)
    e = evaluate(day, f, series, [], a.valuation, PARAMS)
    assert e.tech is not None and e.tech.drawdown == pytest.approx(0.60, abs=0.01)
    assert e.inputs.price == pytest.approx(30.0)
    assert e.market_value == pytest.approx(30.0 * 100e6)
    assert (
        e.inputs.revenue_at_high is not None and (e.inputs.revenue or 0) > e.inputs.revenue_at_high
    )
    assert e.result.failed_hard == () and e.result.tier in ("gem", "near", "on_sale")
    assert e.pe == pytest.approx(30.0 / (a.valuation.eps_base or 1))
    assert e.implied_growth is not None and e.forward_pe is not None
    assert not e.unusual_move


def test_negative_free_cash_flow_fails_c3_but_is_still_valued() -> None:
    co, series = crashed()
    f, day = build(replace(co, ocf_margin=0.03, capex_share=0.035)), D("2026-11-20")
    a = appraise(f, series.bars(), [], day, PARAMS.valuation, PARAMS.band)
    e = evaluate(day, f, series, [], a.valuation, PARAMS)
    assert a.valuation.fair_base is not None  # a valuation is still computed
    assert "C3" in e.result.failed_hard and e.result.tier is None


def test_without_prices_the_screen_ranks_on_fundamentals_only() -> None:
    f, day = build(Co()), D("2026-03-01")
    a = appraise(f, [], [], day, PARAMS.valuation, PARAMS.band)
    e = evaluate(day, f, None, [], a.valuation, PARAMS)
    assert e.tech is None and e.inputs.price is None and e.result.tier is None
    assert e.result.parts["returns"] > 0 and e.result.parts["growth"] > 0
    assert e.result.parts["cheapness"] == 0.0
    typed = evaluate(day, f, None, [], a.valuation, PARAMS, price=20.0)  # a typed price
    assert typed.inputs.price == 20.0 and typed.result.parts["cheapness"] > 0


def test_years_back_and_the_revenue_multiple() -> None:
    # Back to the level of exactly 2,000 sessions ago, with revenue 2.40 times as high.
    closes = [20.0] * 300 + path((1, 20.5), (1499, 80.0), (499, 20.4)) + [20.0]
    series = BarSeries("NWTL", bars(closes, end=D("2026-11-20")))
    f = build(Co(growth=2.4 ** (1 / 8) - 1))
    e = evaluate(D("2026-11-20"), f, series, [], None, PARAMS)
    assert e.tech is not None and e.tech.old_price_day == series.days[299]
    assert e.tech.years_back == pytest.approx(7.94, abs=0.05) and not e.tech.since_start
    assert e.inputs.revenue_multiple == pytest.approx(2.40, abs=0.005)
    assert e.result.passed("C9")
    assert old_price_text(e.tech, e.inputs.revenue_multiple) == (
        f"Back to its December 2018 price · revenue 2.4{chr(215)}"
    )


def test_years_back_without_such_a_day_says_since_start_of_data() -> None:
    closes = path((300, 50.0), (1200, 80.0), (300, 20.0))
    series = BarSeries("NWTL", bars(closes, end=D("2026-11-20")))
    e = evaluate(D("2026-11-20"), build(Co()), series, [], None, PARAMS)
    assert e.tech is not None and e.tech.since_start and e.tech.old_price_day == series.days[0]
    text = old_price_text(e.tech, e.inputs.revenue_multiple)
    assert (
        text.startswith("Under every price since ") and "(start of data) · revenue at least" in text
    )
    assert old_price_text(None, None) == ""
    assert old_price_text(Technicals(D("2026-01-02"), 1.0, 1), None) == ""


def test_params_default_to_the_spec() -> None:
    p = ContrarianParams()
    assert (p.screen.criteria["C1"].threshold, p.screen.drawdown_max) == (0.40, 0.80)
    assert p.screen.caution_countries == ("CN", "HK")
    assert p.universe.exclude_sic == ((6000, 6799),)
    assert (p.universe.revenue_floor, p.universe.market_value_floor) == (300e6, 500e6)
    assert (p.universe.turnover_floor, p.universe.price_floor) == (2e6, 3.0)
