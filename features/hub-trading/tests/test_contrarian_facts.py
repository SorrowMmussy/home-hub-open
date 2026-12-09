"""Sleeve D: the EDGAR parser's new fields and the facts built from them. Synthetic data."""

import json
from dataclasses import replace
from datetime import date
from typing import Any

import pytest

from homehub_trading.contrarian.facts import company_facts, ttm_earnings, year_back, ytd_pair
from homehub_trading.contrarian.params import ValuationParams
from homehub_trading.data.bars import Split
from homehub_trading.data.edgar import PRETAX, parse_companyfacts
from homehub_trading.data.fundamentals import (
    ONE_OFF_CHARGES,
    ONE_OFF_GAINS,
    ONE_OFF_TAGS,
    Fundamentals,
    Interim,
    family_values,
)
from tests.dcompany import Co, build, cut_after, near
from tests.test_edgar import companyfacts, row, year

D = date.fromisoformat
VP = ValuationParams()
K25, Q1, Q2 = "0000004242-26-000001", "0000004242-26-000002", "0000004242-26-000003"


def span(start: str, end: str, val: float, filed: str, accn: str, form: str = "10-Q") -> dict:  # type: ignore[type-arg]
    return row(end, val, filed, start=start, form=form, accn=accn)


# One company, FY2024 and FY2025 (10-K), then a first-half 10-Q for 2026 that also carries the
# first half of 2025. Revenue: FY2025 1,000; H1 2026 560; H1 2025 480.
QUARTERLY = companyfacts(
    {
        "Revenues": [
            year(2024, 900, "2025-02-20"),
            year(2025, 1000, "2026-02-20", K25),
            span("2026-01-01", "2026-03-31", 270, "2026-05-05", Q1),
            span("2025-01-01", "2025-03-31", 230, "2026-05-05", Q1),
            span("2026-01-01", "2026-06-30", 560, "2026-08-05", Q2),
            span("2026-04-01", "2026-06-30", 290, "2026-08-05", Q2),
            span("2025-01-01", "2025-06-30", 480, "2026-08-05", Q2),
            span("2025-10-01", "2025-12-31", 260, "2026-02-20", K25, form="10-K"),  # ignored
        ],
        "NetIncomeLoss": [
            year(2025, 100, "2026-02-20", K25),
            span("2026-01-01", "2026-06-30", 60, "2026-08-05", Q2),
            span("2025-01-01", "2025-06-30", 45, "2026-08-05", Q2),
        ],
        "NetCashProvidedByUsedInOperatingActivities": [
            year(2025, 150, "2026-02-20", K25),
            span("2026-01-01", "2026-06-30", 70, "2026-08-05", Q2),
            span("2025-01-01", "2025-06-30", 50, "2026-08-05", Q2),
        ],
        "PaymentsToAcquirePropertyPlantAndEquipment": [year(2025, 40, "2026-02-20", K25)],
        "IncomeTaxExpenseBenefit": [year(2025, 25, "2026-02-20", K25)],
        PRETAX[0]: [year(2025, 125, "2026-02-20", K25)],
        "IncomeLossFromDiscontinuedOperationsNetOfTax": [year(2025, 7, "2026-02-20", K25)],
        "GainLossOnSaleOfBusiness": [year(2025, 12, "2026-02-20", K25)],
        "GoodwillImpairmentLoss": [
            year(2025, 30, "2026-02-20", K25),
            span("2026-01-01", "2026-06-30", 9, "2026-08-05", Q2),
        ],
        "WeightedAverageNumberOfDilutedSharesOutstanding": [
            year(2025, 50.0, "2026-02-20", K25),
            span("2026-04-01", "2026-06-30", 52.0, "2026-08-05", Q2),
            span("2026-01-01", "2026-06-30", 51.0, "2026-08-05", Q2),
        ],
        "StockholdersEquity": [
            row("2025-12-31", 400, "2026-02-20", accn=K25),
            row("2026-06-30", 430, "2026-08-05", form="10-Q", accn=Q2),
        ],
        "CashAndCashEquivalentsAtCarryingValue": [row("2025-12-31", 80, "2026-02-20", accn=K25)],
        "ShortTermInvestments": [row("2025-12-31", 20, "2026-02-20", accn=K25)],
        "CashCashEquivalentsAndShortTermInvestments": [
            row("2026-06-30", 130, "2026-08-05", form="10-Q", accn=Q2)
        ],
        "LongTermDebt": [row("2025-12-31", 90, "2026-02-20", accn=K25)],
        "CommonStockSharesOutstanding": [row("2025-12-31", 49.0, "2026-02-20", accn=K25)],
    }
)


