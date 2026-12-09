"""Sleeve D: the valuation model, its edge cases, the P/E band and the explain table."""

from dataclasses import replace
from datetime import date

import pytest

from homehub_trading.contrarian.band import (
    BandResult,
    month_ends,
    own_band,
    pe_points,
    percentile,
    share_jump,
)
from homehub_trading.contrarian.params import BandParams, ValuationParams
from homehub_trading.contrarian.valuation import (
    Override,
    ValuationInputs,
    appraise,
    exit_multiples,
    explain,
    fair_value,
    forward_pe,
    growth_rates,
    implied_growth,
    implied_sentence,
    price_to_earnings,
    reason_for,
    trigger_for,
    value,
)
from homehub_trading.data.bars import DailyBar, Split
from tests.dcompany import Co, bars, build, cut_after, near, path

D = date.fromisoformat
VP, BP = ValuationParams(), BandParams()

# The worked example: Northwind Tools (made up).
NORTHWIND = ValuationInputs(
    revenue=4_000e6,
    net_income=420e6,
    gains=40e6,
    charges_rare=100e6,
    margin_median=0.11,
    cash_conversion=1.15,
    shares=100e6,
    dilution=-0.01,  # shares falling: buybacks get no credit
    growth_3y=0.09,
    growth_5y=0.07,
    band=(14.0, 18.0, 23.0),
    band_points=120,
    overrides=(Override("guidance", 0.10, 1),),
)


def with_(i: ValuationInputs = NORTHWIND, **changes: object) -> ValuationInputs:
    return replace(i, **changes)  # type: ignore[arg-type]


def test_the_worked_example_to_the_cent() -> None:
    v = value(NORTHWIND, VP)
    assert v.status == "valued" and v.flags == ()
    assert (v.e_cons_ttm, v.e_base_ttm, v.e_cycle) == near(388.4e6, 467.4e6, 440.0e6)
    assert (v.e_cons, v.e_base) == near(388.4e6, 467.4e6)
    assert (v.eps_cons, v.eps_base) == near(3.884, 4.674)
    assert (v.growth_base, v.growth_cons) == near(0.07, 0.035)
    assert (v.pe_base, v.pe_cons) == near(18.0, 13.25)
    assert round(v.fair_cons or 0, 2) == 37.95
    assert round(v.fair_base or 0, 2) == 73.27
    assert round(v.sell_point or 0, 2) == 73.27
    assert round(v.buy_price or 0, 2) == 32.26
    assert round(v.near_target or 0, 2) == 65.94
    assert round(price_to_earnings(v, 30.10) or 0, 1) == 6.4
    assert round(forward_pe(v, 30.10, VP) or 0, 1) == 4.6
    assert round((implied_growth(v, 30.10, VP) or 0) * 100, 1) == -10.4
    assert implied_sentence(implied_growth(v, 30.10, VP)) == (
        "The price assumes earnings fall 10.4 % a year for 5 years."
    )


def test_the_multiples_of_the_spec_table() -> None:
    def multiples(growth: float, median: float) -> tuple[float, float, float]:
        i = ValuationInputs(
            revenue=1000.0,
            net_income=100.0,
            margin_median=0.10,
            cash_conversion=1.0,
            shares=100.0,
            growth_3y=growth,
            growth_5y=growth,
            band=(median, median, median),
            band_points=120,
        )
        v = value(i, VP)
        return (round(v.fair_base or 0, 1), round(v.fair_cons or 0, 1), round(v.buy_price or 0, 1))

    assert multiples(0.07, 18) == (15.7, 9.8, 8.3)
    assert multiples(0.15, 25) == (24.1, 13.3, 11.3)
    assert multiples(0.02, 14) == (7.5, 6.1, 5.2)


