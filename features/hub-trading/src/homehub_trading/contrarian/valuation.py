"""Fair values from the filings: normalized earnings, growth, exit multiples, the buy price and
the sell point.

Two steps, both pure:

1. :func:`build_inputs` collects every number the formulas use into one frozen
   :class:`ValuationInputs` (from :class:`~.facts.Facts`, the P/E band and the owner's
   overrides). Its canonical JSON is what a valuation version stores and hashes.
2. :func:`value` is plain arithmetic on those inputs. So a stored version can always be worked
   out again from its own inputs, and :func:`explain` shows each step with the numbers.

Amounts are in the filer's reporting currency until the last step: ``fx`` (units of the trading
currency per unit of the reporting currency) turns the per-share results into the currency the
share trades in. Fair values typed in by the owner are already in that currency.
"""

from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import date
from typing import Any

from homehub_trading.contrarian.band import BandResult, own_band
from homehub_trading.contrarian.facts import Facts, company_facts, ttm_earnings
from homehub_trading.contrarian.params import BandParams, ValuationParams, sha256
from homehub_trading.data.bars import DailyBar, Split
from homehub_trading.data.fundamentals import Fundamentals

OVERRIDE_FIELDS = (
    "guidance",
    "growth_base",
    "growth_cons",
    "eps_base",
    "eps_cons",
    "one_off",
    "pe_exit_base",
    "pe_exit_cons",
    "margin_of_safety",
    "fair_value_base",
    "fair_value_cons",
    "risk_discount",
    "adr_ratio",
    "caution",
)
TRIGGERS = ("initial", "filing", "override", "proposal", "manual", "split", "params", "data")
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


@dataclass(frozen=True)
class Override:
    """One owner input. ``value`` is a number, a switch, or for ``one_off`` an object
    ``{"label", "kind": "gain"|"charge", "amount", "period"}`` (a negative amount removes)."""

    field: str
    value: Any
    id: int = 0

    def __post_init__(self) -> None:
        if self.field not in OVERRIDE_FIELDS:
            raise ValueError(f"unknown override field {self.field!r}")


@dataclass(frozen=True)
class ValuationInputs:
    """Every number the formulas use. Money in the reporting currency, last 12 months."""

    revenue: float | None = None
    net_income: float | None = None
    discontinued: float | None = None
    pretax_income: float | None = None
    tax_expense: float | None = None
    tax_rate_median: float | None = None
    gains: float = 0.0  # G
    charges_rare: float = 0.0  # H_rare
    margin_median: float | None = None  # m5
    cash_conversion: float | None = None  # CC3; None = not applicable
    shares: float | None = None  # S, on today's basis
    shares_split_factor: float = 1.0
    dilution: float | None = None
    growth_2y: float | None = None
    growth_3y: float | None = None
    growth_5y: float | None = None
    band: tuple[float, float, float] | None = None  # p25, p50, p75
    band_points: int = 0
    caution: bool = False
    annual_only: bool = False
    missing: tuple[str, ...] = ()
    overrides: tuple[Override, ...] = ()
    # evidence for the reader: not read by the formulas
    period_end: str = ""
    fiscal_year_end: str = ""
    one_offs: tuple[Mapping[str, Any], ...] = ()

    def to_json(self) -> dict[str, Any]:
        data = asdict(self)
        data["band"] = list(self.band) if self.band else None
        data["missing"] = list(self.missing)
        data["overrides"] = [asdict(o) for o in self.overrides]
        data["one_offs"] = [dict(o) for o in self.one_offs]
        return data

    @classmethod
    def from_json(cls, data: Mapping[str, Any]) -> "ValuationInputs":
        values = dict(data)
        band = values.get("band")
        values["band"] = (float(band[0]), float(band[1]), float(band[2])) if band else None
        values["missing"] = tuple(values.get("missing", ()))
        values["overrides"] = tuple(Override(**o) for o in values.get("overrides", ()))
        values["one_offs"] = tuple(dict(o) for o in values.get("one_offs", ()))
        return cls(**values)

    def hash(self) -> str:
        return sha256(self.to_json())

    def override(self, name: str) -> Any:
        """The newest active override of a field, or ``None``."""
        found = [o.value for o in self.overrides if o.field == name]
        return found[-1] if found else None


