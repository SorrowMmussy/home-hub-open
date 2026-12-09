"""Package rounding: table of needs x pack sets, loose items, ties."""

from dataclasses import replace

import pytest

from homehub_fitness.catalog.loader import default_catalog
from homehub_fitness.catalog.model import Ingredient, Pack
from homehub_fitness.engine.packs import buy


def item(packs: list[float], loose_step: float | None = None) -> Ingredient:
    base = default_catalog().ingredients["chicken-breast"]
    return replace(
        base,
        packs=tuple(Pack(a) for a in packs),
        sold_loose=loose_step is not None,
        loose_step=loose_step,
    )


@pytest.mark.parametrize(
    ("need", "prices", "packs", "cost"),
    [
        (850, {500: 4.0, 1000: 7.0}, ((1000, 1),), 7.0),
        (400, {500: 4.0, 1000: 7.0}, ((500, 1),), 4.0),
        (1400, {500: 4.0, 1000: 7.0}, ((1000, 1), (500, 1)), 11.0),
        (1400, {500: 3.0, 1000: 7.0}, ((500, 3),), 9.0),
        (1, {400: 2.0}, ((400, 1),), 2.0),
        (1200, {400: 2.0}, ((400, 3),), 6.0),
        (1201, {400: 2.0}, ((400, 4),), 8.0),
        (900, {300: 3.0, 450: 4.5, 900: 9.0}, ((900, 1),), 9.0),  # ties -> fewer packs
    ],
)
def test_cheapest_packs(
    need: float, prices: dict[float, float], packs: tuple[tuple[float, int], ...], cost: float
) -> None:
    b = buy(item(list(prices)), need, 7.0, prices)
    assert b.packs == packs
    assert b.cost == pytest.approx(cost)
    assert b.bought >= need
    assert b.leftover == pytest.approx(b.bought - need)


def test_tie_prefers_smaller_leftover_then_larger_pack() -> None:
    # 600 g: 2 x 300 (no leftover) vs 1 x 900 at the same price -> 2 x 300
    b = buy(item([300, 900]), 600, 0, {300: 3.0, 900: 6.0})
    assert b.packs == ((300, 2),)
    # 500 g: 1 x 500 vs 5 x 100 at the same price -> the larger pack
    b = buy(item([100, 500]), 500, 0, {100: 1.0, 500: 5.0})
    assert b.packs == ((500, 1),)


def test_loose_items_round_to_the_step() -> None:
    b = buy(item([1000], loose_step=100), 430, 2.0, {1000: 2.0})
    assert b.bought == 500
    assert b.cost == pytest.approx(1.0)
    assert b.packs == ()


def test_nothing_to_buy() -> None:
    b = buy(item([500]), 0, 7.0, {500: 3.5})
    assert (b.bought, b.cost, b.packs) == (0, 0, ())
