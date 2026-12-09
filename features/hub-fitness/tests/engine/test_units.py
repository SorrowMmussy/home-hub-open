"""Units: rounding bands, display text, Lithuanian collation, ISO weeks."""

from datetime import date

import pytest

from homehub_fitness.engine.units import (
    display_amount,
    floor_to,
    fold,
    format_amount,
    iso_week,
    lt_key,
    parse_week,
    round_to,
    week_days,
)


@pytest.mark.parametrize(
    ("amount", "unit", "shown"),
    [
        (3.4, "g", 3),
        (9.6, "g", 10),
        (12.4, "g", 10),
        (12.5, "g", 15),
        (97.4, "g", 95),
        (99.9, "g", 100),
        (104, "g", 100),
        (105, "g", 110),
        (999, "g", 1000),
        (1024, "g", 1000),
        (1025, "g", 1050),
        (2.4, "pcs", 2),
        (2.5, "pcs", 3),
        (0.3, "pcs", 1),
        (0, "g", 0),
        (0.2, "g", 1),
        (650, "ml", 650),
    ],
)
def test_display_amount_bands(amount: float, unit: str, shown: float) -> None:
    assert display_amount(amount, unit) == shown


def test_format_amount() -> None:
    assert format_amount(850, "g") == "850 g"
    assert format_amount(1200, "g") == "1.2 kg"
    assert format_amount(1000, "g") == "1 kg"
    assert format_amount(1500, "ml") == "1.5 l"
    assert format_amount(3, "pcs") == "3 pcs"
    assert format_amount(1, "pcs") == "1 pc"
    assert format_amount(2, "g", "salt") == "to taste"
    assert format_amount(5, "g", "salt") == "5 g"


def test_round_and_floor() -> None:
    assert round_to(2351.875, 10) == 2350
    assert round_to(2355, 10) == 2360
    assert round_to(172, 5) == 170
    assert floor_to(74.25, 2.5) == 72.5


def test_lithuanian_collation() -> None:
    words = [
        "Žuvis",
        "Česnakai",
        "Ąžuolas",
        "Agurkai",
        "Cukinija",
        "Yra",
        "Įdaras",
        "Šaltas",
        "Sūris",
        "Ėriena",
        "Ešeriai",
    ]
    ordered = sorted(words, key=lt_key)
    assert ordered == [
        "Agurkai",
        "Ąžuolas",
        "Cukinija",
        "Česnakai",
        "Ešeriai",
        "Ėriena",
        "Įdaras",
        "Yra",
        "Sūris",
        "Šaltas",
        "Žuvis",
    ]


def test_fold_is_accent_insensitive() -> None:
    assert fold("Vištienos krūtinėlė") == "vistienos krutinele"


def test_iso_weeks() -> None:
    assert iso_week(date(2026, 11, 30)) == "2026-W49"
    assert parse_week("2026-W49") == date(2026, 11, 30)
    assert week_days("2026-W53")[0] == date(2026, 12, 28)
    with pytest.raises(ValueError):
        parse_week("2026-49")


@pytest.mark.parametrize("week", ["2026-W50\n", "٢٠٢٦-W49", "9999-W52", "0001-W01", "1999-W52"])
def test_weeks_are_strict_ascii_and_within_the_years_the_app_uses(week: str) -> None:
    """A trailing newline or non-ASCII digits made a second plan key; far years overflowed."""
    with pytest.raises(ValueError):
        parse_week(week)