def test_explain_prints_every_row_of_the_worked_example() -> None:
    rows = {r.label: r.result for r in explain(NORTHWIND, value(NORTHWIND, VP), VP, 30.10)}
    assert rows["Revenue (last 12 months)"] == "4,000.0M"
    assert rows["NI: net income"] == "420.0M"
    assert rows["G: one-off gains"] == "40.0M"
    assert rows["H_rare: rare one-off charges"] == "100.0M"
    assert rows["m5: median margin"] == "11.0 %"
    assert rows["CC3: cash conversion"] == "1.15"
    assert rows["S: shares"] == "100.0M"
    assert rows["Revenue growth, 3 years"] == "9.0 %" and rows["Revenue growth, 5 years"] == "7.0 %"
    assert rows["Guidance"] == "10.0 %"
    assert rows["Own P/E band (p25 / p50 / p75)"] == "14.0 / 18.0 / 23.0"
    assert rows["E_cons_ttm"] == "388.4M" and rows["E_base_ttm"] == "467.4M"
    assert rows["E_cycle"] == "440.0M"
    assert rows["E_c ; E_b"] == "388.4M ; 467.4M"
    assert rows["EPS_c ; EPS_b"] == "3.884 ; 4.674"
    assert rows["g_b ; g_c"] == "7.0 % ; 3.5 %"
    assert rows["PE_b"] == "18.00" and rows["PE_c"] == "13.25"
    assert rows["FV_c: conservative fair value"] == "37.95"
    assert rows["FV_b: base fair value"] == "73.27"
    assert rows["Buy price"] == "32.26" and rows["Sell point"] == "73.27"
    assert rows["Near target"] == "65.94"
    assert rows["At a price of 30.10: P/E"] == "6.44"
    assert rows["5-year forward P/E"] == "4.59"
    assert rows["Implied growth a year"] == "-10.4 %"
    assert rows["Flags"] == "none"
    flagged = with_(cash_conversion=0.7, dilution=0.05)
    assert explain(flagged, value(flagged, VP), VP)[-1].result == (
        "dilution, earnings_not_backed_by_cash"
    )


# ---------------------------------------------------------------- 2.2: one-offs, cash, cycle


def test_a_one_off_gain_changes_no_earnings_and_no_cash_check() -> None:
    day, x = D("2026-03-01"), 60e6
    plain = appraise(build(Co()), [], [], day, VP, BP)
    gain = appraise(
        build(
            Co(one_offs={2025: {"GainLossOnSaleOfBusiness": x}}, net_income_extra={2025: 0.79 * x})
        ),
        [],
        [],
        day,
        VP,
        BP,
    )
    assert gain.facts.gains == x and gain.facts.net_income == pytest.approx(
        (plain.facts.net_income or 0) + 0.79 * x
    )
    for name in (
        "e_cons_ttm",
        "e_cons",
        "e_base",
        "eps_cons",
        "eps_base",
        "fair_cons",
        "fair_base",
    ):
        assert getattr(gain.valuation, name) == pytest.approx(getattr(plain.valuation, name)), name
    assert gain.facts.cash_conversion == pytest.approx(plain.facts.cash_conversion)
    assert gain.facts.margin_median == pytest.approx(plain.facts.margin_median)


def test_a_rare_charge_is_added_back_in_the_base_case_only() -> None:
    day, x = D("2026-03-01"), 80e6
    plain = appraise(build(Co()), [], [], day, VP, BP).valuation
    hit = {2025: -0.79 * x}
    rare = appraise(
        build(Co(one_offs={2025: {"RestructuringCharges": x}}, net_income_extra=hit)),
        [],
        [],
        day,
        VP,
        BP,
    ).valuation
    assert rare.e_base_ttm == pytest.approx(plain.e_base_ttm)  # added back
    assert rare.e_cons_ttm == pytest.approx((plain.e_cons_ttm or 0) - 0.79 * x)  # stays in
    years = (2021, 2023, 2025)
    habit = appraise(
        build(
            Co(
                one_offs={y: {"RestructuringCharges": x} for y in years},
                net_income_extra={y: -0.79 * x for y in years},
            )
        ),
        [],
        [],
        day,
        VP,
        BP,
    ).valuation
    assert habit.e_base_ttm == pytest.approx(
        habit.e_cons_ttm
    )  # 3 of 5 years: a cost, not a one-off


