"""Point-in-time company fundamentals (from SEC EDGAR companyfacts, see :mod:`.edgar`).

Point in time = an engine deciding on day D only sees numbers whose filing date is on or before
D. A restated number becomes visible on the date of the filing that restated it; until then the
originally filed number is used. Amounts are in the filer's reporting currency (USD for S&P 500).

Sleeve D (contrarian) reads more than the annual flows: year-to-date flows from 10-Q filings
(:class:`Interim`, for last-12-months values), tax, discontinued operations, diluted shares and
the one-off tags of :data:`ONE_OFF_GAINS` / :data:`ONE_OFF_CHARGES`. All of it is additive: the
fields sleeves B and C-alt read are unchanged.
"""

from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from datetime import date
from typing import Any


@dataclass(frozen=True)
class Family:
    """One-off tags that describe the same thing, so that nothing is counted twice.

    Per filing the first of ``tags`` with a non-zero value wins; when none has one, the sum of
    ``parts`` is used. A family with a value switches off the families named in ``covers``.
    """

    name: str
    tags: tuple[str, ...]
    parts: tuple[str, ...] = ()
    covers: tuple[str, ...] = ()


# One-off gains: a positive value is a gain, a negative one counts as a charge.
ONE_OFF_GAINS: tuple[Family, ...] = (
    Family(
        "disposals",
        (
            "GainLossOnSaleOfBusiness",
            "GainLossOnDispositionOfAssets1",
            "GainLossOnSaleOfPropertyPlantEquipment",
        ),
    ),
    Family("deconsolidation", ("DeconsolidationGainOrLossAmount",)),
    Family("investments", ("GainLossOnInvestments", "EquitySecuritiesFvNiGainLoss")),
    Family("debt_extinguishment", ("GainsLossesOnExtinguishmentOfDebt",)),
    Family("litigation_gain", ("GainLossRelatedToLitigationSettlement",)),
    Family("bargain_purchase", ("BusinessCombinationBargainPurchaseGainRecognizedAmount",)),
)
# One-off charges, reported as a positive expense.
ONE_OFF_CHARGES: tuple[Family, ...] = (
    Family(
        "restructuring_and_impairment",
        ("RestructuringCostsAndAssetImpairmentCharges",),
        covers=("restructuring", "impairment"),
    ),
    Family("restructuring", ("RestructuringCharges",)),
    Family(
        "impairment",
        ("AssetImpairmentCharges",),
        parts=(
            "GoodwillImpairmentLoss",
            "ImpairmentOfIntangibleAssetsExcludingGoodwill",
            "ImpairmentOfLongLivedAssetsHeldForUse",
        ),
    ),
    Family("acquisition_costs", ("BusinessCombinationAcquisitionRelatedCosts",)),
    Family("litigation", ("LitigationSettlementExpense",)),
)
ONE_OFF_TAGS: tuple[str, ...] = tuple(
    tag for fam in (*ONE_OFF_GAINS, *ONE_OFF_CHARGES) for tag in (*fam.tags, *fam.parts)
)


def family_values(one_offs: Mapping[str, float], families: tuple[Family, ...]) -> dict[str, float]:
    """Family name -> amount for one period's one-off tags (families without a value left out)."""
    out: dict[str, float] = {}
    covered: set[str] = set()
    for fam in families:
        if fam.name in covered:
            continue
        value = next((one_offs[t] for t in fam.tags if one_offs.get(t)), 0.0)
        if not value:
            value = sum(one_offs.get(t, 0.0) for t in fam.parts)
        if value:
            out[fam.name] = value
            covered.update(fam.covers)
    return out


@dataclass(frozen=True)
class FiscalYear:
    """One fiscal year's flows (10-K, ~12-month duration). ``None`` = not reported/not found."""

    end: date  # fiscal period end
    filed: date  # date the value set used here was filed
    revenue: float | None = None
    net_income: float | None = None
    operating_income: float | None = None  # EBIT proxy
    operating_cash_flow: float | None = None
    capex: float | None = None  # positive number = cash spent
    depreciation: float | None = None  # D&A, for EBITDA
    pretax_income: float | None = None  # from continuing operations
    tax_expense: float | None = None
    discontinued: float | None = None  # discontinued operations after tax
    diluted_shares: float | None = None  # weighted average over the period
    one_offs: tuple[tuple[str, float], ...] = ()  # (tag, value) of the ONE_OFF_TAGS reported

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


@dataclass(frozen=True)
class Interim(FiscalYear):
    """Flows of a part of a fiscal year from a 10-Q: one quarter, or the year to date.

    Same fields as a fiscal year plus the period ``start``. A 10-Q also re-reports the same
    span of the year before, so both halves of a last-12-months sum come from here.
    """

    start: date = date.min


@dataclass(frozen=True)
class Balance:
    """Balance sheet at one period end (10-K or 10-Q)."""

    end: date
    filed: date
    total_debt: float | None = None
    equity: float | None = None
    cash: float | None = None
    shares: float | None = None  # common shares outstanding
    current_assets: float | None = None
    current_liabilities: float | None = None
    ppe_net: float | None = None
    short_term_investments: float | None = None
    cash_and_short_term: float | None = None  # the filer's own total of cash and investments


