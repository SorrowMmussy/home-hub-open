"""The company's own P/E band: what the market paid for its earnings, month by month.

For each month end in the 10 years before the newest filing date:
``PE = price x shares / conservative last-12-months earnings``, with the price as traded that
day and shares and earnings as known that day (point in time). Points outside 3-60 are dropped.
With at least 36 points the band is the 25th, 50th and 75th percentile, to one decimal.

The window ends at the newest filing date, so the same filings give the same band until a new
one arrives. A provider that only has adjusted prices cannot give as-traded ones: the band then
starts after the last quarter in which the share count jumped (a likely split).

Pure: bars, filings and splits in, a :class:`BandResult` out.
"""

import bisect
import itertools
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from homehub_trading.contrarian.facts import Facts, company_facts, ttm_earnings
from homehub_trading.contrarian.params import BandParams, ValuationParams
from homehub_trading.data.bars import DailyBar, Split
from homehub_trading.data.fundamentals import Balance, Fundamentals


@dataclass(frozen=True)
class BandResult:
    """``p25``/``p50``/``p75`` are ``None`` when there are too few points (``no_own_history``)."""

    points: int = 0
    p25: float | None = None
    p50: float | None = None
    p75: float | None = None
    start: date | None = None  # the first month used
    end: date | None = None  # the newest filing date: where the window ends
    cut_after: date | None = None  # adjusted prices only: months up to here are left out

    @property
    def known(self) -> bool:
        return self.p50 is not None


def percentile(ordered: Sequence[float], q: float) -> float:
    """The ``q`` quantile (0-1) of sorted values, linear between neighbours."""
    if not ordered:
        raise ValueError("no values")
    at = q * (len(ordered) - 1)
    low = int(at)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (at - low)


def month_ends(bars: Sequence[DailyBar], start: date, end: date) -> list[DailyBar]:
    """The last bar of every calendar month that lies wholly inside ``start < day <= end``."""
    out: dict[tuple[int, int], DailyBar] = {}
    for b in bars:
        if not start < b.day <= end:
            continue
        nxt = date(b.day.year + b.day.month // 12, b.day.month % 12 + 1, 1)
        if nxt - timedelta(days=1) <= end:  # the month has ended by ``end``
            out[(b.day.year, b.day.month)] = b
    return [out[k] for k in sorted(out)]


def share_jump(balances: Sequence[Balance], factor: float) -> date | None:
    """The end of the last quarter whose share count is ``factor`` times the one before (or
    that much smaller: a reverse split). ``None`` when there is no such quarter."""
    cut: date | None = None
    known = [b for b in balances if b.shares]
    for before, after in itertools.pairwise(known):
        ratio = (after.shares or 0.0) / (before.shares or 1.0)
        if ratio >= factor or ratio <= 1.0 / factor:
            cut = after.end
    return cut


def pe_points(
    fund: Fundamentals,
    bars: Sequence[DailyBar],
    splits: Sequence[Split],
    end: date,
    vp: ValuationParams,
    bp: BandParams,
    after: date | None = None,
) -> list[tuple[date, float]]:
    """(month end, P/E) for the months of the window that have a price, shares and earnings.

    ``bars`` are as traded and ``splits`` the split events; for an adjusted series pass no
    splits and ``after`` = the last share-count jump.
    """
    start = date(end.year - bp.years, end.month, min(end.day, 28))
    if after is not None:
        start = max(start, after)
    filed = fund.filed_days()
    ex_dates = sorted(s.day for s in splits)
    known: dict[tuple[int, int], Facts] = {}  # facts only change with a filing or a split
    out = []
    for bar in month_ends(bars, start, end):
        key = (bisect.bisect_right(filed, bar.day), bisect.bisect_right(ex_dates, bar.day))
        if key[0] == 0:
            continue
        facts = known.get(key)
        if facts is None:
            facts = known[key] = company_facts(fund.asof(bar.day, max_years=12), splits, vp)
        if facts.net_income is None or facts.shares is None:
            continue
        earned = ttm_earnings(
            facts.net_income,
            facts.discontinued,
            facts.pretax_income,
            facts.tax_expense,
            facts.tax_rate_median,
            facts.gains,
            facts.charges_rare,
            vp,
        )[0]
        if earned <= 0:
            continue
        pe = bar.close * facts.shares / earned
        if bp.pe_range[0] <= pe <= bp.pe_range[1]:
            out.append((bar.day, pe))
    return out


def own_band(
    fund: Fundamentals,
    bars: Sequence[DailyBar],
    splits: Sequence[Split],
    vp: ValuationParams,
    bp: BandParams,
    *,
    asof: date,
    as_traded: bool = True,
) -> BandResult:
    """The band as known on ``asof``: the window ends at the newest filing made by then."""
    filed = [d for d in fund.filed_days() if d <= asof]
    if not filed:
        return BandResult()
    end = filed[-1]
    view = fund.asof(asof, max_years=12)
    cut = None if as_traded else share_jump(view.balances, bp.split_jump)
    points = pe_points(fund, bars, splits if as_traded else (), end, vp, bp, after=cut)
    result = BandResult(
        points=len(points), start=points[0][0] if points else None, end=end, cut_after=cut
    )
    if len(points) < bp.min_points:
        return result
    values = sorted(pe for _, pe in points)
    return BandResult(
        points=len(points),
        p25=round(percentile(values, 0.25), 1),
        p50=round(percentile(values, 0.50), 1),
        p75=round(percentile(values, 0.75), 1),
        start=points[0][0],
        end=end,
        cut_after=cut,
    )
