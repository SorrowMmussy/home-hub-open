"""The screen: criteria C1-C13, tiers, the 0-100 score, the funnel, the
universe floors and the caution flag.

Pure and per company: a company's result depends on its own numbers only, so the same code
scores one company after a new filing and two thousand on Saturday, and a score can be tested
alone. :func:`screen` works on plain numbers (:class:`ScreenInputs`); :func:`evaluate` builds
them from the filings, the bars and the current valuation as known on one day.

A criterion in ``score`` mode never fails the screen: its pass or fail is what the owner sees and
its weight is a score part or a penalty. An unknown value fails a criterion, with three
exceptions that need evidence to fail: C3b and C7 (their failure is a penalty) and C10 (cash
check not applicable).
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from homehub_trading.contrarian.facts import Facts, company_facts
from homehub_trading.contrarian.lifecycle import fundamental_breaks
from homehub_trading.contrarian.params import (
    ContrarianParams,
    ScreenParams,
    UniverseParams,
    in_ranges,
)
from homehub_trading.contrarian.technicals import Technicals, technicals, unusual_move
from homehub_trading.contrarian.valuation import (
    Valuation,
    forward_pe,
    implied_growth,
    price_to_earnings,
)
from homehub_trading.data.bars import BarSeries, Split
from homehub_trading.data.fundamentals import Fundamentals

TIERS = ("gem", "near", "on_sale", "approaching")
CRITERIA_NAMES = {
    "C1": "Crashed",
    "C2": "Revenue still growing",
    "C3": "Real cash now",
    "C3b": "Cash flow rising",
    "C4": "Real cash before",
    "C5": "Debt manageable",
    "C6": "More cash than debt",
    "C7": "Debt not rising",
    "C8": "Not hype",
    "C9": "Back to an old price",
    "C10": "Earnings backed by cash",
    "C11": "Valued",
    "C12": "No distress",
    "C13": "Returns on capital",
}
TIMES = chr(0xD7)
MONTH_NAMES = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)
FUNNEL = (
    ("crashed", ("C1",)),
    ("growing", ("C2",)),
    ("cash_and_debt", ("C3", "C4", "C5", "C10", "C12")),
)


@dataclass(frozen=True)
class ScreenInputs:
    """The numbers the criteria and the score read. ``None`` = unknown."""

    price: float | None = None
    drawdown: float | None = None
    revenue: float | None = None  # last 12 months
    revenue_at_high: float | None = None  # as known on the day of the 5-year high
    growth_3y: float | None = None
    fcf: float | None = None
    operating_cash_flow: float | None = None
    operating_cash_flow_then: float | None = None
    fcf_positive_years: int = 0
    net_debt: float | None = None
    ebitda: float | None = None
    cash_and_investments: float | None = None
    total_debt: float | None = None
    total_debt_then: float | None = None
    eps_base: float | None = None
    years_back: float | None = None
    revenue_multiple: float | None = None
    cash_conversion: float | None = None  # None = not applicable (or unknown)
    valued: bool = False
    distress: tuple[str, ...] = ()
    roic: float | None = None
    fair_cons: float | None = None
    buy_price: float | None = None
    market_value: float | None = None
    timing_ok: bool = False
    peak_margins: bool = False
    dilution: bool = False
    caution: bool = False


@dataclass(frozen=True)
class CriterionResult:
    id: str
    name: str
    value: float | None
    threshold: float
    mode: str
    passed: bool
    note: str = ""

    def to_json(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "value": self.value,
            "threshold": self.threshold,
            "mode": self.mode,
            "passed": self.passed,
            "note": self.note,
        }


@dataclass(frozen=True)
class ScreenResult:
    criteria: tuple[CriterionResult, ...]
    tier: str | None
    score: float
    parts: Mapping[str, float] = field(default_factory=dict)  # score part -> points
    penalties: tuple[str, ...] = ()

    def passed(self, cid: str) -> bool:
        return next(c.passed for c in self.criteria if c.id == cid)

    @property
    def failed_hard(self) -> tuple[str, ...]:
        return tuple(c.id for c in self.criteria if c.mode == "hard" and not c.passed)


def _ratio(top: float | None, bottom: float | None) -> float | None:
    if top is None or bottom is None or bottom <= 0:
        return None
    return top / bottom


def _criteria(i: ScreenInputs, p: ScreenParams) -> tuple[CriterionResult, ...]:
    c = p.criteria

    def result(cid: str, value: float | None, passed: bool, note: str = "") -> CriterionResult:
        return CriterionResult(
            cid, CRITERIA_NAMES[cid], value, c[cid].threshold, c[cid].mode, passed, note
        )

    def at_least(cid: str, value: float | None, note: str = "") -> CriterionResult:
        return result(cid, value, value is not None and value >= c[cid].threshold, note)

    grew = i.revenue is not None and i.revenue_at_high is not None and i.revenue > i.revenue_at_high
    ocf_ratio = _ratio(i.operating_cash_flow, i.operating_cash_flow_then)
    cash_falling = (
        i.operating_cash_flow is not None
        and i.operating_cash_flow_then is not None
        and i.operating_cash_flow < c["C3b"].threshold * i.operating_cash_flow_then
    )
    net_cash = i.net_debt is not None and i.net_debt <= 0
    earning = i.ebitda is not None and i.ebitda > 0
    leverage = i.net_debt / i.ebitda if i.net_debt is not None and i.ebitda and earning else None
    debt_ok = earning and (net_cash or (leverage is not None and leverage <= c["C5"].threshold))
    no_debt = i.total_debt is not None and i.total_debt <= 0
    cover = _ratio(i.cash_and_investments, i.total_debt)
    debt_change = _ratio(i.total_debt, i.total_debt_then)
    debt_rising = not net_cash and (
        (debt_change is not None and debt_change > c["C7"].threshold)
        or (i.total_debt_then == 0 and (i.total_debt or 0) > 0)
    )
    pe = price_ratio(i.price, i.eps_base)
    old = i.years_back is not None and i.years_back >= p.old_price_years
    return (
        result(
            "C1",
            i.drawdown,
            i.drawdown is not None and c["C1"].threshold <= i.drawdown <= p.drawdown_max,
            f"up to {p.drawdown_max:.0%}",
        ),
        result(
            "C2",
            i.growth_3y,
            grew and i.growth_3y is not None and i.growth_3y >= c["C2"].threshold,
            "" if grew else "revenue is not above the revenue at the price high",
        ),
        result("C3", i.fcf, i.fcf is not None and i.fcf > c["C3"].threshold),
        result(
            "C3b",
            ocf_ratio,
            not cash_falling,
            "" if ocf_ratio is not None or cash_falling else "no comparison",
        ),
        at_least("C4", float(i.fcf_positive_years)),
        result(
            "C5",
            leverage,
            debt_ok,
            "net cash" if net_cash and earning else ("" if earning else "EBITDA not positive"),
        ),
        result(
            "C6",
            cover,
            no_debt or (cover is not None and cover >= c["C6"].threshold),
            "no debt" if no_debt else "",
        ),
        result("C7", debt_change, not debt_rising, "net cash" if net_cash else ""),
        result("C8", pe, i.valued and pe is not None and pe <= c["C8"].threshold),
        result(
            "C9",
            i.revenue_multiple,
            old and i.revenue_multiple is not None and i.revenue_multiple >= c["C9"].threshold,
            "" if old else f"under {p.old_price_years:g} years back",
        ),
        result(
            "C10",
            i.cash_conversion,
            i.cash_conversion is None or i.cash_conversion >= c["C10"].threshold,
            "not applicable" if i.cash_conversion is None else "",
        ),
        result("C11", 1.0 if i.valued else 0.0, i.valued),
        result("C12", float(len(i.distress)), not i.distress, "; ".join(i.distress)),
        at_least("C13", i.roic),
    )


def price_ratio(price: float | None, per_share: float | None) -> float | None:
    return _ratio(price, per_share)


def _score(
    i: ScreenInputs, criteria: Mapping[str, CriterionResult], p: ScreenParams
) -> tuple[float, dict[str, float], tuple[str, ...]]:
    net_cash = i.net_debt is not None and i.net_debt <= 0
    earning = i.ebitda is not None and i.ebitda > 0
    leverage = 0.0 if net_cash else _ratio(i.net_debt, i.ebitda)
    old = i.years_back is not None and i.years_back >= p.old_price_years
    parts = {
        "cheapness": p.cheapness.of(_ratio(i.price, i.fair_cons)),
        "old_price": p.old_price.of(i.revenue_multiple) if old else 0.0,
        "fcf_yield": p.fcf_yield.of(_ratio(i.fcf, i.market_value) if i.fcf else None),
        "balance": p.balance.of(leverage) if earning else 0.0,
        "returns": p.returns.of(i.roic),
        "growth": p.growth.of(i.growth_3y),
        "cash": p.cash.of(i.cash_conversion),
        "timing": p.timing_points if i.timing_ok else 0.0,
    }
    penalties = tuple(
        name
        for name, on in (
            ("cash_flow_falling", not criteria["C3b"].passed),
            ("debt_rising", not criteria["C7"].passed),
            ("peak_margins", i.peak_margins),
            ("dilution", i.dilution),
            ("caution", i.caution),
        )
        if on
    )
    total = sum(parts.values()) - p.penalty * len(penalties)
    return min(100.0, max(0.0, total)), parts, penalties


def _tier(i: ScreenInputs, criteria: Sequence[CriterionResult], p: ScreenParams) -> str | None:
    failed = [c.id for c in criteria if c.mode == "hard" and not c.passed]
    if not failed:
        if i.price is None or i.fair_cons is None or i.buy_price is None:
            return None
        if i.price <= i.buy_price:
            return "gem"
        return "near" if i.price <= i.fair_cons else "on_sale"
    low = p.criteria["C1"].threshold
    if failed == ["C1"] and i.drawdown is not None and p.approaching <= i.drawdown < low:
        return "approaching"
    return None


def screen(i: ScreenInputs, p: ScreenParams) -> ScreenResult:
    """Criteria, tier and score of one company."""
    criteria = _criteria(i, p)
    score, parts, penalties = _score(i, {c.id: c for c in criteria}, p)
    return ScreenResult(criteria, _tier(i, criteria, p), score, parts, penalties)


def rank_key(score: float, market_value: float | None, symbol: str) -> tuple[float, float, str]:
    """Sort key inside a tier: score, then the larger market value, then the ticker."""
    return (-score, -(market_value or 0.0), symbol)


def ranks[K](rows: Iterable[tuple[K, str | None, float, float | None, str]]) -> dict[K, int]:
    """Rank inside its tier (1 = best) for rows of (key, tier, score, market value, symbol).

    Companies without a tier are ranked among themselves: the fundamentals-only quality list.
    """
    groups: dict[str | None, list[tuple[tuple[float, float, str], K]]] = {}
    for key, tier, score, market_value, symbol in rows:
        groups.setdefault(tier, []).append((rank_key(score, market_value, symbol), key))
    return {
        key: n
        for group in groups.values()
        for n, (_, key) in enumerate(sorted(group, key=lambda row: row[0]), start=1)
    }


def funnel(rows: Iterable[tuple[Mapping[str, bool], str | None]]) -> dict[str, int]:
    """Counts of the screen's funnel. ``rows``: per company :func:`hard_passes` and its tier.

    Each step is a subset of the one before, and ``buy_zone`` is the number of gems.
    """
    counts = {"universe": 0, **{name: 0 for name, _ in FUNNEL}, "below_conservative": 0}
    counts["buy_zone"] = 0
    for passed, tier in rows:
        counts["universe"] += 1
        for name, ids in FUNNEL:
            if not all(passed.get(cid, True) for cid in ids):
                break
            counts[name] += 1
        else:
            if tier in ("gem", "near"):
                counts["below_conservative"] += 1
            if tier == "gem":
                counts["buy_zone"] += 1
    return counts


def hard_passes(result: ScreenResult) -> dict[str, bool]:
    """``{criterion: passed}`` with the criteria in score mode counted as passed."""
    return {c.id: c.passed or c.mode != "hard" for c in result.criteria}


# ------------------------------------------------------------------- universe and caution


def caution_flag(sic: int | None, country: str, p: ScreenParams) -> bool:
    """Weak-moat industries (apparel, footwear) and filers based in a listed country."""
    listed = {c.upper() for c in p.caution_countries}
    return in_ranges(sic, p.caution_sic) or country.strip().upper() in listed


@dataclass(frozen=True)
class FloorCheck:
    passed: bool
    failed: tuple[str, ...] = ()
    excluded: bool = False  # by industry: no grace period


def floors(
    facts: Facts | None,
    price: float | None,
    market_value: float | None,
    turnover: float | None,
    sic: int | None,
    p: UniverseParams,
) -> FloorCheck:
    """The ``us-wide`` floors. Price floors are judged only when there is a price."""
    if in_ranges(sic, p.exclude_sic):
        return FloorCheck(False, ("industry",), excluded=True)
    failed = []
    if facts is None or facts.revenue is None or facts.revenue < p.revenue_floor:
        failed.append("revenue")
    if facts is None or facts.fiscal_years < p.min_fiscal_years:
        failed.append("fiscal years")
    if price is not None:
        if price < p.price_floor:
            failed.append("price")
        if market_value is not None and market_value < p.market_value_floor:
            failed.append("market value")
        if turnover is not None and turnover < p.turnover_floor:
            failed.append("turnover")
    return FloorCheck(not failed, tuple(failed))


def membership(
    check: FloorCheck, was_member: bool, below_since: date | None, today: date, grace_days: int
) -> tuple[bool, date | None]:
    """(in the universe, the day it fell under a floor). A member that falls under a floor
    stays for 52 weeks: a crash must not push a company out of its own crash screen."""
    if check.passed:
        return True, None
    if check.excluded or not was_member:
        return False, None
    since = below_since or today
    return (today - since).days < grace_days, since


# ------------------------------------------------------------------------- one company


@dataclass(frozen=True)
class Evaluation:
    """One company on one day: what the snapshot stores."""

    day: date
    facts: Facts | None
    tech: Technicals | None
    inputs: ScreenInputs
    result: ScreenResult
    market_value: float | None
    pe: float | None
    forward_pe: float | None
    implied_growth: float | None
    unusual_move: bool


def revenue_known_on(
    fund: Fundamentals, day: date | None, splits: Sequence[Split], p: ContrarianParams
) -> float | None:
    """Revenue of the last 12 months as it was known on ``day`` (point in time)."""
    if day is None:
        return None
    return company_facts(fund.asof(day, max_years=12), splits, p.valuation).revenue


def evaluate(
    day: date,
    fund: Fundamentals | None,
    series: BarSeries | None,
    splits: Sequence[Split],
    valuation: Valuation | None,
    p: ContrarianParams,
    *,
    caution: bool = False,
    distress: Sequence[str] = (),
    price: float | None = None,
    known: date | None = None,
) -> Evaluation:
    """Screen one company with what was known on ``day``: filings filed by then and bars up to
    then. ``series`` is split-adjusted; ``price`` replaces its last close (a typed price with
    no bar history). ``known`` (default ``day``) is the day whose filings count: a live run
    screens the last session's prices with everything filed since."""
    s, t = p.screen, p.timing
    cut = series.upto(day) if series is not None else None
    tech = (
        technicals(cut, t, None, s.high_sessions, s.high_min_sessions, p.universe.turnover_sessions)
        if cut is not None and len(cut)
        else None
    )
    if price is None and tech is not None:
        price = tech.close
    seen = known or day
    facts = company_facts(fund.asof(seen, max_years=12), splits, p.valuation) if fund else None
    at_high = at_old = None
    if fund is not None and tech is not None:
        at_high = revenue_known_on(fund, tech.high_day, splits, p)
        at_old = revenue_known_on(fund, tech.old_price_day, splits, p)
    v = valuation
    market_value = price * facts.shares if price and facts and facts.shares else None
    revenue = facts.revenue if facts else None
    if fund is not None and facts is not None:
        # C12's second half: a thesis-break rule that needs no position (debt far above
        # EBITDA, revenue far below a year ago) is distress for any company
        year_ago = revenue_known_on(fund, seen - timedelta(days=365), splits, p)
        firing = fundamental_breaks(facts.net_debt, facts.ebitda, revenue, year_ago, p.lifecycle)
        distress = (*distress, *(f"{b.rule}: {b.text}" for b in firing))
    inputs = ScreenInputs(
        price=price,
        drawdown=tech.drawdown if tech else None,
        revenue=revenue,
        revenue_at_high=at_high,
        growth_3y=facts.growth_3y if facts else None,
        fcf=facts.fcf if facts else None,
        operating_cash_flow=facts.operating_cash_flow if facts else None,
        operating_cash_flow_then=facts.operating_cash_flow_then if facts else None,
        fcf_positive_years=facts.fcf_positive_years if facts else 0,
        net_debt=facts.net_debt if facts else None,
        ebitda=facts.ebitda if facts else None,
        cash_and_investments=facts.cash_and_investments if facts else None,
        total_debt=facts.total_debt if facts else None,
        total_debt_then=facts.total_debt_then if facts else None,
        eps_base=v.eps_base if v else None,
        years_back=tech.years_back if tech else None,
        revenue_multiple=revenue / at_old if revenue and at_old and at_old > 0 else None,
        cash_conversion=facts.cash_conversion if facts else None,
        valued=bool(v and v.valued),
        distress=tuple(distress),
        roic=facts.roic if facts else None,
        fair_cons=v.fair_cons if v else None,
        buy_price=v.buy_price if v else None,
        market_value=market_value,
        timing_ok=bool(tech and tech.timing_ok),
        peak_margins=bool(v and "peak_margins" in v.flags),
        dilution=bool(v and "dilution" in v.flags),
        caution=caution,
    )
    return Evaluation(
        day=day,
        facts=facts,
        tech=tech,
        inputs=inputs,
        result=screen(inputs, s),
        market_value=market_value,
        pe=price_to_earnings(v, price) if v else None,
        forward_pe=forward_pe(v, price, p.valuation) if v else None,
        implied_growth=implied_growth(v, price, p.valuation) if v else None,
        unusual_move=unusual_move(tech, s.unusual_move),
    )


def old_price_text(tech: Technicals | None, multiple: float | None) -> str:
    """ "Back to its March 2019 price · revenue 2.4x" (with a real multiplication sign), or the
    start-of-data form."""
    if tech is None or tech.old_price_day is None:
        return ""
    month = f"{MONTH_NAMES[tech.old_price_day.month - 1]} {tech.old_price_day.year}"
    if tech.since_start:
        text = f"Under every price since {month} (start of data)"
        return text + (f" · revenue at least {multiple:.1f}{TIMES}" if multiple else "")
    return f"Back to its {month} price" + (f" · revenue {multiple:.1f}{TIMES}" if multiple else "")
