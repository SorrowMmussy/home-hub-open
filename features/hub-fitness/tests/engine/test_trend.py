"""Weight trend, rate, status and the kcal change.

The rate tests run made-up users: a true line of ``rate`` kg a week from 87 kg plus Gaussian scale
noise, rounded to 0.1 kg as a scale shows it; seeded, so every run gives the same numbers.
"""

import random
from collections.abc import Sequence, Set
from datetime import date, timedelta

import pytest

from homehub_fitness.engine.trend import VERDICTS, ewma, kcal_change, rate, status

D0 = date(2026, 11, 1)
GOAL = -0.43  # the example user's goal pace (steady loss at 86 kg)
USERS = 2000


def _weighins(
    rng: random.Random | None, kg_week: float, noise: float, days: Sequence[int]
) -> list[tuple[date, float, float]]:
    pts = [
        (
            D0 + timedelta(days=t),
            round(87.0 + kg_week / 7 * t + (rng.gauss(0, noise) if rng else 0), 1),
        )
        for t in days
    ]
    return ewma(pts)


def _verdicts(
    kg_week: float, noise: float, every: int, days: list[int], seed: int
) -> dict[int, dict[str, int]]:
    """Status counts on each of ``days`` (days since the first weigh-in) over USERS users."""
    rng = random.Random(seed)
    out: dict[int, dict[str, int]] = {d: {} for d in days}
    for _ in range(USERS):
        series = _weighins(rng, kg_week, noise, range(0, max(days) + 1, every))
        for d in days:
            today = D0 + timedelta(days=d)
            r = rate([s for s in series if s[0] <= today], today)
            st = status(r.rate, GOAL, r.se)
            out[d][st] = out[d].get(st, 0) + 1
    return out


def _share(counts: dict[str, int], statuses: Set[str]) -> float:
    return sum(n for st, n in counts.items() if st in statuses) / USERS


def test_ewma_with_gaps() -> None:
    s = ewma([(D0, 86.0), (D0 + timedelta(days=1), 85.0), (D0 + timedelta(days=4), 85.0)])
    assert s[0][2] == 86.0
    assert s[1][2] == pytest.approx(86 - 0.1)
    a = 1 - 0.9**3
    assert s[2][2] == pytest.approx(s[1][2] + a * (85 - s[1][2]))


def test_rate_needs_eight_weighins_spanning_three_weeks() -> None:
    today = D0 + timedelta(days=27)
    few = _weighins(None, GOAL, 0, range(0, 28, 4))  # 7 weigh-ins over 24 days
    r = rate(few, today)
    assert not r.enough and r.rate is None and r.se is None
    assert (r.count, r.missing, r.days_missing) == (7, 1, 0)
    short = _weighins(None, GOAL, 0, range(10, 28))  # 18 weigh-ins over 17 days
    r = rate(short, today)
    assert (
        not r.enough and r.rate is None and (r.missing, r.days_missing, r.span_days) == (0, 4, 17)
    )
    both = _weighins(None, GOAL, 0, range(22, 28))  # 6 over 5 days
    r = rate(both, today)
    assert (r.enough, r.missing, r.days_missing) == (False, 2, 16)
    r = rate([], today)
    assert (r.enough, r.count, r.missing, r.days_missing) == (False, 0, 8, 21)
    enough = _weighins(None, GOAL, 0, range(7, 29, 3))  # 8 over 21 days
    r = rate(enough, D0 + timedelta(days=28))
    assert r.enough and (r.count, r.span_days, r.missing, r.days_missing) == (8, 21, 0, 0)


def test_the_window_is_the_last_28_days_today_included() -> None:
    series = _weighins(None, GOAL, 0, range(0, 60))
    r = rate(series, D0 + timedelta(days=40))
    assert r.count == 28 and r.span_days == 27  # days 13 to 40


def test_rate_fits_the_raw_weighins_not_the_trend() -> None:
    today = D0 + timedelta(days=27)
    pts = [(D0 + timedelta(days=i), 86 - i / 35) for i in range(28)]
    series = ewma(pts)  # the EWMA lags this line; the raw fit does not
    r = rate(series, today)
    assert r.rate == pytest.approx(-0.2)
    assert r.se == pytest.approx(0.0, abs=1e-9) and r.se is not None
    assert r.start_kg == pytest.approx(86.0) and r.end_kg == pytest.approx(86 - 27 / 35)
    assert status(r.rate, -0.2, r.se) == "on_pace"


def test_se_of_a_known_scatter() -> None:
    # 28 daily weigh-ins, alternately 0.3 kg over and under a flat line: slope 0 within
    # rounding, RSS = 28 * 0.09, Sxx = sum((i - 13.5)^2) = 1827
    pts = [(D0 + timedelta(days=i), 86 + (0.3 if i % 2 else -0.3)) for i in range(28)]
    r = rate(ewma(pts), D0 + timedelta(days=27))
    assert r.rate is not None and r.se is not None
    slope = r.rate / 7
    rss = sum(
        (86 + (0.3 if i % 2 else -0.3) - (r.start_kg or 0) - slope * i) ** 2 for i in range(28)
    )
    assert r.se == pytest.approx(7 * (rss / 26 / 1827) ** 0.5)


