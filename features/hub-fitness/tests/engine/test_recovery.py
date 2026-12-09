"""The recovery line: last night against the member's
own usual, one sentence or nothing. Made-up nights."""

from datetime import date, timedelta

from hypothesis import given
from hypothesis import strategies as st

from homehub_fitness.engine import device as dev
from homehub_fitness.engine.device import Night

DAY = date(2026, 11, 30)


def usual(n: int = 20, sleep: int = 450, hrv: int = 50, rest: int = 52) -> list[Night]:
    """``n`` ordinary nights before ``DAY``."""
    return [Night(DAY - timedelta(days=k), sleep, hrv, rest) for k in range(1, n + 1)]


def test_recovery_line_only_from_own_baseline() -> None:
    short = Night(DAY, 300, 30, 70)  # every number far off
    assert dev.recovery_hint([*usual(13), short], DAY) is None  # 13 nights: no usual yet
    assert dev.recovery_hint([*usual(14), short], DAY) is not None
    # nights older than 28 days are not the usual
    old = [Night(DAY - timedelta(days=k), 450, 50, 52) for k in range(29, 60)]
    assert dev.recovery_hint([*old, short], DAY) is None
    # each number needs its own 14: a watch that measured no HRV says nothing of HRV
    no_hrv = [Night(n.day, n.sleep_min, None, n.resting_hr) for n in usual(20)]
    assert dev.recovery_flags([*no_hrv, short], DAY) == ("sleep", "resting_hr")
    assert dev.recovery_hint(usual(20), DAY) is None  # no row for the day itself


def test_each_threshold() -> None:
    base = usual(20)
    assert dev.recovery_flags([*base, Night(DAY, 450 - 89, 50, 52)], DAY) == ()
    assert dev.recovery_flags([*base, Night(DAY, 450 - 90, 50, 52)], DAY) == ("sleep",)
    assert dev.recovery_flags([*base, Night(DAY, 450, 43, 52)], DAY) == ()  # 86 %
    assert dev.recovery_flags([*base, Night(DAY, 450, 42, 52)], DAY) == ("hrv",)  # 84 %
    assert dev.recovery_flags([*base, Night(DAY, 450, 50, 58)], DAY) == ()
    assert dev.recovery_flags([*base, Night(DAY, 450, 50, 59)], DAY) == ("resting_hr",)
    assert dev.recovery_flags([*base, Night(DAY, None, None, None)], DAY) == ()


def test_the_sentence() -> None:
    base = usual(20)
    assert dev.recovery_hint([*base, Night(DAY, 300, 40, 52)], DAY) == (
        "Short night and HRV under your usual: the low end of the rep range is fine today "
        "(general guidance)."
    )
    assert dev.recovery_hint([*base, Night(DAY, 450, 50, 60)], DAY) == (
        "Resting heart rate above your usual: the low end of the rep range is fine today "
        "(general guidance)."
    )
    three = dev.recovery_hint([*base, Night(DAY, 300, 40, 60)], DAY)
    assert three is not None and three.startswith(
        "Short night, HRV under your usual and resting heart rate above your usual: "
    )


def test_the_median_is_the_usual() -> None:
    """One wild night does not move the usual (a median, not a mean)."""
    nights = [*usual(19, sleep=450), Night(DAY - timedelta(days=20), 0, 50, 52)]
    assert dev.recovery_flags([*nights, Night(DAY, 380, 50, 52)], DAY) == ()


@given(
    st.lists(
        st.tuples(
            st.integers(0, 40),
            st.none() | st.integers(0, 1440),
            st.none() | st.integers(0, 300),
            st.none() | st.integers(25, 200),
        ),
        max_size=45,
    )
)
def test_any_nights_give_a_sentence_or_nothing(rows: list[tuple[int, ...]]) -> None:
    nights = [Night(DAY - timedelta(days=k), s, h, r) for k, s, h, r in rows]
    out = dev.recovery_hint(nights, DAY)
    assert out is None or out.endswith(dev.RECOVERY_ADVICE)
