"""What the filings say about one company on one day: last-12-months values, one-offs, the
parts of normalized earnings, shares, growth and the balance sheet.

Pure: the input is a point-in-time :class:`FundamentalsView` (only filings made on or before
its day) and the split events; the output is one frozen :class:`Facts`. The valuation, the
P/E band, the screen and (later) the thesis-break rules all read the same object.

Last 12 months: ``X_ttm = X_last_FY + X_YTD_this_year - X_YTD_same_span_last_year``. Right
after a 10-K it is the fiscal year. Without the pair of year-to-date values it stays the fiscal
year, and ``annual_only`` is set once a 10-Q would be due.

Shares and splits: a share count from a filing made before a split's ex-date is multiplied by
the split ratio; a filing made on or after it already reports the new count (US GAAP restates
share counts for a split that happens before the report is issued).
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from statistics import median
from typing import Any

from homehub_trading.contrarian.params import ValuationParams
from homehub_trading.data.bars import Split, split_factor
from homehub_trading.data.fundamentals import (
    ONE_OFF_CHARGES,
    ONE_OFF_GAINS,
    Balance,
    Family,
    Filing,
    FiscalYear,
    FundamentalsView,
    Interim,
    family_values,
)

FLOWS = (
    "revenue",
    "net_income",
    "operating_income",
    "operating_cash_flow",
    "capex",
    "depreciation",
    "pretax_income",
    "tax_expense",
    "discontinued",
)
YEAR_TOLERANCE = 60  # days a fiscal year end may sit from "n years before the newest one"
SPAN_TOLERANCE = 10  # days two year-to-date spans may differ by (52/53-week calendars)


@dataclass(frozen=True)
class OneOff:
    """One family of one-off items over the last 12 months."""

    family: str
    kind: str  # "gain" or "charge"
    amount: float  # positive
    years: int  # fiscal years, of the last five, in which the family showed up
    rare: bool  # a charge is added back in the base case only when it is rare


@dataclass(frozen=True)
class Facts:
    """Everything the rules read from the filings, as known on ``asof``. ``None`` = unknown."""

    asof: date
    fiscal_years: int = 0
    fiscal_year_end: date | None = None
    period_end: date | None = None  # the newest period inside the last-12-months values
    filing: Filing | None = None  # the newest annual or quarterly report
    annual_only: bool = False
    annual_fields: tuple[str, ...] = ()  # flows that had no year-to-date pair
    # last 12 months
    revenue: float | None = None
    net_income: float | None = None
    operating_income: float | None = None
    operating_cash_flow: float | None = None
    capex: float | None = None
    depreciation: float | None = None
    pretax_income: float | None = None
    tax_expense: float | None = None
    discontinued: float | None = None
    gains: float = 0.0  # G: one-off gains, before tax
    charges_rare: float = 0.0  # H_rare
    charges_recurring: float = 0.0
    one_offs: tuple[OneOff, ...] = ()
    # history
    tax_rate_median: float | None = None
    margin_median: float | None = None  # m5: median base earnings / revenue
    margin_years: int = 0
    cash_conversion: float | None = None  # CC3; None = the check does not apply
    growth_2y: float | None = None
    growth_3y: float | None = None
    growth_5y: float | None = None
    fcf_positive_years: int = 0
    fcf_years: int = 0
    operating_cash_flow_then: float | None = None  # fiscal year 3 years back
    # shares
    shares: float | None = None  # S
    shares_split_factor: float = 1.0  # what S was multiplied by for splits after its filing
    dilution: float | None = None  # 3-year growth rate of S a year (can be negative)
    # balance sheet
    total_debt: float | None = None
    total_debt_then: float | None = None  # two years before
    cash: float | None = None
    cash_and_investments: float | None = None
    equity: float | None = None
    missing: tuple[str, ...] = ()

    @property
    def fcf(self) -> float | None:
        if self.operating_cash_flow is None:
            return None
        return self.operating_cash_flow - (self.capex or 0.0)

    @property
    def ebitda(self) -> float | None:
        if self.operating_income is None:
            return None
        return self.operating_income + (self.depreciation or 0.0)

    @property
    def net_debt(self) -> float | None:
        if self.total_debt is None:
            return None
        return self.total_debt - (self.cash_and_investments or 0.0)

    @property
    def roic(self) -> float | None:
        """EBIT x (1 - 21 %) / (debt + equity - cash): sleeve B's formula on the last 12 months.

        Invested capital at or under zero with a positive EBIT counts as 1.0, as there.
        """
        if self.operating_income is None or self.equity is None:
            return None
        invested = (self.total_debt or 0.0) + self.equity - (self.cash or 0.0)
        if invested > 0:
            return self.operating_income * (1 - 0.21) / invested
        return 1.0 if self.operating_income > 0 else None


def cagr(first: float | None, last: float | None, years: float) -> float | None:
    if first is None or last is None or first <= 0 or last <= 0 or years <= 0:
        return None
    return float((last / first) ** (1.0 / years) - 1.0)


def year_back(years: Sequence[FiscalYear], n: int) -> FiscalYear | None:
    """The fiscal year that ended ``n`` years (give or take two months) before the newest."""
    if not years:
        return None
    target = years[-1].end - timedelta(days=round(365.25 * n))
    near = [y for y in years[:-1] if abs((y.end - target).days) <= YEAR_TOLERANCE]
    return min(near, key=lambda y: abs((y.end - target).days)) if near else None


def ytd_pair(view: FundamentalsView) -> tuple[Interim, Interim] | None:
    """The newest year-to-date period after the last fiscal year, and its span a year before."""
    fy = view.latest
    if fy is None:
        return None
    current = [
        q
        for q in view.interims
        if q.end > fy.end and abs((q.start - fy.end).days - 1) <= SPAN_TOLERANCE
    ]
    for now in sorted(current, key=lambda q: q.end, reverse=True):
        length = (now.end - now.start).days
        want = now.end - timedelta(days=365)
        before = [
            q
            for q in view.interims
            if q.end <= fy.end
            and abs((q.end - want).days) <= SPAN_TOLERANCE
            and abs((q.end - q.start).days - length) <= SPAN_TOLERANCE
        ]
        if before:
            return now, min(before, key=lambda q: abs((q.end - want).days))
    return None


def _families(period: FiscalYear, families: tuple[Family, ...]) -> dict[str, float]:
    return family_values(dict(period.one_offs), families)


def _related(family: Family, families: tuple[Family, ...]) -> set[str]:
    """The family and the ones it overlaps with (a combined tag and its parts)."""
    return {family.name, *family.covers, *(f.name for f in families if family.name in f.covers)}


def _split_signs(period: FiscalYear) -> tuple[dict[str, float], dict[str, float]]:
    """(gains, charges) of one period, both positive: a negative gain tag is a charge and a
    negative charge tag (a reversal) is a gain."""
    gains: dict[str, float] = {}
    charges: dict[str, float] = {}
    for name, value in _families(period, ONE_OFF_GAINS).items():
        (gains if value > 0 else charges)[name] = abs(value)
    for name, value in _families(period, ONE_OFF_CHARGES).items():
        (charges if value > 0 else gains)[name] = abs(value)
    return gains, charges


def _one_offs(
    view: FundamentalsView, pair: tuple[Interim, Interim] | None, p: ValuationParams
) -> tuple[OneOff, ...]:
    """The one-off families of the last 12 months, each marked rare or recurring."""
    fy = view.latest
    if fy is None:
        return ()
    periods: list[tuple[FiscalYear, float]] = [(fy, 1.0)]
    if pair is not None:
        periods += [(pair[0], 1.0), (pair[1], -1.0)]
    totals: dict[str, float] = {}  # family -> signed amount as tagged
    seen_sign: dict[str, set[bool]] = {}  # the signs a family really had in the 12 months
    for period, sign in periods:
        for families in (ONE_OFF_GAINS, ONE_OFF_CHARGES):
            for name, value in _families(period, families).items():
                totals[name] = totals.get(name, 0.0) + sign * value
                if sign > 0:
                    seen_sign.setdefault(name, set()).add(value > 0)
    # A sum that changes sign only because last year's span was taken out (the 10-K and the
    # 10-Q tagged the item differently) is noise, not a reversal: it counts as nothing.
    totals = {n: v for n, v in totals.items() if (v > 0) in seen_sign.get(n, set())}
    window = view.years[-p.rare_window :]
    signed = [_split_signs(y) for y in window]
    out = []
    for families, positive_is in ((ONE_OFF_GAINS, "gain"), (ONE_OFF_CHARGES, "charge")):
        for fam in families:
            amount = totals.get(fam.name, 0.0)
            if not amount:
                continue
            kind = positive_is if amount > 0 else ("charge" if positive_is == "gain" else "gain")
            names = _related(fam, families)
            seen = sum(
                1
                for gains, charges in signed
                if names & (charges if kind == "charge" else gains).keys()
            )
            out.append(OneOff(fam.name, kind, abs(amount), seen, seen <= p.rare_years))
    return tuple(out)


def rare_charges(view: FundamentalsView, p: ValuationParams) -> frozenset[str]:
    """The charge families that are one-offs in any of the last fiscal years: non-zero in at
    most ``rare_years`` of the last ``rare_window`` (a combined tag and its parts count as one
    habit). A rare charge from two years ago is taken out of that year's margin (m5) even when
    the last 12 months have none."""
    signed = [_split_signs(y)[1] for y in view.years[-p.rare_window :]]
    rare: set[str] = set()
    for name in {n for charges in signed for n in charges}:
        group = next(g for g in (ONE_OFF_CHARGES, ONE_OFF_GAINS) if name in {f.name for f in g})
        names = _related(next(f for f in group if f.name == name), group)
        if sum(1 for charges in signed if names & charges.keys()) <= p.rare_years:
            rare.add(name)
    return frozenset(rare)


def ttm_earnings(
    net_income: float,
    discontinued: float | None,
    pretax_income: float | None,
    tax_expense: float | None,
    tax_rate_median: float | None,
    gains: float,
    charges_rare: float,
    p: ValuationParams,
) -> tuple[float, float, bool]:
    """(conservative, base, tax normalized) last-12-months earnings: one-offs and tax.

    Tax: with a positive pre-tax income and an effective rate outside 10-40 %, net income is
    replaced by ``pre-tax x (1 - t_norm)``, ``t_norm`` = the 5-year median rate clamped to
    15-30 %. Pre-tax income is from continuing operations, so discontinued operations are then
    not taken out a second time. One-off gains always come out; rare charges go back in only in
    the base case.
    """
    earned = net_income - (discontinued or 0.0)
    normalized = False
    if pretax_income is not None and tax_expense is not None and pretax_income > 0:
        low, high = p.tax_normal_range
        if not low <= tax_expense / pretax_income <= high:
            rate = p.tax_rate if tax_rate_median is None else tax_rate_median
            rate = min(max(rate, p.tax_norm_clamp[0]), p.tax_norm_clamp[1])
            earned = pretax_income * (1.0 - rate)
            normalized = True
    after_tax = 1.0 - p.tax_rate
    cons = earned - after_tax * gains
    return cons, cons + after_tax * charges_rare, normalized


def base_earnings(year: FiscalYear, rare: frozenset[str], tax_rate: float) -> float | None:
    """One fiscal year's earnings with one-off gains out and the rare charges added back."""
    if year.net_income is None:
        return None
    gains, charges = _split_signs(year)
    after_tax = 1.0 - tax_rate
    back = sum(v for name, v in charges.items() if name in rare)
    return (
        year.net_income
        - (year.discontinued or 0.0)
        - after_tax * sum(gains.values())
        + (after_tax * back)
    )


