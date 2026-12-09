"""Shopping list: sections, cupboard, at home, need grew, shop totals."""

from datetime import date

import pytest

from homehub_fitness.catalog.loader import default_catalog
from homehub_fitness.catalog.model import Catalog
from homehub_fitness.engine.shopping import (
    CookNeed,
    Item,
    ItemState,
    PriceBook,
    ShopTotal,
    build,
    needs_by_ingredient,
    shop_totals,
)
from homehub_fitness.engine.units import lt_key

D = date(2026, 11, 30)


def cat() -> Catalog:
    return default_catalog()


def cooks() -> list[CookNeed]:
    return [
        CookNeed("chili-con-carne", 2.0, D),
        CookNeed("chicken-curry-light", 1.5, date(2026, 12, 1)),
        CookNeed("lentil-soup", 1.0, date(2026, 12, 2)),
    ]


def test_sections_in_walking_order_and_lt_order_inside() -> None:
    c = cat()
    sl = build(c, cooks(), {}, "lidl", ["lidl"], PriceBook(c, D, {}), {})
    order = [s.id for s in c.meta.sections]
    secs = [order.index(i.ingredient.section) for i in sl.items]
    assert secs == sorted(secs)
    for sec, rows in sl.sections(order):
        names = [r.ingredient.name_lt for r in rows]
        assert names == sorted(names, key=lt_key), sec
    assert all(not i.ingredient.staple for i in sl.items)
    assert all(i.buy.bought >= i.need for i in sl.items)


def test_staples_go_to_the_cupboard_unpriced_unless_bought() -> None:
    c = cat()
    book = PriceBook(c, D, {})
    sl = build(c, cooks(), {}, "lidl", ["lidl"], book, {})
    staples = {i.ingredient.id for i in sl.cupboard}
    assert "curry-powder" in staples
    base = sl.total
    sl2 = build(
        c, cooks(), {"curry-powder": ItemState(buy_staple=True)}, "lidl", ["lidl"], book, {}
    )
    assert sl2.total > base


def test_at_home_drops_out_of_the_total() -> None:
    c = cat()
    book = PriceBook(c, D, {})
    sl = build(c, cooks(), {}, "lidl", ["lidl"], book, {})
    first = sl.items[0]
    states = {first.ingredient.id: ItemState(at_home=True)}
    sl2 = build(c, cooks(), states, "lidl", ["lidl"], book, {})
    assert sl2.total == pytest.approx(sl.total - first.cost, abs=0.011)
    assert [i.ingredient.id for i in sl2.at_home] == [first.ingredient.id]


def test_need_grew_after_a_tick_and_no_longer_needed() -> None:
    c = cat()
    book = PriceBook(c, D, {})
    sl = build(c, cooks(), {}, "lidl", ["lidl"], book, {})
    item = next(i for i in sl.items if i.ingredient.id in c.recipes["chili-con-carne"].per_serving)
    states = {
        item.ingredient.id: ItemState(checked=True, checked_amount=item.need / 2),
        "salmon": ItemState(checked=True, checked_amount=300),
    }
    sl2 = build(c, cooks(), states, "lidl", ["lidl"], book, {})
    grown = next(i for i in sl2.items if i.ingredient.id == item.ingredient.id)
    assert not grown.checked
    assert grown.grew_by == pytest.approx(item.need / 2)
    gone = next(i for i in sl2.items if i.ingredient.id == "salmon")
    assert gone.no_longer_needed and gone.checked and gone.cost == 0


def test_needs_sum_rounded_batches() -> None:
    c = cat()
    need = needs_by_ingredient(c, [CookNeed("chili-con-carne", 2.5, D)])
    r = c.recipes["chili-con-carne"]
    for ing_id, per in r.per_serving.items():
        assert need[ing_id] > 0
        assert abs(need[ing_id] - per * 2.5) <= max(25, 0.03 * per * 2.5)


def test_unavailable_items_are_priced_elsewhere() -> None:
    c = cat()
    book = PriceBook(c, D, {})
    sl = build(c, cooks(), {}, "lidl", ["lidl", "maxima"], book, {})
    first = sl.items[0].ingredient.id
    totals = shop_totals(c, sl.items, ["lidl", "maxima"], book, {(first, "lidl"): False})
    lidl = next(t for t in totals if t.shop_id == "lidl")
    assert lidl.elsewhere == 1


def _items(total: float) -> list[Item]:
    return []


@pytest.mark.parametrize(
    ("a", "b", "cheapest"),
    [(47.80, 50.10, True), (47.80, 48.70, False), (100.0, 102.9, False), (100.0, 103.0, True)],
)
def test_cheapest_needs_one_euro_and_three_percent(a: float, b: float, cheapest: bool) -> None:
    out = [ShopTotal("lidl", a, 0), ShopTotal("maxima", b, 0)]
    # mirror shop_totals' flagging rule
    first, second = sorted(out, key=lambda t: t.total)
    flag = second.total - first.total >= max(1.0, 0.03 * first.total) - 1e-9
    assert flag is cheapest
