"""The pure rules: the clock, buy-by dates, the status line."""

from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

import pytest

from homehub_gifts import rules

VILNIUS = ZoneInfo("Europe/Vilnius")


def test_door_dates_count_from_the_start() -> None:
    assert rules.door_date(date(2026, 12, 1), 1) == date(2026, 12, 1)
    assert rules.door_date(date(2026, 12, 1), 24) == date(2026, 12, 24)
    assert rules.door_date(date(2026, 12, 20), 14) == date(2027, 1, 2)


def test_local_date_is_the_zones_day() -> None:
    late = datetime(2026, 12, 1, 22, 30, tzinfo=UTC)  # 00:30 on December 2 in Vilnius
    assert rules.local_date(late, VILNIUS) == date(2026, 12, 2)
    assert rules.local_date(late, ZoneInfo("America/New_York")) == date(2026, 12, 1)


def test_source_is_the_owners_choice_else_follows_the_link() -> None:
    assert rules.source_of(None, None) == "shop"
    assert rules.source_of(None, "https://shop.example/x") == "online"
    assert rules.source_of("shop", "https://shop.example/x") == "shop"
    assert rules.source_of("online", None) == "online"
    assert rules.source_of("post", None) == "shop"  # an unknown value never breaks a date


def test_default_buy_by_is_two_days_for_a_shop_and_seven_for_an_order() -> None:
    day = date(2026, 12, 10)
    assert rules.default_buy_by(day, "shop") == date(2026, 12, 8)
    assert rules.default_buy_by(day, "online") == date(2026, 12, 3)
    assert rules.default_buy_by(date(2026, 12, 1), "online") == date(2026, 11, 24)


@pytest.mark.parametrize(
    ("status", "source", "expected"),
    [
        ("idea", "shop", "arrived"),
        ("to_buy", "shop", "arrived"),
        ("idea", "online", "ordered"),
        ("to_buy", "online", "ordered"),
        ("ordered", "online", "arrived"),
        ("arrived", "shop", "wrapped"),
        ("wrapped", "shop", "given"),
        ("given", "shop", "given"),
    ],
)
def test_next_status(status: str, source: str, expected: str) -> None:
    assert rules.next_status(status, source) == expected


@pytest.mark.parametrize(
    ("name", "status", "expected"),
    [
        (None, "idea", "plan"),
        ("", "wrapped", "plan"),
        ("Scarf", "idea", "buy"),
        ("Scarf", "to_buy", "buy"),
        ("Scarf", "ordered", "wait"),
        ("Scarf", "arrived", "wrap"),
        ("Scarf", "wrapped", "ready"),
        ("Scarf", "given", "ready"),
    ],
)
def test_prep_action(name: str | None, status: str, expected: str) -> None:
    assert rules.prep_action(name, status) == expected


def test_first_line_is_short_and_single() -> None:
    assert rules.first_line(None) is None
    assert rules.first_line(" \n\n ") is None
    assert rules.first_line("\n  under the   pillow \nwrap in blue") == "under the pillow"
    long = rules.first_line("x" * 200)
    assert long is not None and len(long) == 80 and long.endswith("…")


def test_fake_date_only_where_the_environment_allows(monkeypatch: pytest.MonkeyPatch) -> None:
    real = datetime(2026, 11, 29, 10, 0, tzinfo=UTC)
    monkeypatch.setattr(rules, "utcnow", lambda: real)
    monkeypatch.setenv("GIFTS_FAKE_TODAY", "2026-12-14")
    monkeypatch.delenv("HUB_ENV", raising=False)
    assert rules.effective_now(VILNIUS) == real  # prod: HUB_ENV is unset there
    assert rules.check_environment() is True
    monkeypatch.setenv("HUB_ENV", "prod")
    assert rules.effective_now(VILNIUS) == real
    monkeypatch.setenv("HUB_ENV", "staging")
    assert rules.check_environment() is False
    assert rules.local_date(rules.effective_now(VILNIUS), VILNIUS) == date(2026, 12, 14)
    monkeypatch.setenv("GIFTS_FAKE_TODAY", "2026-12-14T23:30")
    assert rules.effective_now(VILNIUS) == datetime(2026, 12, 14, 21, 30, tzinfo=UTC)
    monkeypatch.setenv("GIFTS_FAKE_TODAY", "soon")
    assert rules.effective_now(VILNIUS) == real


def test_unknown_zone_is_a_value_error() -> None:
    with pytest.raises(ValueError, match="unknown time zone"):
        rules.zone("Mars/Olympus")