def test_cash_conversion_scales_conservative_earnings_only() -> None:
    full = value(with_(cash_conversion=1.2), VP)
    assert (full.q, full.e_cons) == near(1.0, 388.4e6) and full.flags == ()
    assert value(with_(cash_conversion=0.8), VP).q == 1.0  # at the threshold
    weak = value(with_(cash_conversion=0.7), VP)
    assert weak.q == 0.7 and weak.e_cons == pytest.approx(0.7 * 388.4e6)
    assert weak.e_base == pytest.approx(467.4e6)  # the base case is not scaled
    assert weak.flags == ("earnings_not_backed_by_cash",)
    floor = value(with_(cash_conversion=0.45), VP)  # C10 fails on the screen; q stops at 0.5
    assert floor.q == 0.5 and floor.e_cons == pytest.approx(0.5 * 388.4e6)
    na = value(with_(cash_conversion=None), VP)
    assert na.q == 1.0 and na.flags == ("cash_check_na",)


def test_peak_margins_count_half_of_the_excess_and_never_lower_base_earnings() -> None:
    # E_cycle = 4,000 x 11 % = 440; the kink is at 1.5 x 440 = 660 base earnings.
    def base(net_income: float) -> tuple[float | None, tuple[str, ...]]:
        v = value(with_(net_income=net_income, gains=0.0, charges_rare=0.0), VP)
        return v.e_base, v.flags

    at, flags = base(660e6)
    assert at == pytest.approx(660e6) and flags == ()  # exactly at 1.5 x: no flag, no drop
    under, flags = base(659e6)
    assert under == pytest.approx(659e6) and flags == ()
    above, flags = base(760e6)
    assert above == pytest.approx(660e6 + 0.5 * 100e6) and flags == ("peak_margins",)
    just_above, _ = base(660e6 + 2)
    assert just_above == pytest.approx(660e6 + 1)  # continuous: better earnings never lower E_b
    # conservative earnings are capped by the cycle value
    assert value(with_(net_income=760e6, gains=0.0), VP).e_cons == pytest.approx(440e6)


def test_without_a_cycle_value_the_checks_are_skipped() -> None:
    for margin in (None, 0.0, -0.02):
        v = value(with_(margin_median=margin), VP)
        assert v.e_cycle is None and "no_cycle" in v.flags
        assert (v.e_cons, v.e_base) == near(388.4e6, 467.4e6)


def test_dilution_lowers_per_share_growth_and_is_flagged_above_three_percent() -> None:
    at = value(with_(dilution=0.03), VP)
    assert "dilution" not in at.flags and at.dilution == 0.03
    assert at.growth_base_ps == pytest.approx(1.07 / 1.03 - 1)
    over = value(with_(dilution=0.031), VP)
    assert "dilution" in over.flags
    assert (over.fair_base or 0) < (at.fair_base or 0) < (value(NORTHWIND, VP).fair_base or 0)
    assert value(with_(dilution=-0.05), VP).dilution == 0.0  # buybacks get no credit
    assert value(with_(dilution=None), VP).dilution == 0.0


def test_adr_ratio_scales_eps() -> None:
    v = value(with_(overrides=(*NORTHWIND.overrides, Override("adr_ratio", 2.0, 2))), VP)
    assert v.eps_base == pytest.approx(2 * 4.674)


# ------------------------------------------------------------------------- 2.3: growth


def test_growth_is_the_lower_of_history_and_three_quarters_of_guidance() -> None:
    assert growth_rates(0.07, 0.10, VP) == near(0.07, 0.035)
    assert growth_rates(0.09, 0.10, VP) == near(0.075, 0.0375)
    assert growth_rates(0.07, None, VP) == near(0.07, 0.035)
    assert growth_rates(None, 0.08, VP) == near(0.06, 0.03)
    assert growth_rates(None, None, VP) is None