def test_the_parser_reads_interims_with_both_spans_and_the_new_concepts() -> None:
    f = parse_companyfacts(QUARTERLY, "QTRL")
    view = f.asof(D("2026-09-01"))
    spans = {(q.start.isoformat(), q.end.isoformat()): q for q in view.interims}
    assert set(spans) == {
        ("2026-01-01", "2026-03-31"),
        ("2025-01-01", "2025-03-31"),
        ("2026-01-01", "2026-06-30"),
        ("2026-04-01", "2026-06-30"),
        ("2025-01-01", "2025-06-30"),
    }  # the 10-K's fourth quarter is not an interim
    half = spans[("2026-01-01", "2026-06-30")]
    assert (half.revenue, half.net_income, half.operating_cash_flow) == (560, 60, 70)
    assert half.diluted_shares == 51.0 and dict(half.one_offs) == {"GoodwillImpairmentLoss": 9}
    fy = view.latest
    assert fy is not None
    assert (fy.pretax_income, fy.tax_expense, fy.discontinued, fy.diluted_shares) == (
        125,
        25,
        7,
        50,
    )
    assert dict(fy.one_offs) == {"GainLossOnSaleOfBusiness": 12, "GoodwillImpairmentLoss": 30}
    assert [(x.form, x.accession, x.period_end) for x in view.filings] == [
        ("10-K", K25, D("2025-12-31")),
        ("10-Q", Q1, D("2026-03-31")),
        ("10-Q", Q2, D("2026-06-30")),
    ]
    year_end = next(b for b in view.balances if b.end == D("2025-12-31"))
    assert (year_end.cash, year_end.short_term_investments) == (80, 20)
    assert view.balances[-1].cash_and_short_term == 130


def test_interims_are_point_in_time() -> None:
    f = parse_companyfacts(QUARTERLY, "QTRL")
    assert f.asof(D("2026-03-01")).interims == ()
    assert len(f.asof(D("2026-05-05")).interims) == 2
    assert ytd_pair(f.asof(D("2026-03-01"))) is None


def test_last_twelve_months_is_year_plus_this_span_minus_last_years_span() -> None:
    f = parse_companyfacts(QUARTERLY, "QTRL")
    after_10k = company_facts(f.asof(D("2026-03-01")), (), VP)
    assert (after_10k.revenue, after_10k.net_income) == (1000, 100)  # right after the 10-K
    assert not after_10k.annual_only and after_10k.period_end == D("2025-12-31")
    q1 = company_facts(f.asof(D("2026-06-01")), (), VP)
    assert q1.revenue == 1000 + 270 - 230 and "net_income" in q1.annual_fields
    q2 = company_facts(f.asof(D("2026-09-01")), (), VP)
    assert q2.revenue == 1000 + 560 - 480
    assert q2.net_income == 100 + 60 - 45
    assert q2.operating_cash_flow == 150 + 70 - 50
    assert q2.capex == 40 and "capex" in q2.annual_fields  # no pair: the fiscal year's value
    assert q2.period_end == D("2026-06-30") and not q2.annual_only
    assert q2.filing is not None and (q2.filing.form, q2.filing.accession) == ("10-Q", Q2)


def test_without_a_pair_the_year_stands_and_annual_only_is_flagged_once_a_10q_is_due() -> None:
    f = build(Co())
    assert not company_facts(f.asof(D("2026-04-30")), (), VP).annual_only
    late = company_facts(f.asof(D("2026-09-01")), (), VP)
    assert late.annual_only and late.revenue == pytest.approx(Co().revenue(2025))


def test_ytd_pair_matches_52_53_week_years_by_end_and_length() -> None:
    f = build(Co(years=3, first_year=2023))
    fy = f.year_versions[-1]
    f.year_versions[-1] = replace(fy, end=D("2025-12-27"), filed=D("2026-02-20"))  # 52 weeks
    now = Interim(D("2026-06-27"), D("2026-08-05"), revenue=600.0, start=D("2025-12-28"))
    before = Interim(D("2025-06-28"), D("2026-08-05"), revenue=500.0, start=D("2024-12-29"))
    quarter = Interim(D("2026-06-27"), D("2026-08-05"), revenue=310.0, start=D("2026-03-29"))
    f.interim_versions += [now, before, quarter]
    pair = ytd_pair(f.asof(D("2026-09-01")))
    assert pair == (now, before)


