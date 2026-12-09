"""The market gauge: the Shiller P/E, where it stands in its own history, and a
regime in words. Information only: nothing here blocks or sizes a buy, and no engine reads it.

Pure: monthly readings in, a :class:`Gauge` out. Fetching and reading the spreadsheet is
:mod:`homehub_trading.contrarian.shiller`.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

SINCE = date(1881, 1, 1)  # the first month with ten years of earnings behind it
RECENT_YEARS = 30
STALE_DAYS = 70
REGIMES = ("cheap", "normal", "expensive", "very expensive")
EN_DASH = chr(0x2013)


@dataclass(frozen=True, order=True)
class Reading:
    month: date  # the first day of the month
    value: float
    source: str = "shiller"  # or "typed"


@dataclass(frozen=True)
class Gauge:
    value: float
    month: date
    source: str
    percentile_all: float  # share of the months since 1881 that were lower, 0-100
    percentile_recent: float  # the same over the last 30 years
    regime: str
    stale: bool

    @property
    def cash_is_fine(self) -> bool:
        return self.regime in ("expensive", "very expensive")


def percentile_of(value: float, history: Sequence[float]) -> float:
    """How many of ``history`` are below ``value``, in percent (0 for an empty history)."""
    if not history:
        return 0.0
    return 100.0 * sum(1 for v in history if v < value) / len(history)


def regime_of(percentile_recent: float) -> str:
    """Under 25 cheap, 25-75 normal, above 75 expensive, above 90 very expensive."""
    if percentile_recent < 25:
        return "cheap"
    if percentile_recent <= 75:
        return "normal"
    return "expensive" if percentile_recent <= 90 else "very expensive"


def gauge(readings: Sequence[Reading], today: date) -> Gauge | None:
    """The newest reading against its history, or ``None`` without a reading."""
    rows = sorted(r for r in readings if r.month >= SINCE and r.month <= today)
    if not rows:
        return None
    last = rows[-1]
    start = date(last.month.year - RECENT_YEARS, last.month.month, 1)
    recent = percentile_of(last.value, [r.value for r in rows if r.month > start])
    return Gauge(
        value=last.value,
        month=last.month,
        source=last.source,
        percentile_all=percentile_of(last.value, [r.value for r in rows]),
        percentile_recent=recent,
        regime=regime_of(recent),
        stale=(today - last.month).days > STALE_DAYS,
    )


def gauge_line(g: Gauge | None) -> str:
    """One line for the candidates list and the digest."""
    if g is None:
        return "Shiller P/E: no reading yet."
    text = (
        f"Shiller P/E {g.value:.1f}: higher than {g.percentile_recent:.0f} % of the last "
        f"{RECENT_YEARS} years ({g.regime})."
    )
    if g.cash_is_fine:
        text += f" Holding 25{EN_DASH}30 % cash is fine."
    if g.source == "typed":
        text += " Typed in."
    return text + (" Stale." if g.stale else "")
