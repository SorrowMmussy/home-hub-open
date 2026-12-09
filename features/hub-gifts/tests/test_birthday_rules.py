"""Birthday dates, pure: which birthday a row is about, its year key, the grace period, 29 Feb."""

from datetime import date, timedelta

import pytest

from homehub_gifts import rules


def test_a_birthday_must_be_a_real_day_of_the_year() -> None:
    assert rules.valid_birthday(12, 31)
    assert rules.valid_birthday(2, 29)  # the year is not known: 29 February is a real day
    assert rules.valid_birthday(2, 29, 1992)
    assert not rules.valid_birthday(2, 29, 1993)  # 1993 had no 29 February
    for month, day in ((2, 30), (4, 31), (6, 31), (9, 31), (11, 31), (13, 1), (0, 1), (1, 0)):
        assert not rules.valid_birthday(month, day), (month, day)


def test_29_february_is_kept_on_the_28th_in_a_year_without_one() -> None:
    assert rules.birthday_in(2028, 2, 29) == date(2028, 2, 29)
    assert rules.birthday_in(2027, 2, 29) == date(2027, 2, 28)
    assert rules.birthday_in(2100, 2, 29) == date(2100, 2, 28)  # a century year is not a leap year
    assert rules.birthday_in(2027, 2, 28) == date(2027, 2, 28)


def test_the_next_birthday_is_today_or_later_and_the_last_one_is_before_today() -> None:
    today = date(2026, 12, 4)
    assert rules.next_birthday(12, 4, today) == today
    assert rules.last_birthday(12, 4, today) == date(2025, 12, 4)
    assert rules.next_birthday(12, 3, today) == date(2027, 12, 3)
    assert rules.last_birthday(12, 3, today) == date(2026, 12, 3)
    assert rules.next_birthday(1, 10, today) == date(2027, 1, 10)
    assert rules.last_birthday(12, 30, date(2027, 1, 3)) == date(2026, 12, 30)


def test_a_29_february_birthday_is_today_on_the_28th_of_a_plain_year() -> None:
    assert rules.next_birthday(2, 29, date(2027, 2, 28)) == date(2027, 2, 28)
    assert rules.next_birthday(2, 29, date(2027, 3, 1)) == date(2028, 2, 29)
    assert rules.next_birthday(2, 29, date(2028, 2, 28)) == date(2028, 2, 29)  # tomorrow
    assert rules.next_birthday(2, 29, date(2028, 2, 29)) == date(2028, 2, 29)


@pytest.mark.parametrize("days_after", range(1, rules.GRACE_DAYS + 1))
def test_a_passed_birthday_with_no_gift_bought_stays_for_the_grace_period(days_after: int) -> None:
    birthday = date(2026, 11, 25)
    today = birthday + timedelta(days=days_after)
    assert rules.shown_birthday(11, 25, today, True, set()) == birthday


def test_after_the_grace_period_the_year_rolls_over() -> None:
    today = date(2026, 11, 25) + timedelta(days=rules.GRACE_DAYS + 1)
    assert rules.shown_birthday(11, 25, today, True, set()) == date(2027, 11, 25)


def test_a_bought_gift_or_the_switch_off_means_no_grace() -> None:
    today = date(2026, 11, 27)
    assert rules.shown_birthday(11, 25, today, True, {2026}) == date(2027, 11, 25)
    assert rules.shown_birthday(11, 25, today, False, set()) == date(2027, 11, 25)
    # Last year's tick says nothing about this year's birthday.
    assert rules.shown_birthday(11, 25, today, True, {2025}) == date(2026, 11, 25)


def test_the_year_key_is_the_year_of_the_birthday_not_of_today() -> None:
    """30 December, not bought, seen on 3 January: still last year's row."""
    shown = rules.shown_birthday(12, 30, date(2027, 1, 3), True, set())
    assert (shown, shown.year) == (date(2026, 12, 30), 2026)
    # And a January birthday seen in December belongs to next year.
    assert rules.shown_birthday(1, 5, date(2026, 12, 20), True, set()).year == 2027


def test_today_is_never_in_grace_and_is_not_skipped() -> None:
    today = date(2026, 12, 4)
    assert rules.shown_birthday(12, 4, today, True, set()) == today
    assert rules.shown_birthday(12, 4, today, True, {2026}) == today  # bought: still today


def test_amber_is_for_a_wanted_gift_that_is_not_bought_within_two_weeks_or_passed() -> None:
    assert rules.gift_is_due(rules.SOON_DAYS, True, False)
    assert not rules.gift_is_due(rules.SOON_DAYS + 1, True, False)
    assert rules.gift_is_due(0, True, False)
    assert rules.gift_is_due(-3, True, False)
    assert not rules.gift_is_due(3, True, True)  # bought
    assert not rules.gift_is_due(3, False, False)  # the "Gift?" switch is off
    assert not rules.gift_is_due(-3, False, False)