def test_one_off_families_never_count_twice() -> None:
    both = {"AssetImpairmentCharges": 100.0, "GoodwillImpairmentLoss": 60.0}
    assert family_values(both, ONE_OFF_CHARGES) == {"impairment": 100.0}  # the total wins
    parts = {"GoodwillImpairmentLoss": 60.0, "ImpairmentOfLongLivedAssetsHeldForUse": 15.0}
    assert family_values(parts, ONE_OFF_CHARGES) == {"impairment": 75.0}
    combined = {
        "RestructuringCostsAndAssetImpairmentCharges": 150.0,
        "RestructuringCharges": 50.0,
        "AssetImpairmentCharges": 100.0,
        "LitigationSettlementExpense": 5.0,
    }
    assert family_values(combined, ONE_OFF_CHARGES) == {
        "restructuring_and_impairment": 150.0,
        "litigation": 5.0,
    }
    first = {"GainLossOnDispositionOfAssets1": 8.0, "GainLossOnSaleOfPropertyPlantEquipment": 3.0}
    assert family_values(first, ONE_OFF_GAINS) == {"disposals": 8.0}  # first tag with a value
    zero_first = {"GainLossOnSaleOfBusiness": 0.0, "GainLossOnDispositionOfAssets1": 8.0}
    assert family_values(zero_first, ONE_OFF_GAINS) == {"disposals": 8.0}


def test_every_one_off_tag_of_the_spec_is_read() -> None:
    gains = {
        "GainLossOnSaleOfBusiness",
        "GainLossOnDispositionOfAssets1",
        "GainLossOnSaleOfPropertyPlantEquipment",
        "DeconsolidationGainOrLossAmount",
        "GainLossOnInvestments",
        "EquitySecuritiesFvNiGainLoss",
        "GainsLossesOnExtinguishmentOfDebt",
        "GainLossRelatedToLitigationSettlement",
        "BusinessCombinationBargainPurchaseGainRecognizedAmount",
    }
    charges = {
        "GoodwillImpairmentLoss",
        "ImpairmentOfIntangibleAssetsExcludingGoodwill",
        "AssetImpairmentCharges",
        "ImpairmentOfLongLivedAssetsHeldForUse",
        "RestructuringCharges",
        "RestructuringCostsAndAssetImpairmentCharges",
        "BusinessCombinationAcquisitionRelatedCosts",
        "LitigationSettlementExpense",
    }
    assert {t for f in ONE_OFF_GAINS for t in (*f.tags, *f.parts)} == gains
    assert {t for f in ONE_OFF_CHARGES for t in (*f.tags, *f.parts)} == charges
    assert len(ONE_OFF_TAGS) == len(set(ONE_OFF_TAGS)) == 17
    for tag in sorted(gains | charges):  # each one alone reaches the facts
        f = build(Co(one_offs={2025: {tag: 10e6}}))
        facts = company_facts(f.asof(D("2026-03-01")), (), VP)
        assert facts.gains + facts.charges_rare == pytest.approx(10e6), tag


def test_a_negative_gain_tag_is_a_charge_and_a_negative_charge_tag_is_a_gain() -> None:
    f = build(Co(one_offs={2025: {"GainLossOnInvestments": -20e6, "RestructuringCharges": -5e6}}))
    facts = company_facts(f.asof(D("2026-03-01")), (), VP)
    assert (facts.gains, facts.charges_rare) == (5e6, 20e6)
    assert {(o.family, o.kind) for o in facts.one_offs} == {
        ("investments", "charge"),
        ("restructuring", "gain"),
    }