def test_status() -> None:
    assert status(-0.2, GOAL, 0.0) == "slower"
    assert status(-0.7, GOAL, 0.05) == "faster"
    assert status(-0.35, GOAL, 0.0) == "on_pace"
    assert status(-0.35, GOAL, None) == "on_pace"
    assert status(0.4, 0.2, 0.0) == "faster"
    assert status(0.05, 0.2, 0.0) == "slower"
    assert status(None, GOAL, None) == "unknown"
    # off by 0.23: a verdict only when that is at least 2 standard errors
    assert status(-0.2, GOAL, 0.11) == "slower"
    assert status(-0.2, GOAL, 0.12) == "unsure"
    assert status(-0.7, GOAL, 0.2) == "unsure"


def test_status_for_maintain() -> None:
    assert status(0.1, 0.0, 0.02) == "on_pace"
    assert status(0.3, 0.0, 0.05) == "gaining"
    assert status(-0.3, 0.0, 0.05) == "losing"
    assert status(0.3, 0.0, 0.2) == "unsure"
    assert status(-0.3, 0.0, 0.2) == "unsure"
    assert "gaining" in VERDICTS and "losing" in VERDICTS and "unsure" not in VERDICTS


def test_a_clean_on_pace_line_is_never_off_pace() -> None:
    """The old bug: the EWMA's slope read 'slower' for weeks for a user exactly on pace."""
    series = _weighins(None, GOAL, 0, range(0, 61))
    for d in range(1, 61):
        today = D0 + timedelta(days=d)
        r = rate([s for s in series if s[0] <= today], today)
        assert status(r.rate, GOAL, r.se) == ("on_pace" if d >= 21 else "unknown"), d


def test_on_pace_users_are_rarely_called_off_pace() -> None:
    """PACE-02: 2,000 users exactly on pace, scale noise 0.4 kg (the old rule: ~50 % at day 21)."""
    daily = _verdicts(GOAL, 0.4, 1, [21, 24, 28, 35], seed=1)
    for d, counts in daily.items():
        assert _share(counts, VERDICTS) < 0.10, (d, counts)
    every_2nd = _verdicts(GOAL, 0.4, 2, [22, 24, 28, 35], seed=2)  # day 22: first 3-week span
    for d, counts in every_2nd.items():
        assert _share(counts, VERDICTS) < 0.12, (d, counts)


def test_noisy_scale_on_pace_users_are_rarely_called_off_pace() -> None:
    noisy = _verdicts(GOAL, 0.8, 1, [21, 28, 35], seed=3)
    for d, counts in noisy.items():
        assert _share(counts, VERDICTS) < 0.10, (d, counts)


def test_a_user_who_loses_too_slowly_is_still_caught() -> None:
    """PACE-03: −0.10 kg a week against a goal of −0.43, daily, noise 0.4 kg."""
    slow = _verdicts(-0.10, 0.4, 1, [21, 28], seed=4)
    assert _share(slow[21], {"slower"}) >= 0.85, slow[21]
    assert _share(slow[28], {"slower"}) >= 0.97, slow[28]


def test_a_long_gap_starts_the_count_again() -> None:
    """4 weeks on pace, 30 days without weigh-ins (still on pace), then 3 weeks back."""
    rng = random.Random(5)
    before = list(range(0, 28))
    after = list(range(58, 80))
    for noise in (0.0, 0.4):
        wrong = 0
        users = 1 if noise == 0 else 500
        for _ in range(users):
            series = _weighins(rng, GOAL, noise, before + after)
            for d in after:
                today = D0 + timedelta(days=d)
                r = rate([s for s in series if s[0] <= today], today)
                st = status(r.rate, GOAL, r.se)
                if d < 58 + 21:
                    assert not r.enough and st == "unknown", (d, r)
                if noise == 0:
                    assert st != "slower", d
                wrong += st in VERDICTS
        if noise:
            assert wrong / users < 0.10


def test_kcal_change_example_and_rails() -> None:
    c = kcal_change(-0.20, -0.43, 2350, 2824.9, "m")
    assert (c.delta, c.new_kcal) == (-150, 2200)
    small = kcal_change(-0.33, -0.43, 2350, 2824.9, "m")
    assert small.delta == -110
    up = kcal_change(-0.8, -0.43, 2350, 2824.9, "m")
    assert up.delta == 150
    floor = kcal_change(0.0, -0.43, 1550, 1800.0, "m")
    assert floor.new_kcal == 1500 and floor.rail == "floor" and floor.delta == -50
    pinned = kcal_change(0.0, -0.43, 1500, 1800.0, "m")
    assert pinned.delta == 0
    cap = kcal_change(-1.0, 0.0, 3200, 2800.0, "m")
    assert cap.new_kcal == 3220 and cap.rail == "max"
