"""Sleeve D: property tests with hypothesis.

Property 7 (sizing) is in ``tests/test_contrarian_risk.py``, property 8 (lifecycle) in
``tests/test_contrarian_lifecycle.py``.
"""

from dataclasses import replace
from datetime import date, datetime, timedelta

import pytest
from hypothesis import assume, given, settings
from hypothesis import strategies as st

from homehub_trading.contrarian import alert_rules
from homehub_trading.contrarian.alert_rules import Line, cap_batch
from homehub_trading.contrarian.facts import company_facts
from homehub_trading.contrarian.params import ContrarianParams, ValuationParams
from homehub_trading.contrarian.screen import ScreenInputs, evaluate, ranks, screen
from homehub_trading.contrarian.valuation import (
    Override,
    ValuationInputs,
    appraise,
    fair_value,
    value,
)
from homehub_trading.data.bars import BarSeries, DailyBar, Split, split_adjusted
from homehub_trading.data.fundamentals import Balance, FiscalYear, Fundamentals, Interim
from tests.dcompany import Co, bars, build, path

P = ContrarianParams()
VP = P.valuation
DAY = date(2026, 3, 2)
PER_SHARE = ("eps_cons", "eps_base", "fair_cons", "fair_base", "buy_price", "sell_point")

rate = st.floats(-0.3, 0.5, allow_nan=False)
maybe_rate = st.none() | rate


@st.composite
def bands(draw: st.DrawFn) -> tuple[float, float, float] | None:
    if draw(st.booleans()):
        return None
    low = draw(st.floats(3, 40))
    mid = low + draw(st.floats(0, 15))
    return (round(low, 1), round(mid, 1), round(mid + draw(st.floats(0, 15)), 1))


@st.composite
def inputs(draw: st.DrawFn, with_overrides: bool = False) -> ValuationInputs:
    revenue = draw(st.floats(1e7, 1e11))
    net_income = revenue * draw(st.floats(-0.2, 0.4))
    pretax = draw(st.none() | st.floats(-0.3, 0.6).map(lambda m: revenue * m))
    overrides: list[Override] = []
    if with_overrides:
        for field, values in (
            ("guidance", st.floats(-0.1, 0.4)),
            ("risk_discount", st.floats(0, 0.5)),
            ("margin_of_safety", st.floats(0.01, 0.6)),
            ("fair_value_base", st.floats(0.5, 500)),
            ("fair_value_cons", st.floats(0.5, 500)),
            ("pe_exit_cons", st.floats(4, 40)),
            ("eps_cons", st.floats(0.01, 50)),
        ):
            if draw(st.booleans()):
                overrides.append(Override(field, draw(values), len(overrides) + 1))
    return ValuationInputs(
        revenue=revenue,
        net_income=net_income,
        discontinued=draw(st.none() | st.floats(-0.05, 0.05).map(lambda m: revenue * m)),
        pretax_income=pretax,
        tax_expense=None if pretax is None else pretax * draw(st.floats(-0.2, 0.7)),
        tax_rate_median=draw(st.none() | st.floats(0, 0.6)),
        gains=revenue * draw(st.floats(0, 0.2)),
        charges_rare=revenue * draw(st.floats(0, 0.2)),
        margin_median=draw(st.none() | st.floats(-0.1, 0.4)),
        cash_conversion=draw(st.none() | st.floats(0, 3)),
        shares=draw(st.floats(1e6, 1e10)),
        dilution=draw(st.none() | st.floats(-0.1, 0.2)),
        growth_2y=draw(maybe_rate),
        growth_3y=draw(maybe_rate),
        growth_5y=draw(maybe_rate),
        band=draw(bands()),
        caution=draw(st.booleans()),
        overrides=tuple(overrides),
    )


# ------------------------------------------------- 1: fair values rise and fall as they should


