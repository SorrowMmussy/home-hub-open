"""Made-up companies for the sleeve D tests: filings, quarters, one-offs and price paths.

Nothing here is real: names, numbers and prices are invented.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from typing import Any

import pytest

from homehub_trading.contrarian.params import ContrarianParams
from homehub_trading.data.bars import BarSeries, DailyBar
from homehub_trading.data.calendar import trading_days
from homehub_trading.data.fundamentals import Balance, Filing, FiscalYear, Fundamentals, Interim

PARAMS = ContrarianParams()
QUARTER_ENDS = ((3, 31), (6, 30), (9, 30))
QUARTER_FILED = ((5, 5), (8, 5), (11, 5))


@dataclass(frozen=True)
class Co:
    """A company with fiscal years ending 31 December, each filed on 20 February after.

    ``one_offs`` and ``net_income_extra`` are per fiscal year; ``quarters`` 10-Qs follow the
    last fiscal year (each also carries the same span of the year before).
    """

    symbol: str = "NWTL"
    cik: int = 4242
    first_year: int = 2016
    years: int = 10
    revenue0: float = 2_175.7e6  # grows to about 4,000 million in 2025 at 7 %
    growth: float = 0.07
    margin: float = 0.11  # net income / revenue
    ebit_margin: float = 0.16
    ocf_margin: float = 0.145
    capex_share: float = 0.035
    da_share: float = 0.03
    tax_rate: float = 0.21
    shares: float = 100e6
    share_growth: float = 0.0
    debt: float = 300e6
    debt_growth: float = 0.0
    cash: float = 500e6
    equity: float = 2_000e6
    one_offs: Mapping[int, Mapping[str, float]] = field(default_factory=dict)
    net_income_extra: Mapping[int, float] = field(default_factory=dict)
    quarters: int = 0
    quarter_growth: float | None = None  # revenue growth of the running year (default: growth)

    @property
    def last_year(self) -> int:
        return self.first_year + self.years - 1

    def revenue(self, year: int) -> float:
        return self.revenue0 * (1 + self.growth) ** (year - self.first_year)

    def flows(self, year: int, share: float = 1.0, revenue: float | None = None) -> dict[str, Any]:
        rev = (self.revenue(year) if revenue is None else revenue) * share
        net = rev * self.margin + self.net_income_extra.get(year, 0.0) * share
        pretax = net / (1 - self.tax_rate)
        return {
            "revenue": rev,
            "net_income": net,
            "operating_income": rev * self.ebit_margin,
            "operating_cash_flow": rev * self.ocf_margin,
            "capex": rev * self.capex_share,
            "depreciation": rev * self.da_share,
            "pretax_income": pretax,
            "tax_expense": pretax - net,
        }


def accession(year: int, n: int = 1, cik: int = 4242) -> str:
    return f"{cik:010d}-{year % 100:02d}-{n:06d}"


def build(co: Co) -> Fundamentals:
    f = Fundamentals(co.symbol, co.cik)
    for k in range(co.years):
        y = co.first_year + k
        end, filed = date(y, 12, 31), date(y + 1, 2, 20)
        shares = co.shares * (1 + co.share_growth) ** k
        f.year_versions.append(
            FiscalYear(
                end,
                filed,
                diluted_shares=shares,
                one_offs=tuple(sorted(co.one_offs.get(y, {}).items())),
                **co.flows(y),
            )
        )
        f.balance_versions.append(
            Balance(
                end,
                filed,
                total_debt=co.debt * (1 + co.debt_growth) ** k,
                equity=co.equity,
                cash=co.cash,
                shares=shares,
            )
        )
        f.filings.append(Filing(filed, end, accession(y + 1, 1, co.cik), "10-K"))
    y = co.last_year + 1
    running = co.revenue(co.last_year) * (
        1 + (co.growth if co.quarter_growth is None else co.quarter_growth)
    )
    last = f.balance_versions[-1]
    for q in range(co.quarters):
        (em, ed), (fm, fd) = QUARTER_ENDS[q], QUARTER_FILED[q]
        end, filed, share = date(y, em, ed), date(y, fm, fd), (q + 1) / 4
        shares = co.shares * (1 + co.share_growth) ** (co.years - 1)
        f.interim_versions.append(
            Interim(
                end,
                filed,
                start=date(y, 1, 1),
                diluted_shares=shares,
                **co.flows(y, share, running),
            )
        )
        f.interim_versions.append(
            Interim(
                date(y - 1, em, ed),
                filed,
                start=date(y - 1, 1, 1),
                diluted_shares=shares,
                **co.flows(y - 1, share),
            )
        )
        f.balance_versions.append(replace(last, end=end, filed=filed))
        f.filings.append(Filing(filed, end, accession(y, q + 2, co.cik), "10-Q"))
    return f


def cut_after(f: Fundamentals, day: date) -> Fundamentals:
    """The same company with every filing made after ``day`` removed."""
    return Fundamentals(
        f.symbol,
        f.cik,
        [y for y in f.year_versions if y.filed <= day],
        [b for b in f.balance_versions if b.filed <= day],
        [q for q in f.interim_versions if q.filed <= day],
        [x for x in f.filings if x.filed <= day],
    )


def days_until(end: date, n: int) -> list[date]:
    """The ``n`` trading days that end on (or just before) ``end``."""
    days = trading_days(end - timedelta(days=int(n * 1.5) + 30), end)
    assert len(days) >= n
    return days[-n:]


def bars(
    closes: Sequence[float],
    end: date = date(2026, 11, 20),
    volumes: Sequence[float] | None = None,
    spread: float = 0.004,
) -> list[DailyBar]:
    """Daily bars ending on ``end``: open = the close before, high/low a little outside."""
    out = []
    prev = closes[0]
    for k, (d, c) in enumerate(zip(days_until(end, len(closes)), closes, strict=True)):
        v = volumes[k] if volumes is not None else 1_000_000.0
        out.append(
            DailyBar(d, prev, max(prev, c) * (1 + spread), min(prev, c) * (1 - spread), c, v)
        )
        prev = c
    return out


def series(closes: Sequence[float], end: date = date(2026, 11, 20), **kw: object) -> BarSeries:
    return BarSeries("TEST", bars(closes, end, **kw))  # type: ignore[arg-type]


def path(*legs: tuple[int, float]) -> list[float]:
    """Closes built from legs ``(sessions, end price)``, each a straight geometric move from
    where the leg before ended. The first leg's sessions are flat at its price."""
    n0, price = legs[0]
    out = [price] * n0
    for n, target in legs[1:]:
        step = (target / price) ** (1 / n)
        out += [price * step ** (k + 1) for k in range(n)]
        price = target
    return out


def near(*values: float, rel: float | None = None, abs: float | None = None) -> Any:
    """``pytest.approx`` of a tuple, so that ``(a, b) == near(1.0, 2.0)`` reads and type-checks."""
    return pytest.approx(values, rel=rel, abs=abs)
