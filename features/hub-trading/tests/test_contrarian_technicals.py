"""Sleeve D: price measures and timing flags, each on a hand-built series and its near miss."""

import math
from datetime import date

import pytest

from homehub_trading.contrarian.params import TimingParams
from homehub_trading.contrarian.technicals import TIMING_FLAGS, Technicals, technicals, unusual_move
from homehub_trading.data.bars import BarSeries, DailyBar
from tests.dcompany import bars, days_until, path, series

TP = TimingParams()
END = date(2026, 11, 20)


def tech(closes: list[float], volumes: list[float] | None = None) -> Technicals:
    out = technicals(series(closes, END, volumes=volumes), TP)
    assert out is not None
    return out


def test_drawdown_from_the_five_year_high_needs_252_sessions() -> None:
    assert tech(path((251, 50.0))).drawdown is None
    t = tech(path((200, 50.0), (40, 100.0), (12, 40.0)))
    assert t.sessions == 252 and t.high_5y == pytest.approx(100.0)
    assert t.drawdown == pytest.approx(0.60)
    # the high is the highest close of the last 1,260 sessions only
    assert tech([300.0] + [50.0] * 1259).high_5y == 300.0
    assert tech([300.0] + [50.0] * 1260).high_5y == 50.0


def test_the_newest_of_two_equal_highs_is_the_peak() -> None:
    closes = [50.0] * 260 + [90.0] + [60.0] * 20 + [90.0] + [55.0] * 5
    t = tech(closes)
    days = days_until(END, len(closes))
    assert t.high_day == days[281] and t.old_price_day == days[259]


def test_sma200_below_and_testing() -> None:
    assert tech([100.0] * 199).sma200 is None
    under = tech([100.0] * 250 + [97.0] * 8)
    assert under.sma200 == pytest.approx(100.0 - 24 / 200) and under.below_200d
    assert not under.testing_200d  # highs stay more than 2 % under the average
    testing = tech([100.0] * 250 + [98.6] * 8)
    assert testing.below_200d and testing.testing_200d
    above = tech([100.0] * 250 + [101.0])
    assert not above.below_200d and not above.testing_200d


def test_near_five_year_low() -> None:
    base = path((300, 60.0), (60, 20.0))
    assert tech([*base, 20.9]).near_5y_low  # within 5 % of the low
    assert not tech([*base, 21.1]).near_5y_low
    assert not tech([60.0] * 100 + [20.0, 20.5]).near_5y_low  # under 252 sessions: unknown


def slide(n: int = 320) -> list[float]:
    """A slow slide: every close is a new low, no single day is a panic."""
    return [100.0 * 0.9993**k for k in range(n)]


def test_capitulation_fires_on_a_panic_day_and_is_held_until_a_lower_close() -> None:
    closes = slide()
    volumes = [1e6] * len(closes)
    panic = closes[-1] * 0.92  # -8 % on 3x volume, a new 252-session low
    t = tech([*closes, panic], [*volumes, 3e6])
    assert t.capitulation and t.capitulation_held
    assert t.falling_knife and not t.timing_ok  # the panic day itself is still mid-fall
    after = tech([*closes, panic, panic * 1.02, panic * 1.01], [*volumes, 3e6, 1e6, 1e6])
    assert after.capitulation and after.capitulation_held
    calm = [panic * 1.02, panic * 1.01, panic * 1.02, panic * 1.03]
    settled = tech([*closes, panic, *calm], [*volumes, 3e6, *([1e6] * 4)])
    assert settled.capitulation_held and not settled.falling_knife and settled.timing_ok
    broken = tech([*closes, panic, panic * 1.02, panic * 0.99], [*volumes, 3e6, 1e6, 1e6])
    assert broken.capitulation and not broken.capitulation_held and not broken.timing_ok
    # ten sessions later it is still in the window, eleven later it is not
    tail = [panic * 1.03] * 9
    assert tech([*closes, panic, *tail], [*volumes, 3e6, *([1e6] * 9)]).capitulation
    assert not tech(
        [*closes, panic, *tail, panic * 1.03], [*volumes, 3e6, *([1e6] * 10)]
    ).capitulation