def _margin_median(
    view: FundamentalsView, rare: frozenset[str], p: ValuationParams
) -> tuple[float | None, int]:
    margins = []
    for y in view.years[-p.cycle_years :]:
        earned = base_earnings(y, rare, p.tax_rate)
        if earned is not None and y.revenue is not None and y.revenue > 0:
            margins.append(earned / y.revenue)
    if len(margins) < p.cycle_min_years:
        return None, len(margins)
    return float(median(margins)), len(margins)


def _cash_conversion(view: FundamentalsView, p: ValuationParams) -> float | None:
    """CC3: operating cash flow / (net income - after-tax one-off gains), last 3 fiscal years.

    ``None`` when a year is missing or the earnings sum is not positive (check not applicable).
    """
    years = view.years[-p.cash_years :]
    if len(years) < p.cash_years:
        return None
    cash = earned = 0.0
    for y in years:
        if y.operating_cash_flow is None or y.net_income is None:
            return None
        cash += y.operating_cash_flow
        earned += y.net_income - (1.0 - p.tax_rate) * sum(_split_signs(y)[0].values())
    return cash / earned if earned > 0 else None


def _tax_rate_median(view: FundamentalsView, p: ValuationParams) -> float | None:
    rates = [
        y.tax_expense / y.pretax_income
        for y in view.years[-p.cycle_years :]
        if y.tax_expense is not None and y.pretax_income is not None and y.pretax_income > 0
    ]
    return float(median(rates)) if rates else None