def test_a_charge_is_rare_in_one_of_five_years_and_recurring_in_three() -> None:
    once = build(Co(one_offs={2025: {"RestructuringCharges": 50e6}}))
    facts = company_facts(once.asof(D("2026-03-01")), (), VP)
    assert (facts.charges_rare, facts.charges_recurring) == (50e6, 0.0)
    twice = build(Co(one_offs={y: {"RestructuringCharges": 50e6} for y in (2022, 2025)}))
    assert company_facts(twice.asof(D("2026-03-01")), (), VP).charges_rare == 50e6  # 2 of 5
    often = build(Co(one_offs={y: {"RestructuringCharges": 50e6} for y in (2021, 2023, 2025)}))
    facts = company_facts(often.asof(D("2026-03-01")), (), VP)
    assert (facts.charges_rare, facts.charges_recurring) == (0.0, 50e6)
    # a combined tag one year and its parts in others are the same habit
    mixed = build(
        Co(
            one_offs={
                2021: {"RestructuringCostsAndAssetImpairmentCharges": 9e6},
                2023: {"RestructuringCharges": 9e6},
                2025: {"RestructuringCharges": 50e6},
            }
        )
    )
    assert company_facts(mixed.asof(D("2026-03-01")), (), VP).charges_rare == 0.0


def test_one_offs_over_the_last_twelve_months_use_the_ytd_pair() -> None:
    f = build(Co(one_offs={2025: {"GoodwillImpairmentLoss": 40e6}}, quarters=2))
    half = next(q for q in f.interim_versions if q.end == D("2026-06-30"))
    prior = next(q for q in f.interim_versions if q.end == D("2025-06-30"))
    f.interim_versions[f.interim_versions.index(half)] = replace(
        half, one_offs=(("GoodwillImpairmentLoss", 10e6),)
    )
    f.interim_versions[f.interim_versions.index(prior)] = replace(
        prior, one_offs=(("GoodwillImpairmentLoss", 40e6),)
    )
    facts = company_facts(f.asof(D("2026-09-01")), (), VP)
    assert facts.charges_rare == pytest.approx(40e6 + 10e6 - 40e6)


def test_margin_median_cash_conversion_growth_and_balance() -> None:
    co = Co(debt=300e6, debt_growth=0.10)
    facts = company_facts(build(co).asof(D("2026-03-01"), max_years=12), (), VP)
    assert facts.margin_median == pytest.approx(0.11)
    assert facts.margin_years == 5 and facts.fiscal_years == 10
    assert facts.cash_conversion == pytest.approx(0.145 / 0.11)
    assert facts.growth_3y == pytest.approx(0.07, abs=1e-4)
    assert facts.growth_5y == pytest.approx(0.07, abs=1e-4)
    assert facts.fcf_positive_years == 5 and facts.fcf_years == 5
    assert facts.fcf == pytest.approx(co.revenue(2025) * (0.145 - 0.035))
    assert facts.ebitda == pytest.approx(co.revenue(2025) * 0.19)
    assert facts.total_debt == pytest.approx(300e6 * 1.1**9)
    assert facts.total_debt_then == pytest.approx(300e6 * 1.1**7)
    assert facts.net_debt == pytest.approx(300e6 * 1.1**9 - 500e6)
    assert facts.operating_cash_flow_then == pytest.approx(co.revenue(2022) * 0.145)
    assert facts.roic == pytest.approx(
        co.revenue(2025) * 0.16 * 0.79 / (300e6 * 1.1**9 + 2000e6 - 500e6)
    )
    assert facts.missing == ()


def test_margin_median_needs_three_years_and_cash_check_needs_positive_earnings() -> None:
    two = company_facts(build(Co(years=2, first_year=2024)).asof(D("2026-03-01")), (), VP)
    assert two.margin_median is None and two.cash_conversion is None
    assert two.missing == ("fiscal years: 2 of 3",)
    losses = company_facts(build(Co(margin=-0.02)).asof(D("2026-03-01")), (), VP)
    assert losses.cash_conversion is None  # earnings sum not positive: the check does not apply


def test_missing_inputs_are_named() -> None:
    f = build(Co())
    stale = company_facts(f.asof(D("2027-07-10")), (), VP)  # 556 days after the year end
    assert stale.missing == ("annual report to 2025-12-31 is older than 550 days",)
    assert company_facts(f.asof(D("2027-07-04")), (), VP).missing == ()  # exactly 550 days
    f.year_versions[-1] = replace(f.year_versions[-1], revenue=None, diluted_shares=None)
    f.balance_versions = [replace(b, shares=None) for b in f.balance_versions]
    for i, y in enumerate(f.year_versions):
        f.year_versions[i] = replace(y, diluted_shares=None)
    assert company_facts(f.asof(D("2026-03-01")), (), VP).missing == ("revenue", "shares")
    assert company_facts(Fundamentals("NONE", 1).asof(D("2026-03-01")), (), VP).missing == (
        "no annual report",
    )