@given(
    eps=st.floats(0.01, 500),
    growth=st.floats(-0.2, 0.3),
    pe=st.floats(3, 60),
    required=st.floats(0.01, 0.3),
    bump=st.floats(0.001, 0.5),
)
def test_the_fair_value_formula_rises_with_eps_growth_and_multiple_and_falls_with_r(
    eps: float, growth: float, pe: float, required: float, bump: float
) -> None:
    base = fair_value(eps, growth, pe, required, 5)
    assert base > 0
    assert fair_value(eps * (1 + bump), growth, pe, required, 5) > base
    assert fair_value(eps, growth + bump * 0.1, pe, required, 5) > base
    assert fair_value(eps, growth, pe * (1 + bump), required, 5) > base
    assert fair_value(eps, growth, pe, required + bump * 0.1, 5) < base


@settings(max_examples=300)
@given(i=inputs(), bump=st.floats(0.001, 0.3))
def test_the_models_fair_values_follow_growth_multiples_r_and_dilution(
    i: ValuationInputs, bump: float
) -> None:
    v = value(i, VP)
    assume(v.valued)
    assert v.fair_base is not None and v.fair_cons is not None
    assume(v.fair_cons > 1e-6)  # not a company whose earnings are a rounding error

    def both(other: ValuationInputs, p: ValuationParams = VP) -> tuple[float, float] | None:
        w = value(other, p)
        return (w.fair_cons or 0.0, w.fair_base or 0.0) if w.valued else None

    slack = 1 + 1e-9
    faster = both(
        replace(
            i,
            growth_2y=None if i.growth_2y is None else i.growth_2y + bump,
            growth_3y=None if i.growth_3y is None else i.growth_3y + bump,
            growth_5y=None if i.growth_5y is None else i.growth_5y + bump,
        )
    )
    assert (
        faster is not None and faster[0] * slack >= v.fair_cons and faster[1] * slack >= v.fair_base
    )
    if i.band is not None:
        richer = both(replace(i, band=tuple(x * (1 + bump) for x in i.band)))  # type: ignore[arg-type]
        assert (
            richer is not None
            and richer[0] * slack >= v.fair_cons
            and richer[1] * slack >= v.fair_base
        )
    stricter = both(i, replace(VP, required_return=VP.required_return + bump * 0.2))
    assert stricter is not None and stricter[0] < v.fair_cons and stricter[1] < v.fair_base
    diluted = both(replace(i, dilution=max(i.dilution or 0.0, 0.0) + bump * 0.2))
    assert diluted is not None and diluted[0] < v.fair_cons * slack and diluted[1] < v.fair_base
    earning = value(replace(i, net_income=(i.net_income or 0) + bump * (i.revenue or 0)), VP)
    assert (
        earning.valued and (earning.fair_base or 0) * slack >= v.fair_base
    )  # more EPS, more value
    assert (earning.e_base or 0) * slack >= (v.e_base or 0)


# ------------------------------------------------------- 2: the order of the price levels


@settings(max_examples=400)
@given(i=inputs(with_overrides=True), fx=st.floats(0.2, 5))
def test_buy_price_under_conservative_value_under_base_value_always(
    i: ValuationInputs, fx: float
) -> None:
    v = value(i, VP, fx)
    assume(v.status != "not_valued")
    if v.fair_cons is not None:
        assert v.buy_price is not None and 0 < v.buy_price < v.fair_cons
    if v.fair_cons is not None and v.fair_base is not None:
        assert v.fair_cons <= v.fair_base
    if v.sell_point is not None:
        assert v.near_target is not None and 0 < v.near_target < v.sell_point
    if v.valued:
        assert v.model_fair_cons is not None and v.model_fair_base is not None
        assert 0 < v.model_fair_cons <= v.model_fair_base


# ---------------------------------------------------------------- 3: a split changes no ratio