def test_capitulation_near_misses() -> None:
    closes, volumes = slide(), [1e6] * 320
    last = closes[-1]
    assert not tech([*closes, last * 0.931], [*volumes, 3e6]).capitulation  # -6.9 %
    assert tech([*closes, last * 0.929], [*volumes, 3e6]).capitulation  # -7.1 %
    assert not tech([*closes, last * 0.92], [*volumes, 2.4e6]).capitulation  # volume 2.4x
    assert tech([*closes, last * 0.92], [*volumes, 2.5e6]).capitulation  # volume 2.5x
    # not a new 252-session low: the price was lower half a year ago
    dipped = [*closes[:150], last * 0.8, *closes[151:]]
    assert not tech([*dipped, last * 0.92], [*volumes, 3e6]).capitulation
    assert not tech(
        [*slide(250), slide(250)[-1] * 0.92], [*([1e6] * 250), 3e6]
    ).capitulation  # 251 bars


def test_capitulation_over_three_sessions() -> None:
    closes, volumes = slide(), [1e6] * 320
    last = closes[-1]
    three = [last * 0.957, last * 0.957**2, last * 0.957**3]  # -4.3 % a day, -12.4 % in three
    assert tech([*closes, *three], [*volumes, 1e6, 1e6, 3e6]).capitulation
    mild = [last * 0.962, last * 0.962**2, last * 0.962**3]  # -10.9 % in three
    assert not tech([*closes, *mild], [*volumes, 1e6, 1e6, 3e6]).capitulation


def bottom(
    second: float = 71.0, rebound: float = 80.0, gap: int = 15, last: float = 74.0
) -> list[float]:
    """100, down to 70, a rebound, down to ``second``, then six sessions up to ``last``."""
    return path((150, 100.0), (20, 70.0), (15, rebound), (gap, second), (6, last))


def test_double_bottom_and_its_confirmation() -> None:
    t = tech(bottom())
    assert t.double_bottom and not t.double_bottom_confirmed and t.timing_ok
    confirmed = tech([*bottom(), 78.0, 82.0])
    assert confirmed.double_bottom and confirmed.double_bottom_confirmed


def test_double_bottom_near_misses() -> None:
    assert not tech(bottom(second=66.0)).double_bottom  # the lows are 5.7 % apart
    assert tech(bottom(second=67.5)).double_bottom  # 3.6 % apart
    assert not tech(bottom(rebound=76.0)).double_bottom  # a rebound of 8.6 %
    assert tech(bottom(rebound=77.5)).double_bottom  # 10.7 %
    assert not tech(bottom(last=72.0)).double_bottom  # 1.4 % above the second low
    assert tech(bottom(last=73.5)).double_bottom  # 3.5 %
    # the lows are 10 sessions apart (15 at least)
    close = path((150, 100.0), (20, 70.0), (5, 80.0), (5, 71.0), (6, 74.0))
    assert not tech(close).double_bottom
    # more than 90 sessions apart
    far = path((150, 100.0), (20, 70.0), (50, 80.0), (45, 71.0), (6, 74.0))
    assert not tech(far).double_bottom
    # the second low needs five sessions on each side before it counts
    assert not tech(bottom()[:-2]).double_bottom
    # a later, lower low breaks it
    assert not tech([*bottom(), 69.0, 70.0]).double_bottom


def channel(last_gap: float, n: int = 756, slope: float = 0.0004) -> list[float]:
    """A trend with a steady wobble; the last close sits ``last_gap`` wobble-widths off it."""
    wobble = 0.02
    closes = [math.exp(3.0 + slope * k + wobble * math.sin(k / 9.0)) for k in range(n)]
    spread = wobble / math.sqrt(2)
    closes[-1] = math.exp(3.0 + slope * (n - 1) + last_gap * spread)
    return closes