@dataclass(frozen=True, order=True)
class Filing:
    """A 10-K, 10-Q, 20-F or 40-F (or an amendment) that reported facts."""

    filed: date
    period_end: date  # the newest period end it reports
    accession: str
    form: str


@dataclass(frozen=True)
class FundamentalsView:
    """What was known about one company on ``asof``. ``years`` oldest first, one per fiscal year.

    ``interims`` (one per period, by end then start), ``balances`` (one per period end, as
    filed: no gaps filled) and ``filings`` (oldest first) are what sleeve D adds.
    """

    symbol: str
    asof: date
    years: tuple[FiscalYear, ...]
    balance: Balance | None
    interims: tuple[Interim, ...] = ()
    balances: tuple[Balance, ...] = ()
    filings: tuple[Filing, ...] = ()

    @property
    def latest(self) -> FiscalYear | None:
        return self.years[-1] if self.years else None


@dataclass
class Fundamentals:
    """Every filed version of every fact of one company; :meth:`asof` gives the point-in-time view.

    ``year_versions`` / ``balance_versions`` hold one entry per (period end, filing date): a
    later filing for the same period end is a restatement.
    """

    symbol: str
    cik: int
    year_versions: list[FiscalYear] = field(default_factory=list)
    balance_versions: list[Balance] = field(default_factory=list)
    interim_versions: list[Interim] = field(default_factory=list)
    filings: list[Filing] = field(default_factory=list)

    def asof(self, day: date, max_years: int = 8) -> FundamentalsView:
        years: dict[date, FiscalYear] = {}
        for fy in sorted(self.year_versions, key=lambda y: (y.end, y.filed)):
            if fy.filed <= day:
                years[fy.end] = fy  # the latest filing on or before ``day`` wins
        known = [
            b
            for b in sorted(self.balance_versions, key=lambda b: (b.end, b.filed))
            if b.filed <= day
        ]
        balance = _fill_gaps(known) if known else None
        chosen = [years[d] for d in sorted(years)][-max_years:]
        interims: dict[tuple[date, date], Interim] = {}
        for q in sorted(self.interim_versions, key=lambda q: (q.end, q.start, q.filed)):
            if q.filed <= day:
                interims[(q.end, q.start)] = q
        return FundamentalsView(
            self.symbol,
            day,
            tuple(chosen),
            balance,
            interims=tuple(interims[k] for k in sorted(interims)),
            balances=tuple({b.end: b for b in known}.values()),
            filings=tuple(f for f in sorted(self.filings) if f.filed <= day),
        )

    def filed_days(self) -> list[date]:
        """Every day on which a filing added or changed a fact, oldest first."""
        days = {y.filed for y in self.year_versions}
        days |= {b.filed for b in self.balance_versions}
        days |= {q.filed for q in self.interim_versions}
        return sorted(days)

    def to_json(self) -> dict[str, Any]:
        """A plain JSON object (dates as ISO text); :meth:`from_json` reads it back."""

        def rows(items: list[Any]) -> list[dict[str, Any]]:
            return [
                {k: v.isoformat() if isinstance(v, date) else v for k, v in asdict(x).items()}
                for x in items
            ]

        return {
            "symbol": self.symbol,
            "cik": self.cik,
            "years": rows(self.year_versions),
            "balances": rows(self.balance_versions),
            "interims": rows(self.interim_versions),
            "filings": rows(self.filings),
        }

    @classmethod
    def from_json(cls, data: Mapping[str, Any]) -> "Fundamentals":
        def read[T](kind: type[T], items: list[dict[str, Any]], dates: tuple[str, ...]) -> list[T]:
            out = []
            for item in items:
                values = dict(item)
                for name in dates:
                    values[name] = date.fromisoformat(values[name])
                if "one_offs" in values:
                    values["one_offs"] = tuple((str(t), float(v)) for t, v in values["one_offs"])
                out.append(kind(**values))
            return out

        return cls(
            str(data["symbol"]),
            int(data["cik"]),
            read(FiscalYear, data.get("years", []), ("end", "filed")),
            read(Balance, data.get("balances", []), ("end", "filed")),
            read(Interim, data.get("interims", []), ("end", "filed", "start")),
            read(Filing, data.get("filings", []), ("filed", "period_end")),
        )


FILL_DAYS = 400  # a missing balance item may come from a balance at most this much older


def _fill_gaps(known: list[Balance]) -> Balance:
    """The latest balance, with items it did not report taken from the latest earlier one that
    did (a 10-Q often skips tags its 10-K had). Only filings already known are used."""
    latest = known[-1]
    values = {}
    for name in (
        "total_debt",
        "equity",
        "cash",
        "shares",
        "current_assets",
        "current_liabilities",
        "ppe_net",
        "short_term_investments",
        "cash_and_short_term",
    ):
        value = getattr(latest, name)
        if value is None:
            for b in reversed(known[:-1]):
                if (latest.end - b.end).days > FILL_DAYS:
                    break
                if getattr(b, name) is not None:
                    value = getattr(b, name)
                    break
        values[name] = value
    return Balance(latest.end, latest.filed, **values)