@settings(max_examples=12, deadline=None)
@given(
    ratio=st.sampled_from([2.0, 3.0, 1.5, 4.0, 0.5, 0.1]),
    ex_offset=st.integers(5, 400),
    growth=st.floats(0.0, 0.12),
    margin=st.floats(0.05, 0.2),
    low=st.floats(8.0, 40.0),
)
def test_a_split_scales_every_per_share_number_and_leaves_ratios_and_tier(
    ratio: float, ex_offset: int, growth: float, margin: float, low: float
) -> None:
    day = date(2026, 11, 20)
    fund = build(Co(growth=growth, margin=margin, quarters=0))  # the last filing: 20 Feb 2026
    traded = bars(path((700, low * 1.2), (500, low * 3), (250, low)), end=day)
    ex = traded[-ex_offset].day
    assume(ex > date(2026, 2, 20))  # after the last filing, so the share count is scaled
    split = [Split("NWTL", ex, ratio)]
    after = [
        b
        if b.day < ex
        else DailyBar(
            b.day, b.open / ratio, b.high / ratio, b.low / ratio, b.close / ratio, b.volume * ratio
        )
        for b in traded
    ]
    a = appraise(fund, traded, [], day, VP, P.band)
    b = appraise(fund, after, split, day, VP, P.band)
    assert b.inputs.shares == pytest.approx((a.inputs.shares or 0) * ratio)
    assert b.band == a.band and b.valuation.status == a.valuation.status
    for name in PER_SHARE:
        x, y = getattr(a.valuation, name), getattr(b.valuation, name)
        assert (x is None and y is None) or y == pytest.approx(x / ratio), name
    for name in ("growth_base", "growth_cons", "pe_base", "pe_cons", "e_base", "e_cons", "flags"):
        assert getattr(a.valuation, name) == getattr(b.valuation, name), name
    plain = evaluate(day, fund, BarSeries("NWTL", traded), [], a.valuation, P)
    adjusted = evaluate(
        day, fund, BarSeries("NWTL", split_adjusted(after, split)), split, b.valuation, P
    )
    assert adjusted.result.tier == plain.result.tier
    assert [c.passed for c in adjusted.result.criteria] == [c.passed for c in plain.result.criteria]
    assert adjusted.result.score == pytest.approx(plain.result.score)
    assert adjusted.market_value == pytest.approx(plain.market_value)
    assert adjusted.pe == pytest.approx(plain.pe) and adjusted.implied_growth == pytest.approx(
        plain.implied_growth
    )
    assert adjusted.tech is not None and plain.tech is not None
    assert adjusted.tech.drawdown == pytest.approx(plain.tech.drawdown)
    assert adjusted.tech.flags == plain.tech.flags and not adjusted.unusual_move
    assert adjusted.tech.high_5y == pytest.approx((plain.tech.high_5y or 0) / ratio)


# ---------------------------------------------------------------------------- 4: one-offs


@settings(max_examples=60, deadline=None)
@given(
    x=st.floats(1e5, 5e8),
    tag=st.sampled_from(
        ["GainLossOnSaleOfBusiness", "GainLossOnInvestments", "GainsLossesOnExtinguishmentOfDebt"]
    ),
    margin=st.floats(0.03, 0.25),
)
def test_a_one_off_gain_never_changes_conservative_earnings_or_the_cash_check(
    x: float, tag: str, margin: float
) -> None:
    plain = appraise(build(Co(margin=margin)), [], [], DAY, VP, P.band)
    gain = appraise(
        build(Co(margin=margin, one_offs={2025: {tag: x}}, net_income_extra={2025: 0.79 * x})),
        [],
        [],
        DAY,
        VP,
        P.band,
    )
    assert gain.facts.gains == pytest.approx(x)
    assert gain.valuation.e_cons_ttm == pytest.approx(plain.valuation.e_cons_ttm, rel=1e-9)
    assert gain.valuation.e_cons == pytest.approx(plain.valuation.e_cons, rel=1e-9)
    assert gain.valuation.e_base == pytest.approx(plain.valuation.e_base, rel=1e-9)
    assert gain.facts.cash_conversion == pytest.approx(plain.facts.cash_conversion, rel=1e-9)