def test_growth_clamps() -> None:
    assert growth_rates(0.30, None, VP) == (0.12, 0.06)  # base cap, conservative cap
    assert growth_rates(0.12, None, VP) == (0.12, 0.06)
    assert growth_rates(0.121, 0.50, VP) == (0.12, 0.06)
    assert growth_rates(-0.20, None, VP) == (-0.05, -0.05)  # floor; conservative = base
    assert growth_rates(-0.05, None, VP) == (-0.05, -0.05)
    assert growth_rates(-0.02, None, VP) == (-0.02, -0.02)  # not halved when shrinking
    assert growth_rates(0.0, None, VP) == (0.0, 0.0)
    assert growth_rates(0.07, None, VP, base=0.20) == (0.20, 0.06)  # the owner's own rate
    assert growth_rates(0.07, None, VP, cons=0.01) == near(0.07, 0.01)


def test_history_is_the_lower_of_three_and_five_years_else_two() -> None:
    assert value(with_(growth_3y=0.04, overrides=()), VP).growth_base == pytest.approx(0.04)
    assert value(with_(growth_3y=None, overrides=()), VP).growth_base == pytest.approx(0.07)
    short = value(with_(growth_3y=None, growth_5y=None, growth_2y=0.05, overrides=()), VP)
    assert short.growth_base == pytest.approx(0.05) and "short_history" in short.flags
    none = value(with_(growth_3y=None, growth_5y=None, overrides=()), VP)
    assert (none.status, none.reason, none.missing) == ("not_valued", "data", ("revenue growth",))


# ---------------------------------------------------------------------- 2.5: multiples


def test_exit_multiple_clamps_and_the_growth_cap() -> None:
    band = (14.0, 18.0, 23.0)
    assert exit_multiples(band, 0.07, 0.035, VP) == (18.0, 13.25)
    assert exit_multiples((5.0, 6.0, 7.0), 0.07, 0.035, VP) == (8.0, 6.0)  # floors 8 and 6
    assert exit_multiples((30.0, 40.0, 50.0), 0.12, 0.06, VP) == (22.0, 16.0)  # ceilings 22 and 16
    assert exit_multiples((20.0, 22.0, 30.0), 0.10, 0.05, VP) == (22.0, 15.5)  # 8 + 150 x 5 %
    assert exit_multiples((20.0, 21.0, 30.0), 0.0, 0.0, VP) == near(8.0, 6.8)  # no growth
    assert exit_multiples((20.0, 21.0, 30.0), -0.05, -0.05, VP)[0] == 8.0  # shrinking: as zero
    assert exit_multiples((10.0, 18.0, 23.0), 0.07, 0.035, VP) == (18.0, 10.0)  # p25 binds
    assert exit_multiples((19.0, 20.0, 23.0), 0.12, 0.06, VP)[1] == pytest.approx(16.0)
    assert exit_multiples(band, 0.07, 0.035, VP, base=30.0) == (30.0, 13.25)
    assert exit_multiples(band, 0.07, 0.035, VP, cons=9.0) == (18.0, 9.0)


def test_defaults_without_a_band_and_no_haircut() -> None:
    assert exit_multiples(None, 0.07, 0.035, VP) == (15.0, 12.0)
    assert exit_multiples(None, 0.02, 0.01, VP) == (11.0, 9.5)  # the growth cap still binds
    assert exit_multiples(None, 0.12, 0.06, VP) == (15.0, 12.0)
    v = value(with_(band=None, band_points=20), VP)
    assert (v.pe_base, v.pe_cons) == (15.0, 12.0) and "no_own_history" in v.flags


def test_fair_value_formula_and_the_cap_at_base() -> None:
    assert fair_value(4.674, 0.07, 18.0, 0.10, 5) == pytest.approx(73.2684, abs=1e-4)
    # a huge conservative EPS (an override) cannot lift the conservative value over the base one
    v = value(with_(overrides=(Override("eps_cons", 50.0, 3),)), VP)
    assert v.fair_cons == v.fair_base == v.model_fair_cons