@dataclass(frozen=True)
class Valuation:
    """One valuation. ``status``: ``valued`` (the model's), ``manual`` (the model has no value
    but the owner typed fair values) or ``not_valued`` (``reason``: ``losses`` or ``data``)."""

    status: str
    reason: str = ""
    missing: tuple[str, ...] = ()
    e_cons_ttm: float | None = None
    e_base_ttm: float | None = None
    e_cycle: float | None = None
    q: float | None = None
    e_cons: float | None = None
    e_base: float | None = None
    dilution: float = 0.0
    eps_cons: float | None = None
    eps_base: float | None = None
    growth_hist: float | None = None
    growth_base: float | None = None
    growth_cons: float | None = None
    growth_base_ps: float | None = None  # g': per share, after dilution
    growth_cons_ps: float | None = None
    pe_base: float | None = None
    pe_cons: float | None = None
    model_fair_cons: float | None = None
    model_fair_base: float | None = None
    fair_cons: float | None = None
    fair_base: float | None = None
    mos: float | None = None
    buy_price: float | None = None
    risk_discount: float = 0.0
    sell_point: float | None = None
    near_target: float | None = None
    fx: float = 1.0
    flags: tuple[str, ...] = field(default=())

    @property
    def valued(self) -> bool:
        """The model itself has a value (what criterion C11 asks)."""
        return self.status == "valued"

    def to_json(self) -> dict[str, Any]:
        data = asdict(self)
        data["missing"], data["flags"] = list(self.missing), list(self.flags)
        return data


def clamp(value: float, low: float, high: float) -> float:
    return min(max(value, low), high)


def fair_value(eps: float, growth: float, pe: float, required: float, years: int) -> float:
    """``EPS x (1 + g)^n x PE / (1 + r)^n``: today's worth of the price expected in n years."""
    return float(eps * (1.0 + growth) ** years * pe / (1.0 + required) ** years)


def per_share_growth(growth: float, dilution: float) -> float:
    return (1.0 + growth) / (1.0 + dilution) - 1.0


def growth_rates(
    hist: float | None,
    guidance: float | None,
    p: ValuationParams,
    base: float | None = None,
    cons: float | None = None,
) -> tuple[float, float] | None:
    """(base, conservative) growth a year. ``base``/``cons`` are the owner's own
    rates and are taken as they are. ``None`` when there is nothing to go on."""
    if base is None:
        known = [g for g in (hist, None if guidance is None else p.guidance_factor * guidance)]
        usable = [g for g in known if g is not None]
        if not usable:
            return None
        base = clamp(min(usable), p.growth_floor, p.growth_cap)
    if cons is None:
        cons = clamp(p.cons_factor * base, p.growth_floor, p.growth_cap_cons) if base > 0 else base
    return base, cons


def exit_multiples(
    band: tuple[float, float, float] | None,
    growth_base: float,
    growth_cons: float,
    p: ValuationParams,
    base: float | None = None,
    cons: float | None = None,
) -> tuple[float, float]:
    """(base, conservative) P/E assumed in 5 years; ``base``/``cons`` = overrides."""
    start, slope = p.pe_growth_cap
    cap_base = start + slope * max(growth_base, 0.0)
    cap_cons = start + slope * max(growth_cons, 0.0)
    if band is not None:
        p25, p50, _ = band
        if base is None:
            base = min(clamp(p50, *p.pe_base), cap_base)
        if cons is None:
            cons = clamp(min(p25, p.pe_cons_haircut * base, cap_cons), *p.pe_cons)
    else:
        if base is None:
            base = min(p.pe_default[0], cap_base)
        if cons is None:
            cons = min(p.pe_default[1], cap_cons)
    return base, cons


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