def _scaled(value: float | None, filed: date, splits: Sequence[Split], asof: date) -> float | None:
    """A share count on today's basis: times every split after its filing, up to ``asof``."""
    return None if value is None else value * split_factor(splits, filed, asof)


def _balance_at(balances: Sequence[Balance], end: date, tolerance: int = 0) -> Balance | None:
    near = [b for b in balances if abs((b.end - end).days) <= tolerance]
    return min(near, key=lambda b: abs((b.end - end).days)) if near else None


def _year_shares(year: FiscalYear, view: FundamentalsView, splits: Sequence[Split]) -> float | None:
    """S at one fiscal year end: the larger of diluted weighted and outstanding shares."""
    at = _balance_at(view.balances, year.end)
    counts = [
        _scaled(year.diluted_shares, year.filed, splits, view.asof),
        _scaled(at.shares, at.filed, splits, view.asof) if at is not None else None,
    ]
    known = [c for c in counts if c is not None and c > 0]
    return max(known) if known else None


def _shares_now(view: FundamentalsView, splits: Sequence[Split]) -> tuple[float | None, float]:
    """(S, the split factor inside it): the larger of the newest diluted weighted shares and
    the newest shares outstanding, each on today's basis."""
    periods: list[FiscalYear] = [*view.years, *view.interims]
    diluted = [x for x in periods if x.diluted_shares]
    newest = max(diluted, key=lambda x: (x.end, getattr(x, "start", date.min)), default=None)
    held = [b for b in view.balances if b.shares]
    counts: list[tuple[float, float]] = []  # (count on today's basis, factor)
    for value, filed in (
        (newest.diluted_shares if newest else None, newest.filed if newest else view.asof),
        (held[-1].shares if held else None, held[-1].filed if held else view.asof),
    ):
        if value is not None and value > 0:
            factor = split_factor(splits, filed, view.asof)
            counts.append((value * factor, factor))
    return max(counts) if counts else (None, 1.0)


