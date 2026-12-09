"""Imported Maxima prices through the API: own prices win, a fetched price
older than 14 days falls back, one row a day, and the data behind where each price and total
comes from. Synthetic prices, no network: the rows are
written with ``services/prices_import.save`` as the weekly job does after a fetch.
"""

from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from homehub_fitness.catalog.loader import default_catalog
from homehub_fitness.importers.base import PriceObservation
from homehub_fitness.models import PriceRow
from homehub_fitness.services import account, prices_import
from tests.conftest import TODAY, WEEK, Clock
from tests.family import member_id_of

API = "/api/fitness"
NOW = TODAY  # the import ran on the Monday of the week
RAN_AT = datetime(2026, 11, 30, 6, 10)


def shopping(client: TestClient, shop: str = "maxima") -> dict[str, Any]:
    r = client.get(f"{API}/shopping/{WEEK}?shop={shop}")
    assert r.status_code == 200, r.text
    out: dict[str, Any] = r.json()
    return out


def items(s: dict[str, Any]) -> list[dict[str, Any]]:
    return [i for sec in s["sections"] for i in sec["items"]]


def observation(ingredient_id: str, on: date = NOW, factor: float = 0.9) -> PriceObservation:
    """A made-up Maxima price: the catalog midpoint times ``factor``, for a 1 kg (l, 10 pc) pack."""
    ing = default_catalog().ingredients[ingredient_id]
    unit_price = round(ing.price.mid * factor, 2)
    amount = 10.0 if ing.unit == "pcs" else 1000.0
    price = round(unit_price * amount / ing.price_divisor, 2)
    return PriceObservation(
        ingredient_id, "maxima", price, amount, ing.unit, unit_price, on,
        url=f"https://barbora.lt/p/test-{ingredient_id}",
    )  # fmt: skip


def save(factory: sessionmaker[Session], obs: list[PriceObservation]) -> int:
    with factory() as db:
        n = prices_import.save(db, "barbora", obs, RAN_AT)
        db.commit()
    return n


def imported(factory: sessionmaker[Session]) -> list[PriceRow]:
    with factory() as db:
        rows = db.scalars(select(PriceRow).where(PriceRow.user_id.is_(None))).all()
        db.expunge_all()
        return list(rows)


# --- data: a list priced by fetched Maxima prices says so ------------------------------


def test_a_fetched_price_prices_the_maxima_list_and_says_where_from(
    ready: TestClient, factory: sessionmaker[Session]
) -> None:
    before = shopping(ready)
    assert before["totals"] | {"to_buy_eur": 0} == before["totals"] | {
        "to_buy_eur": 0, "estimate": True, "own_prices": 0, "observed_prices": 0,
        "observed_on": None,
    }  # fmt: skip
    rows = items(before)
    first = rows[0]["ingredient_id"]
    save(factory, [observation(first)])
    mixed = shopping(ready)
    row = next(i for i in items(mixed) if i["ingredient_id"] == first)
    assert (row["price_source"], row["price_as_of"]) == ("observed", NOW.isoformat())
    assert mixed["totals"]["estimate"] is True  # the others are estimates: the total keeps ≈
    assert (mixed["totals"]["observed_prices"], mixed["totals"]["observed_on"]) == (1, "2026-11-30")
    assert mixed["totals"]["own_prices"] == 0  # a fetched price is not "yours"
    save(factory, [observation(i["ingredient_id"]) for i in rows])
    every = shopping(ready)
    assert {i["price_source"] for i in items(every)} == {"observed"}
    assert every["totals"]["estimate"] is False
    assert every["totals"]["observed_prices"] == every["totals"]["items"] == len(rows)
    assert every["totals"]["estimate_share"] == 0.0
    assert every["totals"]["to_buy_eur"] < before["totals"]["to_buy_eur"]  # 0.9 of the midpoint
    assert sum(i["price_eur"] for i in items(every)) == every["totals"]["to_buy_eur"]


def test_other_shops_keep_their_estimates(
    ready: TestClient, factory: sessionmaker[Session]
) -> None:
    lidl = shopping(ready, "lidl")
    save(factory, [observation(i["ingredient_id"]) for i in items(shopping(ready))])
    again = shopping(ready, "lidl")
    assert {i["price_source"] for i in items(again)} == {"estimate"}
    assert again["totals"] == lidl["totals"]
    shops = {s["shop_id"]: s["total_eur"] for s in again["shops"]}
    assert shops["lidl"] == lidl["totals"]["to_buy_eur"]
    assert shops["maxima"] < {s["shop_id"]: s["total_eur"] for s in lidl["shops"]}["maxima"]