def _one_off_overrides(i: ValuationInputs, kind: str) -> float:
    total = 0.0
    for o in i.overrides:
        if o.field == "one_off" and isinstance(o.value, Mapping) and o.value.get("kind") == kind:
            total += _number(o.value.get("amount")) or 0.0
    return total


def _not_valued(reason: str, missing: Sequence[str] = (), **known: Any) -> Valuation:
    return Valuation("not_valued", reason, tuple(missing), **known)


def _model(i: ValuationInputs, p: ValuationParams) -> Valuation:
    """The model's own valuation in the reporting currency: no fx, no typed fair values."""
    flags: list[str] = []
    if i.annual_only:
        flags.append("annual_only")
    if i.missing:
        return _not_valued("data", i.missing)
    if i.net_income is None or i.revenue is None or not i.shares:
        return _not_valued("data", ("revenue, net income or shares",))
    gains = max(0.0, i.gains + _one_off_overrides(i, "gain"))
    charges = max(0.0, i.charges_rare + _one_off_overrides(i, "charge"))
    e_cons_ttm, e_base_ttm, normalized = ttm_earnings(
        i.net_income,
        i.discontinued,
        i.pretax_income,
        i.tax_expense,
        i.tax_rate_median,
        gains,
        charges,
        p,
    )
    if normalized:
        flags.append("tax_normalized")
    if i.cash_conversion is None:
        q = 1.0
        flags.append("cash_check_na")
    elif i.cash_conversion >= p.cash_ok:
        q = 1.0
    else:
        q = max(p.cash_floor, i.cash_conversion)
        flags.append("earnings_not_backed_by_cash")
    cycle = i.revenue * i.margin_median if i.margin_median and i.margin_median > 0 else None
    if cycle is None:
        flags.append("no_cycle")
        e_cons, e_base = q * e_cons_ttm, e_base_ttm
    else:
        e_cons = q * min(e_cons_ttm, cycle)
        e_base = e_base_ttm
        top = p.peak_factor * cycle
        if e_base_ttm > top:
            e_base = top + p.peak_share * (e_base_ttm - top)
            flags.append("peak_margins")
    earnings: dict[str, Any] = {
        "e_cons_ttm": e_cons_ttm,
        "e_base_ttm": e_base_ttm,
        "e_cycle": cycle,
        "q": q,
    }
    eps_base_own, eps_cons_own = _number(i.override("eps_base")), _number(i.override("eps_cons"))
    if eps_base_own is None and e_base <= 0:
        return _not_valued("losses", e_cons=e_cons, e_base=e_base, **earnings)
    if eps_cons_own is None and e_cons <= 0:
        if cycle is None or e_base <= 0:
            return _not_valued("losses", e_cons=e_cons, e_base=e_base, **earnings)
        e_cons = q * min(e_base, cycle)
        flags.append("conservative_from_cycle")
    dilution = max(0.0, i.dilution or 0.0)
    if dilution > p.dilution_flag:
        flags.append("dilution")
    adr = _number(i.override("adr_ratio")) or 1.0
    eps_cons = eps_cons_own if eps_cons_own is not None else e_cons / i.shares * adr
    eps_base = eps_base_own if eps_base_own is not None else e_base / i.shares * adr
    if eps_cons <= 0 or eps_base <= 0:
        return _not_valued("losses", e_cons=e_cons, e_base=e_base, **earnings)

    history = [g for g in (i.growth_3y, i.growth_5y) if g is not None]
    hist = min(history) if history else i.growth_2y
    if not history and hist is not None:
        flags.append("short_history")
    rates = growth_rates(
        hist,
        _number(i.override("guidance")),
        p,
        _number(i.override("growth_base")),
        _number(i.override("growth_cons")),
    )
    if rates is None:
        return _not_valued("data", ("revenue growth",), e_cons=e_cons, e_base=e_base, **earnings)
    g_base, g_cons = rates
    if i.band is None:
        flags.append("no_own_history")
    pe_base, pe_cons = exit_multiples(
        i.band,
        g_base,
        g_cons,
        p,
        _number(i.override("pe_exit_base")),
        _number(i.override("pe_exit_cons")),
    )
    g_base_ps, g_cons_ps = per_share_growth(g_base, dilution), per_share_growth(g_cons, dilution)
    fair_base = fair_value(eps_base, g_base_ps, pe_base, p.required_return, p.horizon_years)
    fair_cons = fair_value(eps_cons, g_cons_ps, pe_cons, p.required_return, p.horizon_years)
    return Valuation(
        "valued",
        e_cons=e_cons,
        e_base=e_base,
        dilution=dilution,
        eps_cons=eps_cons,
        eps_base=eps_base,
        growth_hist=hist,
        growth_base=g_base,
        growth_cons=g_cons,
        growth_base_ps=g_base_ps,
        growth_cons_ps=g_cons_ps,
        pe_base=pe_base,
        pe_cons=pe_cons,
        model_fair_cons=min(fair_cons, fair_base),
        model_fair_base=fair_base,
        flags=tuple(flags),
        **earnings,
    )