def company_facts(view: FundamentalsView, splits: Sequence[Split], p: ValuationParams) -> Facts:
    """The facts of one company as known on ``view.asof``. Never raises: what cannot be worked
    out is ``None`` and, when a valuation needs it, named in ``missing``."""
    fy = view.latest
    if fy is None:
        return Facts(view.asof, missing=("no annual report",))
    pair = ytd_pair(view)
    ttm: dict[str, float | None] = {}
    annual: list[str] = []
    for name in FLOWS:
        value = getattr(fy, name)
        if pair is not None and value is not None:
            now, before = getattr(pair[0], name), getattr(pair[1], name)
            if now is not None and before is not None:
                value = value + now - before
            else:
                annual.append(name)
        ttm[name] = value
    one_offs = _one_offs(view, pair, p)
    rare = rare_charges(view, p) | {o.family for o in one_offs if o.kind == "charge" and o.rare}
    # (the second set: a family that shows up only in this year's quarters)
    margin, margin_years = _margin_median(view, rare, p)
    balance = view.balances[-1] if view.balances else None
    filled = view.balance  # items a 10-Q skipped come from the last balance that had them
    debt = filled.total_debt if filled else None
    cash = filled.cash if filled else None
    total = filled.cash_and_short_term if filled else None
    if total is None and cash is not None:
        total = cash + ((filled.short_term_investments if filled else None) or 0.0)
    then = (
        _balance_at(view.balances, balance.end - timedelta(days=730), YEAR_TOLERANCE)
        if balance
        else None
    )
    back2, back3, back5 = (year_back(view.years, n) for n in (2, 3, 5))
    recent = view.years[-5:]
    known_fcf = [y.fcf for y in recent if y.fcf is not None]
    shares_then = _year_shares(back3, view, splits) if back3 else None
    span3 = (fy.end - back3.end).days / 365.25 if back3 else 0.0
    shares, shares_factor = _shares_now(view, splits)
    missing = []
    if len(view.years) < p.min_fiscal_years:
        missing.append(f"fiscal years: {len(view.years)} of {p.min_fiscal_years}")
    if (view.asof - fy.end).days > p.max_fiscal_age_days:
        missing.append(f"annual report to {fy.end.isoformat()} is older than 550 days")
    missing += [
        label
        for label, value in (
            ("revenue", ttm["revenue"]),
            ("net income", ttm["net_income"]),
            ("shares", shares),
        )
        if value is None
    ]
    return Facts(
        asof=view.asof,
        fiscal_years=len(view.years),
        fiscal_year_end=fy.end,
        period_end=pair[0].end if pair else fy.end,
        filing=view.filings[-1] if view.filings else None,
        annual_only=pair is None and (view.asof - fy.end).days > p.interim_due_days,
        annual_fields=tuple(annual),
        gains=sum(o.amount for o in one_offs if o.kind == "gain"),
        charges_rare=sum(o.amount for o in one_offs if o.kind == "charge" and o.rare),
        charges_recurring=sum(o.amount for o in one_offs if o.kind == "charge" and not o.rare),
        one_offs=one_offs,
        tax_rate_median=_tax_rate_median(view, p),
        margin_median=margin,
        margin_years=margin_years,
        cash_conversion=_cash_conversion(view, p),
        growth_2y=cagr(back2.revenue, fy.revenue, (fy.end - back2.end).days / 365.25)
        if back2
        else None,
        growth_3y=cagr(back3.revenue, fy.revenue, span3) if back3 else None,
        growth_5y=cagr(back5.revenue, fy.revenue, (fy.end - back5.end).days / 365.25)
        if back5
        else None,
        fcf_positive_years=sum(1 for f in known_fcf if f > 0),
        fcf_years=len(known_fcf),
        operating_cash_flow_then=back3.operating_cash_flow if back3 else None,
        shares=shares,
        shares_split_factor=shares_factor,
        dilution=cagr(shares_then, _year_shares(fy, view, splits), span3),
        total_debt=debt,
        total_debt_then=then.total_debt if then else None,
        cash=cash,
        cash_and_investments=total,
        equity=filled.equity if filled else None,
        missing=tuple(missing),
        **ttm,
    )