def test_shares_are_the_larger_count_and_dilution_is_their_three_year_growth() -> None:
    f = build(Co(share_growth=0.04))
    facts = company_facts(f.asof(D("2026-03-01")), (), VP)
    assert facts.shares == pytest.approx(100e6 * 1.04**9)
    assert facts.dilution == pytest.approx(0.04, abs=1e-4)
    f.year_versions[-1] = replace(f.year_versions[-1], diluted_shares=150e6)
    assert company_facts(f.asof(D("2026-03-01")), (), VP).shares == 150e6


def test_a_split_scales_the_share_count_until_a_filing_made_after_it() -> None:
    f = build(Co(quarters=1))
    split = [Split("NWTL", D("2026-03-10"), 2.0)]
    before = company_facts(f.asof(D("2026-03-09")), split, VP)
    assert (before.shares, before.shares_split_factor) == (100e6, 1.0)  # not yet effective
    after = company_facts(f.asof(D("2026-03-10")), split, VP)
    assert (after.shares, after.shares_split_factor) == (200e6, 2.0)
    assert after.dilution == pytest.approx(0.0)  # every older count is on the same basis
    # the 10-Q filed on 5 May reports its own (here: unsplit) count and is taken as it is
    assert company_facts(f.asof(D("2026-05-05")), split, VP).shares_split_factor == 1.0


def test_restatements_show_from_the_restating_filings_date() -> None:
    f = build(Co())
    fy2024 = next(y for y in f.year_versions if y.end == D("2024-12-31"))
    f.year_versions.append(replace(fy2024, filed=D("2026-02-20"), revenue=fy2024.revenue * 0.9))  # type: ignore[operator]
    before = company_facts(f.asof(D("2026-02-19")), (), VP)
    assert before.revenue == pytest.approx(Co().revenue(2024))
    old = year_back(f.asof(D("2026-03-01")).years, 1)
    assert old is not None and old.revenue == pytest.approx(Co().revenue(2024) * 0.9)


def test_facts_ignore_filings_made_after_the_day() -> None:
    f = build(Co(quarters=3))
    for day in (D("2025-06-30"), D("2026-03-01"), D("2026-08-31")):
        assert company_facts(f.asof(day), (), VP) == company_facts(
            cut_after(f, day).asof(day), (), VP
        )


def test_fundamentals_survive_the_json_round_trip() -> None:
    f = parse_companyfacts(QUARTERLY, "QTRL")
    again = Fundamentals.from_json(f.to_json())
    assert again == f
    assert again.asof(D("2026-09-01")) == f.asof(D("2026-09-01"))


def test_tax_is_normalized_only_outside_ten_to_forty_percent() -> None:
    def earned(
        tax: float, median: float | None = 0.24, disc: float = 0.0
    ) -> tuple[float, float, bool]:
        return ttm_earnings(80.0 + disc, disc, 100.0, tax, median, 0.0, 0.0, VP)

    assert earned(10.0) == (80.0, 80.0, False)  # exactly 10 %: as reported
    assert earned(40.0) == (80.0, 80.0, False)  # exactly 40 %
    assert earned(9.9)[:2] == near(76.0, 76.0) and earned(9.9)[2]  # 100 x (1 - 24 %)
    assert earned(40.1)[2] is True
    assert earned(5.0, median=0.05)[0] == pytest.approx(85.0)  # clamped to 15 %
    assert earned(5.0, median=0.50)[0] == pytest.approx(70.0)  # clamped to 30 %
    assert earned(5.0, median=None)[0] == pytest.approx(79.0)  # no history: t
    # pre-tax income is from continuing operations: discontinued is not taken out again
    assert earned(5.0, disc=30.0)[0] == pytest.approx(76.0)
    assert earned(20.0, disc=30.0)[0] == pytest.approx(80.0)  # not normalized: NI - Disc
    assert (
        ttm_earnings(80.0, None, -100.0, 50.0, 0.2, 0.0, 0.0, VP)[2] is False
    )  # a loss before tax