def test_the_plan_summary_and_recipes_say_when_maxima_was_checked(
    ready: TestClient, factory: sessionmaker[Session]
) -> None:
    assert ready.put(f"{API}/shopping/{WEEK}/prefs", json={"shop_id": "maxima"}).status_code == 200
    summary = ready.get(f"{API}/plans/{WEEK}").json()["summary"]
    assert (summary["estimate"], summary["observed_prices"], summary["observed_on"]) == (
        True, 0, None
    )  # fmt: skip
    c = default_catalog()
    priced = [i.id for i in c.ingredients.values() if not i.staple and not i.retired]
    save(factory, [observation(i) for i in priced])
    summary = ready.get(f"{API}/plans/{WEEK}").json()["summary"]
    assert (summary["estimate"], summary["observed_on"]) == (False, "2026-11-30")
    assert summary["observed_prices"] == summary["items_to_buy"] and summary["own_prices"] == 0
    listing = ready.get(f"{API}/recipes?week={WEEK}").json()
    assert listing["shop_id"] == "maxima" and listing["items"]
    for r in listing["items"]:
        assert (r["cost_is_estimate"], r["cost_checked_on"]) == (False, "2026-11-30"), r["id"]
    recipe = listing["items"][0]["id"]
    page = ready.get(f"{API}/recipes/{recipe}?week={WEEK}").json()
    assert (page["cost_is_estimate"], page["cost_checked_on"], page["shop_id"]) == (
        False, "2026-11-30", "maxima"
    )  # fmt: skip


def test_a_recipe_priced_by_estimates_has_no_checked_date(ready: TestClient) -> None:
    listing = ready.get(f"{API}/recipes").json()
    assert all(r["cost_checked_on"] is None and r["cost_is_estimate"] for r in listing["items"])
    page = ready.get(f"{API}/recipes/{listing['items'][0]['id']}").json()
    assert page["cost_checked_on"] is None and page["shop_id"] == "lidl"


# --- your own prices win; an old fetched price falls back ------------------------------


def test_your_own_price_beats_a_fetched_one(
    ready: TestClient, factory: sessionmaker[Session]
) -> None:
    ing = items(shopping(ready))[0]
    ing_id, unit = ing["ingredient_id"], ing["unit"]
    save(factory, [observation(ing_id)])
    amount = 10 if unit == "pcs" else 1000
    mine = {"shop_id": "maxima", "price_eur": 0.5, "amount": amount, "unit": unit}
    assert ready.put(f"{API}/prices/{ing_id}", json=mine).status_code == 200
    row = next(i for i in items(shopping(ready)) if i["ingredient_id"] == ing_id)
    assert row["price_source"] == "owner"
    resolved = ready.get(f"{API}/prices/{ing_id}/resolved?shop_id=maxima").json()
    assert [(s["step"], s["used"]) for s in resolved["chain"]] == [
        ("owner_shop", True), ("owner_any", False), ("observed", False), ("estimate", False)
    ]  # fmt: skip
    assert resolved["chain"][2]["value"] is not None  # the fetched one was there, and lost
    assert ready.delete(f"{API}/prices/{ing_id}?shop_id=maxima").status_code == 204
    anywhere = mine | {"shop_id": None}
    assert ready.put(f"{API}/prices/{ing_id}", json=anywhere).status_code == 200
    row = next(i for i in items(shopping(ready)) if i["ingredient_id"] == ing_id)
    assert row["price_source"] == "owner"  # "any shop" beats a fetched shop price too


def test_a_fetched_price_older_than_14_days_falls_back_to_the_estimate(
    ready: TestClient, factory: sessionmaker[Session], clock: Clock
) -> None:
    ing_id = items(shopping(ready))[0]["ingredient_id"]
    save(factory, [observation(ing_id)])
    url = f"{API}/prices/{ing_id}/resolved?shop_id=maxima"
    clock.set(NOW + timedelta(days=14))
    assert ready.get(url).json()["source"] == "observed"  # 14 days: still good
    clock.set(NOW + timedelta(days=15))
    assert ready.get(url).json()["source"] == "estimate"
    assert ready.get(f"{url}&date=2026-12-01").json()["source"] == "observed"  # asked for its day
    assert ready.get(f"{url}&date=2026-11-29").json()["source"] == "estimate"  # before it