def is_caution(i: ValuationInputs) -> bool:
    own = i.override("caution")
    return bool(own) if isinstance(own, bool) else i.caution


def value(i: ValuationInputs, p: ValuationParams, fx: float = 1.0) -> Valuation:
    """The valuation of one company: the model, then ``fx``, then the owner's fair values, the
    margin of safety and the risk discount."""
    model = _model(i, p)
    scaled: dict[str, Any] = {
        name: None if getattr(model, name) is None else getattr(model, name) * fx
        for name in ("eps_cons", "eps_base", "model_fair_cons", "model_fair_base")
    }
    flags = list(model.flags)
    caution = is_caution(i)
    if caution:
        flags.append("caution")
    own_base, own_cons = (
        _number(i.override("fair_value_base")),
        _number(i.override("fair_value_cons")),
    )
    fair_base = own_base if own_base is not None else scaled["model_fair_base"]
    fair_cons = own_cons if own_cons is not None else scaled["model_fair_cons"]
    if fair_base is not None and fair_cons is not None:
        fair_cons = min(fair_cons, fair_base)
    status, reason = model.status, model.reason
    if own_base is not None or own_cons is not None:
        flags.append("manual_fair_value")
        if not model.valued:
            status = "manual"
    mos = _number(i.override("margin_of_safety"))
    if mos is None or not 0 <= mos < 1:
        mos = p.mos_caution if caution else p.mos
    discount = clamp(_number(i.override("risk_discount")) or 0.0, 0.0, 0.99)
    sell = None if fair_base is None else fair_base * (1.0 - discount)
    out = asdict(model)
    out.update(scaled)
    out.update(
        status=status,
        reason=reason,
        missing=model.missing,
        fair_cons=fair_cons,
        fair_base=fair_base,
        mos=mos,
        buy_price=None if fair_cons is None else fair_cons * (1.0 - mos),
        risk_discount=discount,
        sell_point=sell,
        near_target=None if sell is None else p.near_target * sell,
        fx=fx,
        flags=tuple(sorted(set(flags))),
    )
    return Valuation(**out)


def price_to_earnings(v: Valuation, price: float | None) -> float | None:
    """Price / base EPS: the normalized P/E (criterion C8)."""
    return price / v.eps_base if price and v.eps_base and v.eps_base > 0 else None