def test_channel_low() -> None:
    low = tech(channel(-2.5))
    assert low.channel_low and low.channel_z is not None and low.channel_z <= -1.75
    assert low.channel_rising is True and low.timing_ok
    miss = tech(channel(-1.5))
    assert not miss.channel_low and miss.channel_z is not None and -1.75 < miss.channel_z < -1.2
    falling = tech(channel(-2.5, slope=-0.0004))
    assert falling.channel_low and falling.channel_rising is False
    assert tech(channel(-2.5, n=503)).channel_z is None  # 504 sessions at least
    assert tech(channel(-2.5, n=504)).channel_low
    assert tech([50.0] * 600).channel_z is None  # a flat line has no spread


def test_falling_knife() -> None:
    flat = [100.0] * 40
    falling = [100.0 * 0.98**k for k in range(1, 6)]  # -9.6 % in five sessions
    t = tech([*flat, *falling])
    assert t.falling_knife and not t.timing_ok and not t.support
    mild = [100.0 * 0.983**k for k in range(1, 6)]  # -8.2 %
    assert not tech([*flat, *[100.0 * 0.984**k for k in range(1, 6)]]).falling_knife  # -7.7 %
    assert tech([*flat, *mild]).falling_knife
    # the new low was four sessions ago: no longer "mid-fall"
    bounced = [*flat, *falling, falling[-1] * 1.001, falling[-1] * 1.002, falling[-1] * 1.003]
    assert not tech(bounced).falling_knife


def test_a_falling_knife_switches_the_timing_points_off() -> None:
    closes, volumes = slide(), [1e6] * 320
    last = closes[-1]
    drop = [last * 0.97, last * 0.94, last * 0.86]
    t = tech([*closes, *drop], [*volumes, 1e6, 1e6, 3e6])
    assert t.capitulation and t.capitulation_held and t.falling_knife and not t.timing_ok


def test_turnover_and_the_daily_move() -> None:
    t = tech([10.0] * 60, [2e5] * 60)
    assert t.turnover == pytest.approx(2e6) and t.move == 0.0
    assert tech([10.0] * 59, [2e5] * 59).turnover is None
    jump = tech([10.0] * 30 + [13.1])
    assert jump.move == pytest.approx(0.31) and unusual_move(jump, 0.30)
    assert not unusual_move(tech([10.0] * 30 + [12.9]), 0.30)  # 29 %
    assert unusual_move(tech([10.0] * 30 + [6.9]), 0.30)
    assert not unusual_move(tech([10.0]), 0.30) and not unusual_move(None, 0.30)


def test_empty_and_out_of_range() -> None:
    assert technicals(BarSeries("X", []), TP) is None
    assert technicals(series([1.0, 2.0]), TP, i=5) is None
    assert tech([5.0]).flags == ()
    assert set(tech(bottom()).flags) <= set(TIMING_FLAGS)


def test_flags_are_causal_later_bars_never_change_an_earlier_day() -> None:
    closes = [*slide(), slide()[-1] * 0.92, *bottom()[150:], *channel(-2.5)[:200]]
    volumes = [1e6] * 320 + [3e6] + [1e6] * (len(closes) - 321)
    full = BarSeries("X", bars(closes, END, volumes=volumes))
    wild = BarSeries(
        "X",
        [
            b
            if k <= 400
            else DailyBar(b.day, b.open * 3, b.high * 9, b.low * 0.1, b.close * 0.3, 9e9)
            for k, b in enumerate(full.bars())
        ],
    )
    seen = set()
    for i in range(250, 401, 3):
        a, b, c = technicals(full, TP, i), technicals(full.head(i + 1), TP), technicals(wild, TP, i)
        assert a == b == c, i
        assert a is not None
        seen |= set(a.flags)
    assert {"capitulation", "double_bottom", "falling_knife"} <= seen