def test_margin_of_safety_caution_and_risk_discount() -> None:
    caution = value(with_(caution=True), VP)
    assert caution.mos == 0.25 and "caution" in caution.flags
    assert caution.buy_price == pytest.approx((caution.fair_cons or 0) * 0.75)
    off = value(with_(caution=True, overrides=(Override("caution", False, 2),)), VP)
    assert off.mos == 0.15 and "caution" not in off.flags
    on = value(with_(overrides=(Override("caution", True, 2),)), VP)
    assert on.mos == 0.25
    own = value(with_(overrides=(Override("margin_of_safety", 0.30, 2),)), VP)
    assert own.buy_price == pytest.approx((own.fair_cons or 0) * 0.70)
    cut = value(with_(overrides=(Override("risk_discount", 0.10, 2),)), VP)
    assert cut.sell_point == pytest.approx((cut.fair_base or 0) * 0.90)
    assert cut.near_target == pytest.approx((cut.sell_point or 0) * 0.90)
    assert cut.fair_base == pytest.approx(value(NORTHWIND, VP).fair_base)  # the value stays


def test_typed_fair_values_replace_the_formula_and_the_model_still_runs() -> None:
    v = value(with_(overrides=(Override("fair_value_base", 90.0, 2),)), VP)
    assert v.status == "valued" and "manual_fair_value" in v.flags
    assert (v.fair_base, v.sell_point) == (90.0, 90.0)
    assert round(v.model_fair_base or 0, 2) == 73.27 and round(v.fair_cons or 0, 2) == 37.95
    both = value(
        with_(
            overrides=(Override("fair_value_base", 50.0, 2), Override("fair_value_cons", 60.0, 3))
        ),
        VP,
    )
    assert (both.fair_base, both.fair_cons) == (50.0, 50.0)  # never above the base value


def test_one_off_and_eps_overrides() -> None:
    more = value(
        with_(
            overrides=(Override("one_off", {"label": "sale", "kind": "gain", "amount": 60e6}, 2),)
        ),
        VP,
    )
    assert more.e_cons_ttm == pytest.approx(420e6 - 0.79 * 100e6)
    less = value(
        with_(
            overrides=(Override("one_off", {"label": "x", "kind": "charge", "amount": -100e6}, 2),)
        ),
        VP,
    )
    assert less.e_base_ttm == pytest.approx(less.e_cons_ttm)
    eps = value(with_(overrides=(Override("eps_base", 5.0, 2),)), VP)
    assert eps.eps_base == 5.0 and eps.eps_cons == pytest.approx(3.884)
    with pytest.raises(ValueError, match="unknown override"):
        Override("price", 1.0)


# --------------------------------------------------------------------- 2.8: edge cases


def test_losses_are_not_valued() -> None:
    v = value(with_(net_income=-50e6, gains=0.0, charges_rare=0.0), VP)
    assert (v.status, v.reason) == ("not_valued", "losses")
    assert v.fair_base is None and v.buy_price is None and v.sell_point is None
    assert not v.valued


def test_conservative_earnings_fall_back_to_the_cycle_value() -> None:
    # Net income 10 with a gain of 40: conservative earnings are negative, base ones are not.
    i = with_(net_income=10e6, gains=40e6, charges_rare=300e6)
    v = value(i, VP)
    assert v.e_cons_ttm == pytest.approx(10e6 - 0.79 * 40e6) and (v.e_cons_ttm or 0) < 0
    assert v.e_base == pytest.approx(215.4e6)
    assert v.e_cons == pytest.approx(min(215.4e6, 440e6)) and "conservative_from_cycle" in v.flags
    assert v.status == "valued"
    no_cycle = value(with_(i, margin_median=None), VP)
    assert (no_cycle.status, no_cycle.reason) == ("not_valued", "losses")


def test_missing_data_is_not_valued_and_says_what_is_missing() -> None:
    f = build(Co(years=2, first_year=2024))
    a = appraise(f, [], [], D("2026-03-01"), VP, BP)
    assert (a.valuation.status, a.valuation.reason) == ("not_valued", "data")
    assert a.valuation.missing == ("fiscal years: 2 of 3",)
    stale = appraise(build(Co()), [], [], D("2027-08-01"), VP, BP).valuation
    assert stale.missing == ("annual report to 2025-12-31 is older than 550 days",)
    assert value(ValuationInputs(), VP).status == "not_valued"