def test_a_filing_with_a_total_and_its_parts_adds_one_amount() -> None:
    both = {"AssetImpairmentCharges": 100e6, "GoodwillImpairmentLoss": 60e6}
    facts = company_facts(build(Co(one_offs={2025: both})).asof(D("2026-03-01")), (), VP)
    assert facts.charges_rare == 100e6 and [o.family for o in facts.one_offs] == ["impairment"]
    combined = {
        **both,
        "RestructuringCostsAndAssetImpairmentCharges": 150e6,
        "RestructuringCharges": 40e6,
    }
    facts = company_facts(build(Co(one_offs={2025: combined})).asof(D("2026-03-01")), (), VP)
    assert facts.charges_rare == 150e6


def test_a_sign_flip_that_only_the_subtraction_made_is_not_a_reversal() -> None:
    # The 10-K tagged 30 of impairment for the year; the 10-Q's comparative says 50 for the
    # first half of that year (tagged differently). 30 + 0 - 50 is not a gain of 20.
    f = build(Co(one_offs={2025: {"GoodwillImpairmentLoss": 30e6}}, quarters=2))
    prior = next(q for q in f.interim_versions if q.end == D("2025-06-30"))
    f.interim_versions[f.interim_versions.index(prior)] = replace(
        prior, one_offs=(("GoodwillImpairmentLoss", 50e6),)
    )
    facts = company_facts(f.asof(D("2026-09-01")), (), VP)
    assert facts.gains == 0.0 and facts.charges_rare == 0.0 and facts.one_offs == ()
    # a reversal that a period really reported is a gain
    half = next(q for q in f.interim_versions if q.end == D("2026-06-30"))
    f.interim_versions[f.interim_versions.index(half)] = replace(
        half, one_offs=(("GoodwillImpairmentLoss", -10e6),)
    )
    facts = company_facts(f.asof(D("2026-09-01")), (), VP)
    assert facts.gains == pytest.approx(30e6) and facts.charges_rare == 0.0


def test_a_foreign_filer_on_20f_has_annual_data_only_and_ifrs_tags_are_not_read() -> None:
    def annual_rows(value: float) -> list[dict[str, Any]]:
        return [
            row(
                f"{y}-12-31",
                value,
                f"{y + 1}-04-10",
                start=f"{y}-01-01",
                form="20-F",
                accn=f"F-{y}",
            )
            for y in (2023, 2024, 2025)
        ]

    body = companyfacts(
        {
            "Revenues": annual_rows(900),
            "NetIncomeLoss": annual_rows(90),
            "CommonStockSharesOutstanding": [row("2025-12-31", 50.0, "2026-04-10", form="20-F")],
        }
    )
    facts = company_facts(parse_companyfacts(body, "FRGN").asof(D("2026-11-01")), (), VP)
    assert facts.fiscal_years == 3 and facts.annual_only and facts.missing == ()
    assert facts.filing is not None and (facts.filing.form, facts.filing.accession) == (
        "20-F",
        "F-2025",
    )
    ifrs = {
        "cik": 9,
        "facts": {"ifrs-full": {"Revenue": {"units": {"EUR": [year(2025, 5, "2026-03-01")]}}}},
    }
    parsed = parse_companyfacts(json.dumps(ifrs).encode(), "IFRS")
    assert company_facts(parsed.asof(D("2026-11-01")), (), VP).missing == ("no annual report",)


def test_a_rare_charge_of_an_earlier_year_is_out_of_that_years_margin() -> None:
    """m5 uses base earnings per year: a rare impairment two years ago, none in the last 12
    months, must not drag the median margin (and so E_cycle and E_c) down."""
    hit = {y: {"GoodwillImpairmentLoss": 200e6} for y in (2022, 2023)}
    co = Co(first_year=2022, years=4, one_offs=hit, net_income_extra=dict.fromkeys(hit, -158e6))
    facts = company_facts(build(co).asof(D("2026-03-01")), (), VP)
    assert facts.charges_rare == 0.0
    assert facts.margin_median == pytest.approx(0.11)
    often = {y: {"GoodwillImpairmentLoss": 200e6} for y in (2022, 2023, 2024)}
    co = replace(co, one_offs=often, net_income_extra=dict.fromkeys(often, -158e6))
    habit = company_facts(build(co).asof(D("2026-03-01")), (), VP).margin_median
    assert habit is not None and habit < 0.11  # three of four years: a habit, it stays in