def forward_pe(v: Valuation, price: float | None, p: ValuationParams) -> float | None:
    """The 5-year forward P/E: price / (base EPS grown for 5 years)."""
    if not price or not v.eps_base or v.eps_base <= 0 or v.growth_base_ps is None:
        return None
    return float(price / (v.eps_base * (1.0 + v.growth_base_ps) ** p.horizon_years))


def implied_growth(v: Valuation, price: float | None, p: ValuationParams) -> float | None:
    """The yearly earnings growth at which the base model calls today's price fair."""
    if not price or not v.eps_base or v.eps_base <= 0 or not v.pe_base:
        return None
    years = p.horizon_years
    ratio = price * (1.0 + p.required_return) ** years / (v.eps_base * v.pe_base)
    return float(ratio ** (1.0 / years) - 1.0)


def implied_sentence(growth: float | None, years: int = 5) -> str:
    if growth is None:
        return ""
    verb = "fall" if growth < 0 else "grow"
    return f"The price assumes earnings {verb} {abs(growth) * 100:.1f} % a year for {years} years."


def build_inputs(
    facts: Facts,
    band: BandResult,
    *,
    caution: bool = False,
    overrides: Sequence[Override] = (),
) -> ValuationInputs:
    """Collect the inputs of one valuation from the facts, the band and the active overrides."""
    return ValuationInputs(
        revenue=facts.revenue,
        net_income=facts.net_income,
        discontinued=facts.discontinued,
        pretax_income=facts.pretax_income,
        tax_expense=facts.tax_expense,
        tax_rate_median=facts.tax_rate_median,
        gains=facts.gains,
        charges_rare=facts.charges_rare,
        margin_median=facts.margin_median,
        cash_conversion=facts.cash_conversion,
        shares=facts.shares,
        shares_split_factor=facts.shares_split_factor,
        dilution=facts.dilution,
        growth_2y=facts.growth_2y,
        growth_3y=facts.growth_3y,
        growth_5y=facts.growth_5y,
        band=(band.p25, band.p50, band.p75)
        if band.p25 is not None and band.p50 is not None and band.p75 is not None
        else None,
        band_points=band.points,
        caution=caution,
        annual_only=facts.annual_only,
        missing=facts.missing,
        overrides=tuple(sorted(overrides, key=lambda o: o.id)),
        period_end=facts.period_end.isoformat() if facts.period_end else "",
        fiscal_year_end=facts.fiscal_year_end.isoformat() if facts.fiscal_year_end else "",
        one_offs=tuple(asdict(o) for o in facts.one_offs),
    )


@dataclass(frozen=True)
class Appraisal:
    """One company valued on one day, with everything that went into it."""

    facts: Facts
    band: BandResult
    inputs: ValuationInputs
    valuation: Valuation


def appraise(
    fund: Fundamentals,
    bars: Sequence[DailyBar],
    splits: Sequence[Split],
    day: date,
    vp: ValuationParams,
    bp: BandParams,
    *,
    as_traded: bool = True,
    caution: bool = False,
    overrides: Sequence[Override] = (),
    fx: float = 1.0,
) -> Appraisal:
    """Value a company with what was known on ``day``: filings filed by then, and prices up to
    the newest of those filings (the band's window). ``bars`` are as traded with ``splits``
    apart, or split-adjusted with ``as_traded=False``."""
    facts = company_facts(fund.asof(day, max_years=12), splits, vp)
    band = own_band(fund, bars, splits, vp, bp, asof=day, as_traded=as_traded)
    inputs = build_inputs(facts, band, caution=caution, overrides=overrides)
    return Appraisal(facts, band, inputs, value(inputs, vp, fx))


# ------------------------------------------------------------------------------- words


def day_text(day: date) -> str:
    return f"{day.day} {MONTHS[day.month - 1]} {day.year}"


def amount(value: float | None) -> str:
    """A plain number for the explain table: millions above a million, else 4 significant."""
    if value is None:
        return "-"
    if abs(value) >= 1e6:
        return f"{value / 1e6:,.1f}M"
    return f"{value:,.4g}" if abs(value) < 1000 else f"{value:,.1f}"