def test_typed_fair_values_work_for_a_company_the_model_cannot_value() -> None:
    i = ValuationInputs(
        missing=("no annual report",),
        overrides=(Override("fair_value_base", 80.0, 1), Override("fair_value_cons", 50.0, 2)),
    )
    v = value(i, VP)
    assert v.status == "manual" and not v.valued  # never a candidate: C11 asks the model
    assert (v.fair_cons, v.fair_base, v.buy_price, v.sell_point) == (50.0, 80.0, 42.5, 80.0)


def test_reporting_currency_is_converted_in_the_last_step() -> None:
    usd = value(NORTHWIND, VP)
    eur = value(NORTHWIND, VP, fx=0.9)
    for name in ("eps_cons", "eps_base", "fair_cons", "fair_base", "buy_price", "sell_point"):
        assert getattr(eur, name) == pytest.approx(getattr(usd, name) * 0.9), name
    assert eur.fx == 0.9 and (eur.e_base, eur.pe_base) == (usd.e_base, usd.pe_base)
    # typed fair values are already in the trading currency
    typed = value(with_(overrides=(Override("fair_value_base", 70.0, 2),)), VP, fx=0.9)
    assert typed.fair_base == 70.0
    assert NORTHWIND.hash() == with_().hash()  # the rate is not an input: no new version


def test_a_split_halves_per_share_values_through_the_share_count() -> None:
    f = build(Co())
    day, split = D("2026-03-12"), [Split("NWTL", D("2026-03-10"), 2.0)]
    before = appraise(f, [], [], day, VP, BP)
    after = appraise(f, [], split, day, VP, BP)
    assert after.inputs.shares == 2 * (before.inputs.shares or 0)
    assert after.inputs.shares_split_factor == 2.0 and after.inputs.hash() != before.inputs.hash()
    for name in ("eps_cons", "eps_base", "fair_cons", "fair_base", "buy_price", "sell_point"):
        assert getattr(after.valuation, name) == pytest.approx(getattr(before.valuation, name) / 2)


def test_a_restatement_changes_the_valuation_from_its_filing_date_only() -> None:
    f = build(Co())
    fy = f.year_versions[-1]
    f.year_versions.append(
        replace(fy, filed=D("2026-06-01"), net_income=(fy.net_income or 0) * 0.5)
    )
    early = appraise(f, [], [], D("2026-05-31"), VP, BP).valuation
    late = appraise(f, [], [], D("2026-06-01"), VP, BP).valuation
    assert early.eps_base == pytest.approx(
        appraise(build(Co()), [], [], D("2026-05-31"), VP, BP).valuation.eps_base
    )
    assert (late.eps_base or 0) < (early.eps_base or 0)


# -------------------------------------------------------------------------- 2.4: band


def flat_bars(price: float, start: date, end: date) -> list[DailyBar]:
    from homehub_trading.data.calendar import trading_days

    return [DailyBar(d, price, price, price, price, 1e6) for d in trading_days(start, end)]


def test_percentile_is_linear_between_neighbours() -> None:
    assert percentile([1.0, 2.0, 3.0, 4.0, 5.0], 0.5) == 3.0
    assert percentile([1.0, 2.0, 3.0, 4.0], 0.25) == 1.75
    assert percentile([7.0], 0.75) == 7.0


def test_month_ends_are_the_last_bar_of_each_finished_month() -> None:
    month = flat_bars(10.0, D("2026-01-02"), D("2026-03-13"))
    ends = month_ends(month, D("2026-01-01"), D("2026-03-13"))
    assert [b.day for b in ends] == [D("2026-01-30"), D("2026-02-27")]  # March has not ended
    assert [b.day for b in month_ends(month, D("2026-01-30"), D("2026-02-28"))] == [D("2026-02-27")]