@settings(max_examples=60, deadline=None)
@given(
    x=st.floats(1e5, 5e8),
    tag=st.sampled_from(
        ["RestructuringCharges", "GoodwillImpairmentLoss", "LitigationSettlementExpense"]
    ),
    margin=st.floats(0.03, 0.25),
)
def test_a_rare_charge_never_lowers_base_earnings(x: float, tag: str, margin: float) -> None:
    plain = appraise(build(Co(margin=margin)), [], [], DAY, VP, P.band)
    hit = appraise(
        build(Co(margin=margin, one_offs={2025: {tag: x}}, net_income_extra={2025: -0.79 * x})),
        [],
        [],
        DAY,
        VP,
        P.band,
    )
    assert hit.facts.charges_rare == pytest.approx(x) and hit.facts.charges_recurring == 0.0
    assert (hit.valuation.e_base_ttm or 0) >= (plain.valuation.e_base_ttm or 0) * (1 - 1e-9)
    if plain.valuation.valued and hit.valuation.valued:
        assert (hit.valuation.e_base or 0) >= (plain.valuation.e_base or 0) * (1 - 1e-9)
        assert (hit.valuation.e_cons_ttm or 0) < (plain.valuation.e_cons_ttm or 0)  # stays in


@settings(max_examples=300)
@given(i=inputs(), more=st.floats(0, 0.5))
def test_base_earnings_never_fall_when_ttm_base_earnings_rise(
    i: ValuationInputs, more: float
) -> None:
    a = value(i, VP)
    b = value(replace(i, net_income=(i.net_income or 0) + more * (i.revenue or 0)), VP)
    assume(a.e_base is not None and b.e_base is not None)
    assert (b.e_base_ttm or 0) >= (a.e_base_ttm or 0) or "tax_normalized" in b.flags
    assert (b.e_base or 0) >= (a.e_base or 0) - 1e-6 * abs(a.e_base or 0)


# ------------------------------------------------------- 5: same inputs, same hash, same result


@settings(max_examples=300)
@given(i=inputs(with_overrides=True), fx=st.floats(0.2, 5))
def test_same_inputs_same_hash_same_outputs(i: ValuationInputs, fx: float) -> None:
    again = ValuationInputs.from_json(i.to_json())
    assert again == i and again.hash() == i.hash()
    assert value(again, VP, fx) == value(i, VP, fx) == value(i, VP, fx)
    assert value(i, VP, fx).to_json() == value(again, VP, fx).to_json()
    bumped = replace(i, revenue=(i.revenue or 0) + 1.0)
    assert bumped.hash() != i.hash()


# --------------------------------------------------------------------- 6: point in time


@st.composite
def later_filings(
    draw: st.DrawFn, after: date
) -> tuple[list[FiscalYear], list[Interim], list[Balance]]:
    def filed() -> date:
        return after + timedelta(days=draw(st.integers(1, 900)))

    amount = st.floats(-5e9, 5e9)
    years = [
        FiscalYear(
            date(draw(st.integers(2016, 2027)), 12, 31),
            filed(),
            draw(amount),
            draw(amount),
            draw(amount),
            draw(amount),
        )
        for _ in range(draw(st.integers(0, 4)))
    ]
    quarters = []
    for _ in range(draw(st.integers(0, 4))):
        year, months = draw(st.integers(2024, 2027)), draw(st.sampled_from([3, 6, 9]))
        quarters.append(
            Interim(
                date(year, months, 30), filed(), draw(amount), draw(amount), start=date(year, 1, 1)
            )
        )
    balances = [
        Balance(
            date(draw(st.integers(2016, 2027)), 12, 31),
            filed(),
            total_debt=draw(st.floats(0, 5e9)),
            shares=draw(st.floats(1e6, 1e10)),
        )
        for _ in range(draw(st.integers(0, 4)))
    ]
    return years, quarters, balances