def pct(value: float | None) -> str:
    return "-" if value is None else f"{value * 100:.1f} %"


def money(value: float | None) -> str:
    return "-" if value is None else f"{value:,.2f}"


@dataclass(frozen=True)
class Row:
    """One line of "How is this worked out?": what, the formula with its numbers, the result."""

    label: str
    formula: str
    result: str


def explain(
    i: ValuationInputs, v: Valuation, p: ValuationParams, price: float | None = None
) -> list[Row]:
    """Every input by name, every intermediate result and the flags (the explain table)."""
    n = p.horizon_years
    discount = f"{1 + p.required_return:.2f}^{n}"
    after_tax = 1.0 - p.tax_rate
    band = "none" if i.band is None else " / ".join(f"{x:.1f}" for x in i.band)
    rows = [
        Row("Revenue (last 12 months)", "from the filings", amount(i.revenue)),
        Row("NI: net income", "from the filings", amount(i.net_income)),
        Row("Disc: discontinued operations", "after tax", amount(i.discontinued or 0.0)),
        Row("G: one-off gains", "before tax", amount(i.gains)),
        Row("H_rare: rare one-off charges", "before tax", amount(i.charges_rare)),
        Row("m5: median margin", f"last {p.cycle_years} fiscal years", pct(i.margin_median)),
        Row("CC3: cash conversion", f"last {p.cash_years} fiscal years", _ratio(i.cash_conversion)),
        Row("S: shares", "larger of diluted and outstanding", amount(i.shares)),
        Row(
            "Dilution a year",
            f"{p.dilution_years}-year share growth, never below 0",
            pct(v.dilution),
        ),
        Row("Revenue growth, 3 years", "a year", pct(i.growth_3y)),
        Row("Revenue growth, 5 years", "a year", pct(i.growth_5y)),
        Row("Guidance", "typed in by the owner", pct(_number(i.override("guidance")))),
        Row("Own P/E band (p25 / p50 / p75)", f"{i.band_points} months", band),
    ]
    for o in i.overrides:
        rows.append(Row(f"Override: {o.field}", f"id {o.id}", str(o.value)))
    if v.e_cons_ttm is None:
        rows.append(Row("Not valued", v.reason, ", ".join(v.missing) or "-"))
    else:
        rows += [
            Row(
                "E_cons_ttm",
                f"NI - Disc - {after_tax:.2f} x G",
                amount(v.e_cons_ttm),
            ),
            Row("E_base_ttm", f"E_cons_ttm + {after_tax:.2f} x H_rare", amount(v.e_base_ttm)),
            Row("E_cycle", "revenue x m5", amount(v.e_cycle)),
            Row(
                "q: cash factor",
                f"1 when CC3 >= {p.cash_ok}, else max({p.cash_floor}, CC3)",
                _ratio(v.q),
            ),
            Row(
                "E_c ; E_b",
                "q x min(E_cons_ttm, E_cycle) ; E_base_ttm",
                f"{amount(v.e_cons)} ; {amount(v.e_base)}",
            ),
        ]
    if v.eps_base is not None:
        rows += [
            Row("EPS_c ; EPS_b", "E / S", f"{amount(v.eps_cons)} ; {amount(v.eps_base)}"),
            Row(
                "g_b ; g_c",
                f"min(history, {p.guidance_factor} x guidance), clamped ; {p.cons_factor} x g_b",
                f"{pct(v.growth_base)} ; {pct(v.growth_cons)}",
            ),
            Row(
                "PE_b",
                f"min(clamp(p50, {p.pe_base[0]:g}, {p.pe_base[1]:g}), "
                f"{p.pe_growth_cap[0]:g} + {p.pe_growth_cap[1]:g} x g_b)",
                _ratio(v.pe_base),
            ),
            Row(
                "PE_c",
                f"clamp(min(p25, {p.pe_cons_haircut} x PE_b, "
                f"{p.pe_growth_cap[0]:g} + {p.pe_growth_cap[1]:g} x g_c), "
                f"{p.pe_cons[0]:g}, {p.pe_cons[1]:g})",
                _ratio(v.pe_cons),
            ),
            Row(
                "FV_c: conservative fair value",
                f"EPS_c x (1 + g'_c)^{n} x PE_c / {discount}",
                money(v.model_fair_cons),
            ),
            Row(
                "FV_b: base fair value",
                f"EPS_b x (1 + g'_b)^{n} x PE_b / {discount}",
                money(v.model_fair_base),
            ),
        ]
    if v.fair_cons is not None or v.fair_base is not None:
        rows += [
            Row("Buy price", f"conservative value x (1 - {pct(v.mos)})", money(v.buy_price)),
            Row(
                "Sell point",
                f"base value x (1 - {pct(v.risk_discount)})",
                money(v.sell_point),
            ),
            Row("Near target", f"{p.near_target:.2f} x sell point", money(v.near_target)),
        ]
    if price:
        rows += [
            Row(
                f"At a price of {money(price)}: P/E",
                "price / EPS_b",
                _ratio(price_to_earnings(v, price)),
            ),
            Row(
                "5-year forward P/E",
                f"price / (EPS_b x (1 + g'_b)^{p.horizon_years})",
                _ratio(forward_pe(v, price, p)),
            ),
            Row(
                "Implied growth a year", "what the price assumes", pct(implied_growth(v, price, p))
            ),
        ]
    rows.append(Row("Flags", "", ", ".join(v.flags) or "none"))
    return rows