def financial_history(
    view: FundamentalsView, facts: Facts, p: ValuationParams, years: int = 10
) -> dict[str, Any]:
    """The Business section's numbers: up to ten fiscal years and the last 12 months of
    revenue, normalized (base) earnings and free cash flow, and the balance sheet today."""
    rare = rare_charges(view, p) | {
        o.family for o in facts.one_offs if o.kind == "charge" and o.rare
    }
    rows = [
        {
            "end": y.end.isoformat(),
            "revenue": y.revenue,
            "earnings": base_earnings(y, rare, p.tax_rate),
            "fcf": y.fcf,
            "operating_cash_flow": y.operating_cash_flow,
        }
        for y in view.years[-years:]
    ]
    after_tax = 1.0 - p.tax_rate
    earned = (
        None
        if facts.net_income is None
        else facts.net_income
        - (facts.discontinued or 0.0)
        - after_tax * facts.gains
        + after_tax * facts.charges_rare
    )
    ebitda = facts.ebitda
    return {
        "years": rows,
        "ttm": {
            "end": facts.period_end.isoformat() if facts.period_end else None,
            "revenue": facts.revenue,
            "earnings": earned,
            "fcf": facts.fcf,
            "operating_cash_flow": facts.operating_cash_flow,
            "annual_only": facts.annual_only,
        },
        "balance": {
            "cash_and_investments": facts.cash_and_investments,
            "total_debt": facts.total_debt,
            "net_debt": facts.net_debt,
            "net_debt_to_ebitda": facts.net_debt / ebitda
            if facts.net_debt is not None and ebitda and ebitda > 0
            else None,
            "shares": facts.shares,
            "dilution": facts.dilution,
        },
    }