@settings(max_examples=40, deadline=None)
@given(data=st.data(), offset=st.integers(0, 600), quarters=st.integers(0, 3))
def test_filings_made_after_the_valuation_date_never_change_it(
    data: st.DataObject, offset: int, quarters: int
) -> None:
    day = date(2025, 3, 1) + timedelta(days=offset)
    honest = build(Co(quarters=quarters))
    prices = bars(path((400, 30.0), (300, 60.0), (200, 28.0)), end=date(2026, 11, 20))
    known = [b for b in prices if b.day <= day]
    years, interims, balances = data.draw(later_filings(day))
    tampered = Fundamentals(
        honest.symbol,
        honest.cik,
        [*honest.year_versions, *years],
        [*honest.balance_versions, *balances],
        [*honest.interim_versions, *interims],
        list(honest.filings),
    )
    a = appraise(honest, known, [], day, VP, P.band)
    b = appraise(tampered, prices, [], day, VP, P.band)
    assert a.inputs == b.inputs and a.inputs.hash() == b.inputs.hash()
    assert a.valuation == b.valuation and a.band == b.band
    assert company_facts(honest.asof(day), [], VP) == company_facts(tampered.asof(day), [], VP)
    assert evaluate(day, honest, BarSeries("X", known), [], a.valuation, P) == evaluate(
        day, tampered, BarSeries("X", prices), [], b.valuation, P
    )


# ------------------------------------------------------------- 10: a score stands alone


@st.composite
def screen_inputs(draw: st.DrawFn) -> ScreenInputs:
    amount = st.floats(-1e10, 1e10)
    return ScreenInputs(
        price=draw(st.none() | st.floats(0.5, 500)),
        drawdown=draw(st.none() | st.floats(0, 1)),
        revenue=draw(st.none() | st.floats(1e6, 1e11)),
        revenue_at_high=draw(st.none() | st.floats(1e6, 1e11)),
        growth_3y=draw(maybe_rate),
        fcf=draw(st.none() | amount),
        operating_cash_flow=draw(st.none() | amount),
        operating_cash_flow_then=draw(st.none() | amount),
        fcf_positive_years=draw(st.integers(0, 5)),
        net_debt=draw(st.none() | amount),
        ebitda=draw(st.none() | amount),
        cash_and_investments=draw(st.none() | st.floats(0, 1e10)),
        total_debt=draw(st.none() | st.floats(0, 1e10)),
        total_debt_then=draw(st.none() | st.floats(0, 1e10)),
        eps_base=draw(st.none() | st.floats(0.01, 50)),
        years_back=draw(st.none() | st.floats(0, 30)),
        revenue_multiple=draw(st.none() | st.floats(0.1, 10)),
        cash_conversion=draw(st.none() | st.floats(0, 3)),
        valued=draw(st.booleans()),
        distress=draw(st.sampled_from([(), ("accounting",)])),
        roic=draw(st.none() | st.floats(-0.5, 1)),
        fair_cons=draw(st.none() | st.floats(0.5, 500)),
        buy_price=draw(st.none() | st.floats(0.5, 500)),
        market_value=draw(st.none() | st.floats(1e7, 1e12)),
        timing_ok=draw(st.booleans()),
        peak_margins=draw(st.booleans()),
        dilution=draw(st.booleans()),
        caution=draw(st.booleans()),
    )


@settings(max_examples=60)
@given(me=screen_inputs(), others=st.lists(screen_inputs(), max_size=12))
def test_a_companys_score_does_not_change_when_other_companies_are_added(
    me: ScreenInputs, others: list[ScreenInputs]
) -> None:
    alone = screen(me, P.screen)
    assert 0.0 <= alone.score <= 100.0
    results = [screen(o, P.screen) for o in others]
    assert screen(me, P.screen) == alone  # nothing leaks from one company to the next
    table = [
        (k, r.tier, r.score, o.market_value, f"S{k:03d}")
        for k, (o, r) in enumerate(zip(others, results, strict=True))
    ]
    one = ranks([("me", alone.tier, alone.score, me.market_value, "ME")])
    many = ranks([*table, ("me", alone.tier, alone.score, me.market_value, "ME")])
    assert one["me"] == 1 and 1 <= many["me"] <= len(others) + 1
    tiers = {k: r.tier for k, r in enumerate(results)}
    same_tier = sorted(n for k, n in many.items() if k == "me" or tiers[k] == alone.tier)  # type: ignore[index]
    assert same_tier == list(range(1, len(same_tier) + 1))  # ranks inside a tier: 1, 2, 3, ...
    # timing is worth five points at most and never a tier
    on, off = (
        screen(replace(me, timing_ok=True), P.screen),
        screen(replace(me, timing_ok=False), P.screen),
    )
    assert on.tier == off.tier and 0 <= on.score - off.score <= 5.0 + 1e-9


