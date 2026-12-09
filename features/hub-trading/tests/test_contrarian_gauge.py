"""Sleeve D: the market gauge. Information only."""

from datetime import date

import pytest

from homehub_trading.contrarian.gauge import (
    EN_DASH,
    Gauge,
    Reading,
    gauge,
    gauge_line,
    percentile_of,
    regime_of,
)

D = date.fromisoformat


def months(start_year: int, values: list[float]) -> list[Reading]:
    return [Reading(date(start_year + k // 12, k % 12 + 1, 1), v) for k, v in enumerate(values)]


def test_percentile_is_the_share_of_lower_months() -> None:
    assert percentile_of(30.0, [10.0, 20.0, 30.0, 40.0]) == 50.0
    assert percentile_of(5.0, [10.0, 20.0]) == 0.0 and percentile_of(50.0, [10.0, 20.0]) == 100.0
    assert percentile_of(1.0, []) == 0.0


@pytest.mark.parametrize(
    ("percentile", "regime"),
    [
        (0, "cheap"),
        (24.9, "cheap"),
        (25, "normal"),
        (75, "normal"),
        (75.1, "expensive"),
        (90, "expensive"),
        (90.1, "very expensive"),
        (100, "very expensive"),
    ],
)
def test_regimes_from_the_30_year_percentile(percentile: float, regime: str) -> None:
    assert regime_of(percentile) == regime


def test_the_gauge_reads_the_newest_month_against_all_months_and_the_last_30_years() -> None:
    # 1881-1995: 20 every month; 1996-2025: 10, 11, ... rising; the newest month is the highest
    rows = months(1881, [20.0] * (115 * 12)) + months(1996, [10.0 + k / 12 for k in range(360)])
    rows += months(1870, [99.0] * 12)  # before 1881: not counted
    g = gauge(rows, D("2026-01-10"))
    assert g is not None and (g.month, g.source) == (D("2025-12-01"), "shiller")
    assert g.value == pytest.approx(10.0 + 359 / 12)
    assert g.percentile_recent == pytest.approx(100 * 359 / 360)  # every other month is lower
    assert g.percentile_all == pytest.approx(100 * (115 * 12 + 359) / (115 * 12 + 360))
    assert g.regime == "very expensive" and g.cash_is_fine and not g.stale
    low = gauge([*rows, Reading(D("2026-01-01"), 10.5)], D("2026-01-10"))
    assert low is not None and low.regime == "cheap" and not low.cash_is_fine
    assert low.percentile_all < 1.0  # under every month of the 20s


def test_a_reading_goes_stale_after_70_days_and_the_future_is_ignored() -> None:
    rows = months(2020, [30.0] * 12)  # the newest month is December 2020
    fresh, stale = gauge(rows, D("2021-02-09")), gauge(rows, D("2021-02-10"))
    assert fresh is not None and stale is not None
    assert (fresh.stale, stale.stale) == (False, True)  # 70 days, then 71
    assert gauge([*rows, Reading(D("2030-01-01"), 5.0)], D("2021-01-05")) == gauge(
        rows, D("2021-01-05")
    )
    assert gauge([], D("2021-01-05")) is None


def test_the_gauge_line() -> None:
    g = Gauge(37.8, D("2026-10-01"), "shiller", 97.0, 96.0, "very expensive", False)
    assert gauge_line(g) == (
        "Shiller P/E 37.8: higher than 96 % of the last 30 years (very expensive). "
        f"Holding 25{EN_DASH}30 % cash is fine."
    )
    typed = Gauge(18.0, D("2026-06-01"), "typed", 40.0, 30.0, "normal", True)
    assert gauge_line(typed) == (
        "Shiller P/E 18.0: higher than 30 % of the last 30 years (normal). Typed in. Stale."
    )
    assert gauge_line(None) == "Shiller P/E: no reading yet."