def test_the_band_needs_36_points_and_uses_point_in_time_shares_and_earnings() -> None:
    f = build(Co())  # newest filing 20 Feb 2026
    co = Co()

    # A price that keeps the P/E at 18: 18 x EPS as known on each day.
    def priced(start: date) -> list[DailyBar]:
        out: list[DailyBar] = []
        for year in range(start.year, 2027):
            eps = co.revenue(year - 2) * co.margin / co.shares  # known until 20 Feb
            out += flat_bars(18 * eps, date(year, 1, 1), date(year, 2, 19))
            eps = co.revenue(year - 1) * co.margin / co.shares
            out += flat_bars(18 * eps, date(year, 2, 20), date(year, 12, 31))
        return [b for b in out if b.day >= start]

    full = own_band(f, priced(D("2018-01-01")), [], VP, BP, asof=D("2026-03-01"))
    assert full.known and (full.p25, full.p50, full.p75) == (18.0, 18.0, 18.0)
    assert full.end == D("2026-02-20") and full.points == 97  # Feb 2018 .. Jan 2026, + Jan 2018
    months36 = own_band(f, priced(D("2023-02-01")), [], VP, BP, asof=D("2026-03-01"))
    assert months36.points == 36 and months36.known
    months35 = own_band(f, priced(D("2023-03-01")), [], VP, BP, asof=D("2026-03-01"))
    assert months35.points == 35 and not months35.known and months35.p50 is None


def test_band_points_outside_3_to_60_are_dropped() -> None:
    f = build(Co())
    eps = Co().revenue(2024) * Co().margin / Co().shares
    cheap = flat_bars(2.9 * eps, D("2025-03-01"), D("2025-06-30"))
    dear = flat_bars(60.5 * eps, D("2025-07-01"), D("2025-09-30"))
    fine = flat_bars(20 * eps, D("2025-10-01"), D("2026-02-20"))
    points = pe_points(f, cheap + dear + fine, [], D("2026-02-20"), VP, BP)
    assert [d.month for d, _ in points] == [10, 11, 12, 1] and {round(pe) for _, pe in points} == {
        20
    }


def test_the_band_window_ends_at_the_newest_filing_so_later_prices_change_nothing() -> None:
    f = build(Co(quarters=1))
    eps = Co().revenue(2024) * Co().margin / Co().shares
    history = flat_bars(15 * eps, D("2016-01-04"), D("2026-05-05"))
    later = flat_bars(99 * eps, D("2026-05-06"), D("2026-07-31"))
    a = own_band(f, history, [], VP, BP, asof=D("2026-07-31"))
    b = own_band(f, history + later, [], VP, BP, asof=D("2026-07-31"))
    assert a == b and a.end == D("2026-05-05") and a.known
    # a filing made later moves the window; as of an earlier day it is not seen
    assert own_band(f, history + later, [], VP, BP, asof=D("2026-04-30")).end == D("2026-02-20")


def test_as_traded_prices_and_split_scaled_shares_keep_the_band_across_a_split() -> None:
    f = build(Co())
    eps = Co().revenue(2024) * Co().margin / Co().shares
    no_split = flat_bars(16 * eps, D("2021-01-04"), D("2026-02-20"))
    ex = D("2025-06-16")
    split = [Split("NWTL", ex, 2.0)]
    traded = [
        b if b.day < ex else DailyBar(b.day, *(4 * (b.close / 2,)), b.volume * 2) for b in no_split
    ]
    a = pe_points(f, no_split, [], D("2026-02-20"), VP, BP)
    b = pe_points(f, traded, split, D("2026-02-20"), VP, BP)
    assert [d for d, _ in a] == [d for d, _ in b]
    assert [pe for _, pe in a] == pytest.approx([pe for _, pe in b])