def test_a_promotion_counts_until_its_end(
    ready: TestClient, factory: sessionmaker[Session], clock: Clock
) -> None:
    ing_id = items(shopping(ready))[0]["ingredient_id"]
    promo = observation(ing_id, factor=0.7)
    ends = date(2026, 12, 2)
    save(factory, [PriceObservation(**(promo.__dict__ | {"is_promo": True, "valid_to": ends}))])
    url = f"{API}/prices/{ing_id}/resolved?shop_id=maxima"
    clock.set(ends)
    assert ready.get(url).json()["source"] == "observed"
    clock.set(ends + timedelta(days=1))
    assert ready.get(url).json()["source"] == "estimate"


# --- one row a day; owner rows never touched -------------------------------------------


def test_a_second_run_on_one_day_replaces_and_a_new_day_adds(
    ready: TestClient, factory: sessionmaker[Session]
) -> None:
    ids = [i["ingredient_id"] for i in items(shopping(ready))][:5]
    ing = default_catalog().ingredients[ids[0]]
    mine = {"shop_id": "maxima", "price_eur": 0.5, "amount": 1000, "unit": ing.unit}
    mine["amount"] = 10 if ing.unit == "pcs" else 1000
    assert ready.put(f"{API}/prices/{ids[0]}", json=mine).status_code == 200
    with factory() as db:
        owner_before = [
            (r.id, r.price_eur, r.observed_on)
            for r in db.scalars(select(PriceRow).where(PriceRow.source == "owner"))
        ]
    assert save(factory, [observation(i) for i in ids]) == 5
    assert save(factory, [observation(i, factor=0.8) for i in ids]) == 5  # same day: replaced
    rows = imported(factory)
    assert len(rows) == 5 and {r.source for r in rows} == {"import:barbora"}
    first = next(r for r in rows if r.ingredient_id == ids[1])
    assert first.unit_price_eur == Decimal(f"{observation(ids[1], factor=0.8).unit_price_eur:.4f}")
    assert save(factory, [observation(i, on=NOW + timedelta(days=7)) for i in ids[:2]]) == 2
    assert len(imported(factory)) == 7  # a new day is a new row; history stays
    with factory() as db:
        owner_after = [
            (r.id, r.price_eur, r.observed_on)
            for r in db.scalars(select(PriceRow).where(PriceRow.source == "owner"))
        ]
        assert db.scalar(select(func.count()).select_from(PriceRow)) == 8
    assert owner_after == owner_before and len(owner_after) == 1


def test_a_run_saves_one_row_per_key_even_if_a_page_repeats(
    factory: sessionmaker[Session],
) -> None:
    twice = [observation("eggs", factor=0.8), observation("eggs", factor=0.85)]
    assert save(factory, twice) == 1
    (row,) = imported(factory)
    assert row.unit_price_eur == Decimal(f"{twice[1].unit_price_eur:.4f}")
    assert (row.user_id, row.shop_id, row.observed_on) == (None, "maxima", NOW)


def test_a_source_name_is_a_short_word(factory: sessionmaker[Session]) -> None:
    with factory() as db, pytest.raises(ValueError):
        prices_import.save(db, "Barbora; drop", [observation("eggs")], RAN_AT)
    assert prices_import.source_tag("barbora") == "import:barbora"


def test_last_import_counts_only(factory: sessionmaker[Session]) -> None:
    with factory() as db:
        assert prices_import.last(db, "barbora") == {"saved_on": None, "prices": 0}
    save(factory, [observation("eggs"), observation("milk")])
    save(factory, [observation("eggs", on=NOW - timedelta(days=7))])
    with factory() as db:
        assert prices_import.last(db, "barbora") == {"saved_on": "2026-11-30", "prices": 2}


def test_export_and_wipe_never_see_the_module_prices(
    ready: TestClient, factory: sessionmaker[Session], app: FastAPI
) -> None:
    save(factory, [observation("eggs")])
    ing = default_catalog().ingredients["eggs"]
    mine = {"shop_id": "maxima", "price_eur": 2.5, "amount": 10, "unit": ing.unit}
    assert ready.put(f"{API}/prices/eggs", json=mine).status_code == 200
    tables = ready.get(f"{API}/export").json()["tables"]
    assert [r["source"] for r in tables["fitness_prices"]] == ["owner"]
    member = member_id_of(app, "alice")
    assert member is not None
    with factory() as db:
        account.delete_all(app.state.fitness_runtime.ctx_for(db, member, today=TODAY))
        db.commit()
        assert db.scalar(select(func.count()).select_from(PriceRow)) == 1
    assert [r.source for r in imported(factory)] == ["import:barbora"]
