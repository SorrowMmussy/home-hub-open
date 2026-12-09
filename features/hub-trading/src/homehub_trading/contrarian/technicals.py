"""Price measures and timing flags on daily bars. Hints only: they never
change a tier, a fair value or a sell point.

Causal: :func:`technicals` for index ``i`` reads bars ``0..i`` and nothing after, so adding
later bars never changes an earlier answer. The series must be split-adjusted
(:func:`homehub_trading.data.bars.split_adjusted`). Pure.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date

from homehub_trading.contrarian.params import TimingParams
from homehub_trading.data.bars import BarSeries
from homehub_trading.signals.indicators import sma

TIMING_FLAGS = (
    "capitulation",
    "double_bottom",
    "channel_low",
    "near_5y_low",
    "falling_knife",
    "below_200d",
    "testing_200d",
)


@dataclass(frozen=True)
class Technicals:
    """What the bars up to ``day`` say. ``None`` = not enough history for that measure."""

    day: date
    close: float
    sessions: int
    high_5y: float | None = None  # highest close of the last 1,260 sessions (needs 252)
    high_day: date | None = None
    drawdown: float | None = None  # 1 - close / high_5y
    old_price_day: date | None = None  # t_old: last session before the high at or under today
    years_back: float | None = None
    since_start: bool = False  # no such session: t_old is the first stored day
    sma200: float | None = None
    turnover: float | None = None  # average close x volume over 60 sessions
    move: float | None = None  # today's close against the session before
    capitulation: bool = False
    capitulation_held: bool = False
    double_bottom: bool = False
    double_bottom_confirmed: bool = False
    channel_low: bool = False
    channel_z: float | None = None
    channel_rising: bool | None = None
    near_5y_low: bool = False
    falling_knife: bool = False
    below_200d: bool = False
    testing_200d: bool = False

    @property
    def flags(self) -> tuple[str, ...]:
        return tuple(name for name in TIMING_FLAGS if getattr(self, name))

    @property
    def timing_ok(self) -> bool:
        """The score's timing part: a held capitulation, a double bottom or a channel low,
        and not in mid-fall."""
        good = self.capitulation_held or self.double_bottom or self.channel_low
        return good and not self.falling_knife

    @property
    def support(self) -> bool:
        """Checklist item 5: one of the four support flags is on and it is not a mid-fall."""
        good = self.capitulation or self.double_bottom or self.channel_low or self.near_5y_low
        return good and not self.falling_knife


def _capitulation(s: BarSeries, i: int, p: TimingParams) -> tuple[bool, bool]:
    """(found in the window, still held): the newest panic day of the last 10 sessions."""
    close, volume = s.close, s.volume
    for j in range(i, max(i - p.capitulation_window, -1), -1):
        if j + 1 < p.low_sessions or j < p.volume_average:
            break
        day_drop = close[j] / close[j - 1] - 1.0 <= -p.capitulation_drop
        run_drop = close[j] / close[j - 3] - 1.0 <= -p.capitulation_drop_3d
        if not (day_drop or run_drop):
            continue
        usual = sum(volume[j - p.volume_average : j]) / p.volume_average
        if usual <= 0 or volume[j] < p.capitulation_volume * usual:
            continue
        if close[j] > min(close[j + 1 - p.low_sessions : j + 1]):
            continue
        return True, all(c >= close[j] for c in close[j + 1 : i + 1])
    return False, False


def _double_bottom(s: BarSeries, i: int, p: TimingParams) -> tuple[bool, bool]:
    """(found, confirmed): two pivot lows at about the same level with a rebound between."""
    low, high, close = s.low, s.high, s.close
    side = p.pivot_side
    first = max(side, i - p.bottom_window + 1)
    pivots = [k for k in range(first, i - side + 1) if low[k] <= min(low[k - side : k + side + 1])]
    for b in reversed(pivots):
        if close[i] < (1.0 + p.bottom_lift) * low[b] or min(low[b : i + 1]) < low[b]:
            continue
        for a in reversed(pivots):
            if not p.bottom_gap[0] <= b - a <= p.bottom_gap[1]:
                continue
            if abs(low[b] / low[a] - 1.0) > p.bottom_tolerance:
                continue
            top = max(high[a + 1 : b])
            if top >= (1.0 + p.bottom_rebound) * low[a]:
                return True, close[i] > top
    return False, False


def _channel(closes: Sequence[float]) -> tuple[float, bool] | None:
    """(z of the last close against a least-squares line through ln(close), line rises)."""
    n = len(closes)
    ys = [math.log(c) for c in closes]
    mean_x, mean_y = (n - 1) / 2.0, sum(ys) / n
    sxx = sum((x - mean_x) ** 2 for x in range(n))
    slope = sum((x - mean_x) * (y - mean_y) for x, y in enumerate(ys)) / sxx
    distances = [y - (mean_y + slope * (x - mean_x)) for x, y in enumerate(ys)]
    spread = math.sqrt(sum(d * d for d in distances) / n)
    if spread < 1e-9:  # a flat line: no channel to be low in
        return None
    return distances[-1] / spread, slope > 0


def technicals(
    series: BarSeries,
    p: TimingParams,
    i: int | None = None,
    high_sessions: int = 1260,
    high_min_sessions: int = 252,
    turnover_sessions: int = 60,
) -> Technicals | None:
    """The measures and flags at bar ``i`` (default: the last bar). ``None`` for an empty series."""
    n = len(series)
    i = n - 1 if i is None else i
    if not 0 <= i < n:
        return None
    close, high = series.close, series.high
    price = close[i]
    t = Technicals(series.days[i], price, i + 1)
    window = close[max(0, i + 1 - high_sessions) : i + 1]
    if len(window) >= high_min_sessions:
        top = max(window)
        offset = i + 1 - len(window)
        peak = offset + max(k for k, c in enumerate(window) if c == top)  # the newest high
        earlier = [j for j in range(peak) if close[j] <= price]
        old = earlier[-1] if earlier else 0
        t = replace(
            t,
            high_5y=top,
            high_day=series.days[peak],
            drawdown=1.0 - price / top,
            old_price_day=series.days[old],
            years_back=(series.days[i] - series.days[old]).days / 365.25,
            since_start=not earlier,
            near_5y_low=price <= (1.0 + p.near_low) * min(window),
        )
    if i + 1 >= turnover_sessions:
        span = range(i + 1 - turnover_sessions, i + 1)
        t = replace(t, turnover=sum(close[k] * series.volume[k] for k in span) / turnover_sessions)
    if i >= 1:
        t = replace(t, move=price / close[i - 1] - 1.0)
    if i + 1 >= p.average_sessions:
        average = sma(close[i + 1 - p.average_sessions : i + 1], p.average_sessions)[-1]
        if average is not None:
            below = price < average
            near = (1.0 - p.average_test) * average
            tested = any(h >= near for h in high[max(0, i + 1 - p.average_test_window) : i + 1])
            t = replace(t, sma200=average, below_200d=below, testing_200d=below and tested)
    found, held = _capitulation(series, i, p)
    bottom, confirmed = _double_bottom(series, i, p)
    t = replace(
        t,
        capitulation=found,
        capitulation_held=held,
        double_bottom=bottom,
        double_bottom_confirmed=confirmed,
    )
    if i + 1 >= p.channel_min_sessions:
        fit = _channel(close[max(0, i + 1 - p.channel_sessions) : i + 1])
        if fit is not None:
            z, rising = fit
            t = replace(t, channel_z=z, channel_rising=rising, channel_low=z <= p.channel_z)
    if i >= max(p.knife_return_sessions, p.knife_low_sessions + p.knife_window - 2):
        new_low = any(
            close[j] <= min(close[j + 1 - p.knife_low_sessions : j + 1])
            for j in range(i + 1 - p.knife_window, i + 1)
        )
        fell = price / close[i - p.knife_return_sessions] - 1.0 <= p.knife_return
        t = replace(t, falling_knife=new_low and fell)
    return t


def unusual_move(tech: Technicals | None, threshold: float) -> bool:
    """A daily move above ``threshold`` on the split-adjusted series: a bad tick or a missed
    split until the next session confirms it."""
    return tech is not None and tech.move is not None and abs(tech.move) > threshold


def weekly_closes(series: BarSeries, years: int = 5) -> list[tuple[date, float]]:
    """The last close of every week of the last ``years`` years: the company chart's line."""
    if not len(series):
        return []
    last = series.days[-1]
    start = date(last.year - years, last.month, min(last.day, 28))
    weeks: dict[tuple[int, int], tuple[date, float]] = {}
    for day, close in zip(series.days, series.close, strict=True):
        if day >= start:
            iso = day.isocalendar()
            weeks[(iso.year, iso.week)] = (day, close)
    return [weeks[k] for k in sorted(weeks)]