# ------------------------------------------------------------------ 9. alerts (5.4)

causes = st.one_of(st.integers(0, 10**6), st.text(min_size=1, max_size=20))
kinds = st.sampled_from(sorted(alert_rules.KINDS))
companies = st.none() | st.integers(1, 10**6)


@settings(max_examples=300)
@given(a=st.tuples(kinds, companies, causes), b=st.tuples(kinds, companies, causes))
def test_one_cause_gives_one_alert_key(
    a: tuple[str, int | None, object], b: tuple[str, int | None, object]
) -> None:
    """The dedupe key is the cause: equal keys exactly when kind, company and cause match."""
    same = (a[0], a[1] or 0, str(a[2])) == (b[0], b[1] or 0, str(b[2]))
    assert (alert_rules.key(*a) == alert_rules.key(*b)) == same
    assert alert_rules.draft(a[0], "x", a[2], a[1]).key == alert_rules.key(*a)


line_rows = st.lists(st.tuples(st.integers(0, 5), st.booleans()), max_size=12)


@settings(max_examples=400)
@given(
    runs=st.lists(line_rows, min_size=1, max_size=6),
    cap=st.integers(0, 8),
    module_cap=st.integers(1, 12),
    other=st.integers(0, 12),
)
def test_the_daily_cap_holds_essential_lines_always_go_and_more_is_said_once(
    runs: list[list[tuple[int, bool]]], cap: int, module_cap: int, other: int
) -> None:
    """A day of sender runs, each with new lines (priority, essential) arriving, as the
    outbox calls the cap: what went out is counted, what is held is suppressed."""
    start = datetime(2026, 11, 23, 7, 0)
    sent_plain, sent_module, more_lines = 0, other, 0
    waiting: list[Line] = []
    next_id = 1
    for n, arrivals in enumerate(runs):
        for priority, essential in arrivals:
            made = start + timedelta(minutes=10 * n, seconds=next_id)
            waiting.append(Line(next_id, priority, essential, made))
            next_id += 1
        batch = cap_batch(
            waiting,
            sent_plain=sent_plain,
            sent_module=sent_module,
            cap=cap,
            module_cap=module_cap,
            more_sent=more_lines > 0,
        )
        by_id = {a.id: a for a in waiting}
        assert set(batch.send) | set(batch.hold) == set(by_id)
        assert not set(batch.send) & set(batch.hold)
        must = [a for a in waiting if a.essential]
        assert {a.id for a in must} <= set(batch.send)  # never held back
        plain = [by_id[i] for i in batch.send if not by_id[i].essential]
        more = 1 if batch.more else 0
        assert batch.more in (0, len(batch.hold))
        # the plain lines and the "more" line fit both caps; only essential lines go over
        assert sent_plain + len(plain) + more <= max(cap, sent_plain)
        assert sent_module + len(plain) + more <= max(module_cap, sent_module + len(must))
        # the best plain lines go first
        rank = sorted(
            (a for a in waiting if not a.essential), key=lambda a: (a.priority, a.created_at, a.id)
        )
        assert [a.id for a in plain] == [a.id for a in rank[: len(plain)]]
        sent_plain += len(plain) + more
        sent_module += len(batch.send) + more
        more_lines += more
        waiting = []
    assert more_lines <= 1
    assert sent_plain <= cap
