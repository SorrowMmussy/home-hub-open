"""Price resolution: each step wins in turn, staleness, season factor."""

from dataclasses import replace
from datetime import date

import pytest

from homehub_fitness.catalog.loader import default_catalog
from homehub_fitness.catalog.model import Pack
from homehub_fitness.engine.prices import (
    PriceObs,
    pack_price,
    resolve,
    season_factor,
    unit_price_from_pack,
)

D = date(2026, 11, 30)


def obs(shop: str | None, source: str, price: float, on: date = D, **kw: object) -> PriceObs:
    return PriceObs("chicken-breast", shop, source, price, on, **kw)  # type: ignore[arg-type]


def test_each_step_wins_in_turn() -> None:
    c = default_catalog()
    ing = c.ingredients["chicken-breast"]
    est = resolve(c, ing, "lidl", D, [])
    assert est.source == "estimate"
    assert est.unit_price == pytest.approx(ing.price.mid * 0.95)
    assert est.as_of == c.meta.prices_as_of
    observed = resolve(c, ing, "lidl", D, [obs("lidl", "import:barbora", 7.1)])
    assert (observed.source, observed.unit_price) == ("observed", 7.1)
    any_shop = resolve(
        c, ing, "lidl", D, [obs("lidl", "import:barbora", 7.1), obs(None, "owner", 7.5)]
    )
    assert (any_shop.source, any_shop.unit_price) == ("owner", 7.5)
    exact = resolve(
        c,
        ing,
        "lidl",
        D,
        [obs("lidl", "import:barbora", 7.1), obs(None, "owner", 7.5), obs("lidl", "owner", 7.29)],
    )
    assert (exact.source, exact.unit_price) == ("owner", 7.29)
    assert [s.used for s in exact.chain] == [True, False, False, False]


def test_newest_owner_price_wins_and_other_shops_do_not_apply() -> None:
    c = default_catalog()
    ing = c.ingredients["chicken-breast"]
    rows = [
        obs("lidl", "owner", 7.0, date(2026, 11, 1)),
        obs("lidl", "owner", 8.0),
        obs("maxima", "owner", 1.0),
    ]
    assert resolve(c, ing, "lidl", D, rows).unit_price == 8.0


def test_stale_or_expired_observations_are_ignored() -> None:
    c = default_catalog()
    ing = c.ingredients["chicken-breast"]
    stale = obs("lidl", "import:barbora", 5.0, date(2026, 11, 10))
    expired = obs("lidl", "import:barbora", 5.0, date(2026, 11, 28), valid_to=date(2026, 11, 29))
    other_shop = obs("maxima", "import:barbora", 5.0)
    assert resolve(c, ing, "lidl", D, [stale, expired, other_shop]).source == "estimate"


def test_season_factor_applies_only_out_of_snapshot_season() -> None:
    c = default_catalog()
    cuc = c.ingredients["cucumbers"]
    july = date(2027, 7, 15)
    assert cuc.seasonal_months and 7 in cuc.seasonal_months
    assert season_factor(c, cuc, july) == cuc.in_season_price_factor
    assert season_factor(c, cuc, D) == 1.0
    r = resolve(c, cuc, "maxima", july, [])
    assert r.unit_price == pytest.approx(cuc.price.mid * (cuc.in_season_price_factor or 1))


def test_pack_price_and_owner_unit_price() -> None:
    c = default_catalog()
    ing = c.ingredients["chicken-breast"]
    est = resolve(c, ing, "maxima", D, [])
    pack = Pack(500)
    assert pack_price(ing, pack, est) == round(est.unit_price * 0.5, 2)  # whole cents
    explicit = Pack(500, price_min=4.0, price_max=5.0)
    assert pack_price(ing, explicit, est) == pytest.approx(4.5)
    owner = resolve(c, ing, "maxima", D, [obs("maxima", "owner", 7.98)])
    assert pack_price(ing, explicit, owner) == pytest.approx(3.99)  # owner beats pack prices
    assert unit_price_from_pack(3.99, 500, "g") == pytest.approx(7.98)
    assert unit_price_from_pack(2.4, 10, "pcs") == pytest.approx(0.24)
    _ = replace(ing)