def _ratio(value: float | None) -> str:
    return "-" if value is None else f"{value:.2f}"


def trigger_for(
    previous: Mapping[str, Any] | None,
    params_version: str,
    accession: str,
    cause: str | None = None,
) -> str:
    """Why a new version is written. ``previous`` = the current version's ``params_version`` and
    ``accession``; ``cause`` = what the caller knows happened (``split``, ``override``, ...).

    Without a cause: the first version is ``initial``; a newer filing is ``filing``; a changed
    setting is ``params``; anything else that moved an input (a deeper price history for the
    band, a corrected price, facts read again) is ``data``.
    """
    if previous is None:
        return "initial"
    if cause is not None:
        return cause
    if accession and accession != previous.get("accession"):
        return "filing"
    if params_version != previous.get("params_version"):
        return "params"
    return "data"


def reason_for(
    trigger: str,
    new: Valuation,
    old: Mapping[str, Any] | None,
    *,
    form: str = "",
    period_end: date | None = None,
    source: str = "",
) -> str:
    """One sentence, written by rule, saying what a version is and what it changed."""

    def moved(label: str, name: str, digits: int = 2) -> str:
        now = getattr(new, name)
        before = None if old is None else old.get(name)
        if now is None:
            return f"{label} not set"
        if before is None or round(before, digits) == round(now, digits):
            return f"{label} {now:,.{digits}f}"
        return f"{label} {before:,.{digits}f} → {now:,.{digits}f}"

    change = moved("EPS base", "eps_base")
    if old is not None and "→" not in change:
        change = moved("sell point", "sell_point")
    filing = f"{form or 'Filing'} to {day_text(period_end)}" if period_end else (form or "Filing")
    filing = f"{filing} ({source})" if source and trigger in ("initial", "filing") else filing
    if trigger == "initial":
        return f"First valuation, from the {filing}: {change}"
    if trigger == "filing":
        return f"{filing}: {change}"
    if trigger == "params":
        return f"Settings changed ({source}): {change}"
    if trigger == "split":
        return f"Split {source}: {change}"
    if trigger == "data":
        return f"Data updated (no new filing): {change}"
    return f"{trigger.capitalize()} {source}: {change}".replace("  ", " ")