def test_adjusted_prices_use_only_the_months_after_a_share_count_jump() -> None:
    f = build(Co())
    # the share count doubles in the 2022 annual report (a split the provider adjusted for)
    f.balance_versions = [
        replace(b, shares=(b.shares or 0) * (2 if b.end >= D("2022-12-31") else 1))
        for b in f.balance_versions
    ]
    f.year_versions = [
        replace(y, diluted_shares=(y.diluted_shares or 0) * (2 if y.end >= D("2022-12-31") else 1))
        for y in f.year_versions
    ]
    assert share_jump(f.asof(D("2026-03-01")).balances, 1.4) == D("2022-12-31")
    eps = Co().revenue(2024) * Co().margin / (2 * Co().shares)
    history = flat_bars(15 * eps, D("2016-01-04"), D("2026-02-20"))
    cut = own_band(f, history, [], VP, BP, asof=D("2026-03-01"), as_traded=False)
    assert cut.cut_after == D("2022-12-31") and cut.start == D("2023-01-31")
    assert cut.points == 37 and cut.known
    whole = own_band(f, history, [], VP, BP, asof=D("2026-03-01"), as_traded=True)
    assert whole.cut_after is None and whole.points > 100
    # fewer than 36 months after the jump: no band
    short = replace(BandParams(), min_points=38)
    assert not own_band(f, history, [], VP, short, asof=D("2026-03-01"), as_traded=False).known
    reverse = [
        replace(b, shares=(b.shares or 0) / (3 if b.end >= D("2024-12-31") else 1))
        for b in f.balance_versions
    ]
    assert share_jump(reverse, 1.4) == D("2024-12-31")
    assert share_jump(build(Co(share_growth=0.05)).balance_versions, 1.4) is None


def test_no_filings_no_band() -> None:
    assert own_band(build(Co()), [], [], VP, BP, asof=D("2016-06-01")) == BandResult()


# ----------------------------------------------------------------------- point in time


def test_a_valuation_is_the_same_with_and_without_later_filings() -> None:
    f = build(Co(quarters=3))
    prices = bars(path((2600, 40.0), (150, 60.0), (120, 30.0)), end=D("2026-11-20"))
    for day in (D("2025-06-30"), D("2026-03-02"), D("2026-08-10")):
        whole = appraise(f, prices, [], day, VP, BP)
        cut = appraise(cut_after(f, day), [b for b in prices if b.day <= day], [], day, VP, BP)
        assert whole.inputs == cut.inputs and whole.valuation == cut.valuation
        assert whole.inputs.hash() == cut.inputs.hash()


# --------------------------------------------------------------------------- versions


def test_inputs_round_trip_and_hash() -> None:
    again = ValuationInputs.from_json(NORTHWIND.to_json())
    assert again == NORTHWIND and again.hash() == NORTHWIND.hash()
    assert value(again, VP) == value(NORTHWIND, VP)
    assert with_(net_income=421e6).hash() != NORTHWIND.hash()


def test_triggers() -> None:
    prev = {"params_version": "p1", "accession": "a1"}
    assert trigger_for(None, "p1", "a1") == "initial"
    assert trigger_for(prev, "p1", "a2") == "filing"
    assert trigger_for(prev, "p2", "a1") == "params"
    assert trigger_for(prev, "p1", "a1") == "data"
    assert trigger_for(prev, "p1", "a2", "split") == "split"


def test_reason_sentences() -> None:
    new = value(NORTHWIND, VP)
    old = {"eps_base": 4.5, "sell_point": 70.0}
    assert (
        reason_for(
            "filing",
            new,
            old,
            form="10-Q",
            period_end=D("2026-09-30"),
            source="0000004242-26-000004",
        )
        == "10-Q to 30 Sep 2026 (0000004242-26-000004): EPS base 4.50 → 4.67"
    )
    assert reason_for(
        "initial", new, None, form="10-K", period_end=D("2025-12-31"), source="A"
    ).startswith("First valuation, from the 10-K to 31 Dec 2025 (A): EPS base 4.67")
    same_eps = {"eps_base": 4.674, "sell_point": 70.0}
    assert reason_for("params", new, same_eps, source="abc") == (
        "Settings changed (abc): sell point 70.00 → 73.27"
    )
    assert reason_for("split", new, old, source="2 for 1 on 10 Mar 2026").startswith(
        "Split 2 for 1"
    )
    assert reason_for("data", new, old).startswith("Data updated (no new filing): EPS base")
