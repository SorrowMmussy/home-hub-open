"""Weight trend, rate and the kcal suggestion."""

import math
from dataclasses import dataclass
from datetime import date, timedelta

from homehub_fitness.engine.units import round_to

ALPHA = 0.1
WINDOW_DAYS = 28  # the rate is fitted to the raw weigh-ins of the last 4 weeks, today included
MIN_WEIGHINS = 8
MIN_SPAN_DAYS = 21
ON_PACE = 0.15  # kg a week either side of the goal pace
SURE = 2.0  # a verdict needs the gap to the goal to be at least SURE standard errors
MAX_STEP = 150
VERDICTS = frozenset({"slower", "faster", "gaining", "losing"})  # the off-pace statuses


def ewma(points: list[tuple[date, float]]) -> list[tuple[date, float, float]]:
    """[(day, kg, trend)]: trend_0 = w_0; a gap of g days uses a = 1 - (1 - alpha)^g."""
    out: list[tuple[date, float, float]] = []
    trend = 0.0
    prev: date | None = None
    for d, w in sorted(points):
        if prev is None:
            trend = w
        else:
            g = (d - prev).days
            a = 1 - (1 - ALPHA) ** g
            trend = trend + a * (w - trend)
        out.append((d, w, trend))
        prev = d
    return out


@dataclass(frozen=True)
class Rate:
    enough: bool
    rate: float | None  # kg a week: the slope of the line fitted to the raw weigh-ins
    se: float | None  # its standard error, kg a week (0.0 when every weigh-in is on the line)
    count: int  # weigh-ins in the window
    span_days: int  # first to last weigh-in of the window
    missing: int  # weigh-ins still missing for the rule
    days_missing: int  # days of span still missing for the rule
    start_kg: float | None  # the fitted line at the window's first weigh-in day
    end_kg: float | None  # ... and at its last weigh-in day


def rate(series: list[tuple[date, float, float]], today: date) -> Rate:
    """OLS of the raw weigh-ins (day, kg) of the last WINDOW_DAYS days, not of the EWMA.

    The EWMA starts at the first weigh-in and lags a real loss for about a month, so its
    slope read about half the true pace in a new user's first weeks.
    """
    start = today - timedelta(days=WINDOW_DAYS - 1)
    window = [(d, w) for d, w, _ in series if start <= d <= today]
    n = len(window)
    span = (window[-1][0] - window[0][0]).days if n >= 2 else 0
    missing = max(0, MIN_WEIGHINS - n)
    days_missing = max(0, MIN_SPAN_DAYS - span)
    if missing or days_missing:
        return Rate(False, None, None, n, span, missing, days_missing, None, None)
    xs = [float((d - start).days) for d, _ in window]
    ys = [w for _, w in window]
    mx = sum(xs) / n
    my = sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)  # > 0: the span is at least MIN_SPAN_DAYS
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True)) / sxx
    rss = sum((y - my - slope * (x - mx)) ** 2 for x, y in zip(xs, ys, strict=True))
    se = 7 * math.sqrt(rss / (n - 2) / sxx)
    return Rate(
        True, 7 * slope, se, n, span, 0, 0,
        my + slope * (xs[0] - mx), my + slope * (xs[-1] - mx),
    )  # fmt: skip


def status(rate_kg: float | None, goal_rate: float, se: float | None) -> str:
    """on_pace | unsure | slower | faster (for maintain: gaining | losing) | unknown.

    ``unsure``: off the goal by ON_PACE or more, but by less than SURE standard errors, so
    scale noise could explain the gap; no verdict and no suggestion yet.
    """
    if rate_kg is None:
        return "unknown"
    diff = rate_kg - goal_rate
    if abs(diff) < ON_PACE:
        return "on_pace"
    if se is not None and abs(diff) < SURE * se:
        return "unsure"
    if goal_rate < 0:
        return "slower" if diff > 0 else "faster"
    if goal_rate > 0:
        return "faster" if diff > 0 else "slower"
    return "gaining" if diff > 0 else "losing"


@dataclass(frozen=True)
class KcalChange:
    delta: int
    new_kcal: int
    raw: float
    rail: str | None


def kcal_change(rate_kg: float, goal_rate: float, kcal: int, tdee: float, sex: str) -> KcalChange:
    diff = rate_kg - goal_rate
    raw = -diff * 7700 / 7
    delta = int(max(-MAX_STEP, min(MAX_STEP, round_to(raw, 10))))
    new = kcal + delta
    floor = 1500 if sex == "m" else 1200
    rail = None
    hi = 10 * math.floor(1.15 * tdee / 10 + 1e-9)
    lo = 10 * math.ceil(0.75 * tdee / 10 - 1e-9)
    if new > hi:
        new, rail = hi, "max"
    if new < lo:
        new, rail = lo, "min"
    if new < floor:
        new, rail = floor, "floor"
    # rails never push the change past the current target in the other direction
    new = min(new, kcal) if delta < 0 else max(new, kcal) if delta > 0 else kcal
    return KcalChange(new - kcal, new, raw, rail)
