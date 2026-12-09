"""Shopping list, ticks, prefs, prices and availability."""

from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from homehub_fitness.models import ShoppingState
from tests.conftest import WEEK

API = "/api/fitness"


def shopping(client: TestClient, query: str = "") -> dict[str, Any]:
    r = client.get(f"{API}/shopping/{WEEK}{query}")
    assert r.status_code == 200, r.text
    out: dict[str, Any] = r.json()
    return out


def items(s: dict[str, Any]) -> list[dict[str, Any]]:
    return [i for sec in s["sections"] for i in sec["items"]]


def tick(client: TestClient, ing: str, ts: int, **body: Any) -> dict[str, Any]:
    r = client.put(f"{API}/shopping/{WEEK}/items/{ing}", json={"client_ts": ts} | body)
    assert r.status_code == 200, r.text
    out: dict[str, Any] = r.json()
    return out


def test_list_shape_and_order(ready: TestClient) -> None:
    s = shopping(ready)
    assert s["days"] == [1, 2, 3, 4, 5, 6, 7] and s["shop_id"] == "lidl"
    order = [
        "produce",
        "bakery",
        "meat-fish",
        "dairy-eggs",
        "dry",
        "cans-jars",
        "sauces-oils-spices",
        "frozen",
    ]
    ids = [sec["id"] for sec in s["sections"]]
    assert ids == [x for x in order if x in ids]
    for i in items(s):
        assert i["name_lt"] and i["name_en"]
        assert i["bought"] >= i["need"]
        assert sum(p["amount"] * p["count"] for p in i["packs"]) >= i["need"] or not i["packs"]
        assert i["price_source"] == "estimate"
    assert s["totals"]["items"] == len(items(s))
    assert all(c["buy_staple"] is False for c in s["cupboard"])
    assert [t["shop_id"] for t in s["shops"]] == sorted(
        [t["shop_id"] for t in s["shops"]],
        key=lambda x: next(t["total_eur"] for t in s["shops"] if t["shop_id"] == x),
    )
    assert all(t["leaflet_url"].startswith("https://") for t in s["shops"])


def test_ticks_are_idempotent_and_newest_wins(
    ready: TestClient, factory: sessionmaker[Session]
) -> None:
    ing = items(shopping(ready))[0]["ingredient_id"]
    tick(ready, ing, 10, checked=True, checked_amount=5000)
    tick(ready, ing, 10, checked=True, checked_amount=5000)
    stale = tick(ready, ing, 5, checked=False)
    assert stale["checked"] is True and stale["client_ts"] == 10
    with factory() as db:
        assert db.scalar(select(func.count()).select_from(ShoppingState)) == 1
    row = next(i for i in items(shopping(ready)) if i["ingredient_id"] == ing)
    assert row["checked"] is True
    assert (
        ready.put(f"{API}/shopping/{WEEK}/items/unobtainium", json={"client_ts": 1}).json()[
            "detail"
        ]["code"]
        == "unknown_ingredient"
    )


def test_need_grew_after_a_tick_unticks(ready: TestClient) -> None:
    first = items(shopping(ready))[0]
    tick(ready, first["ingredient_id"], 1, checked=True, checked_amount=first["need"] / 2)
    row = next(i for i in items(shopping(ready)) if i["ingredient_id"] == first["ingredient_id"])
    assert row["checked"] is False and row["grew_by"] > 0


def test_at_home_lowers_the_total_by_exactly_its_price_ac32(ready: TestClient) -> None:
    s = shopping(ready)
    three = items(s)[:3]
    for n, i in enumerate(three):
        tick(ready, i["ingredient_id"], n + 1, at_home=True)
    s2 = shopping(ready)
    drop = round(sum(i["price_eur"] for i in three), 2)
    assert round(s["totals"]["to_buy_eur"] - s2["totals"]["to_buy_eur"], 2) == drop
    assert s2["totals"]["at_home"] == 3 and len(s2["at_home"]) == 3
    assert ready.delete(f"{API}/shopping/{WEEK}/items").status_code == 204
    assert shopping(ready)["totals"]["at_home"] == 3  # clearing ticks keeps "at home"


def test_fewer_days_lower_quantities_and_prefs_are_remembered(ready: TestClient) -> None:
    full = {i["ingredient_id"]: i["need"] for i in items(shopping(ready))}
    part = shopping(ready, "?days=4,5,6,7")
    assert part["days"] == [4, 5, 6, 7]
    assert all(i["need"] <= full[i["ingredient_id"]] for i in items(part))
    assert part["totals"]["to_buy_eur"] < shopping(ready)["totals"]["to_buy_eur"]
    r = ready.put(f"{API}/shopping/{WEEK}/prefs", json={"shop_id": "maxima", "days": [6, 7]})
    assert r.json() == {"week": WEEK, "shop_id": "maxima", "days": [6, 7]}
    s = shopping(ready)
    assert s["shop_id"] == "maxima" and s["days"] == [6, 7]
    assert ready.get(f"{API}/shopping/{WEEK}?days=8").status_code == 422
    assert ready.get(f"{API}/shopping/{WEEK}?shop=aibe").json()["detail"]["code"] == "unknown_shop"


def test_a_huge_days_range_is_refused_before_it_is_built(ready: TestClient) -> None:
    """One request must not be able to allocate gigabytes.

    Measured as peak memory, not wall time: a busy gate machine made a 0.5 s
    clock limit flaky, while a 100M-element set would need gigabytes.
    """
    import tracemalloc

    for days in ("1-100000000", "0-7", "7-1", "1-7," * 20):
        tracemalloc.start()
        try:
            r = ready.get(f"{API}/shopping/{WEEK}?days={days}")
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        assert r.status_code == 422, days
        assert peak < 20 * 1024 * 1024, (days, peak)


def test_my_price_beats_the_estimate_everywhere_ac33(ready: TestClient) -> None:
    s = shopping(ready)
    row = max(items(s), key=lambda i: i["price_eur"])
    ing = row["ingredient_id"]
    plan_cost = ready.get(f"{API}/plans/{WEEK}").json()["summary"]["cost_eur"]
    unit = row["unit"]
    price = {
        "shop_id": "lidl",
        "price_eur": 0.5,
        "amount": 1000 if unit != "pcs" else 10,
        "unit": unit,
    }
    stored = ready.put(f"{API}/prices/{ing}", json=price)
    assert stored.status_code == 200
    s2 = shopping(ready)
    row2 = next(i for i in items(s2) if i["ingredient_id"] == ing)
    assert row2["price_source"] == "owner" and row2["price_eur"] < row["price_eur"]
    assert s2["totals"]["to_buy_eur"] < s["totals"]["to_buy_eur"]
    assert ready.get(f"{API}/plans/{WEEK}").json()["summary"]["cost_eur"] < plan_cost
    resolved = ready.get(f"{API}/prices/{ing}/resolved?shop_id=lidl").json()
    assert resolved["source"] == "owner" and resolved["chain"][0]["used"] is True
    listed = ready.get(f"{API}/prices").json()["items"]
    assert [p["ingredient_id"] for p in listed] == [ing]
    ready.put(f"{API}/prices/{ing}", json=price | {"price_eur": 0.6})  # replaces, never adds
    assert len(ready.get(f"{API}/prices").json()["items"]) == 1
    assert ready.delete(f"{API}/prices/{ing}?shop_id=lidl").status_code == 204
    assert ready.delete(f"{API}/prices/{ing}?shop_id=lidl").status_code == 404


def test_price_validation(ready: TestClient) -> None:
    bad_unit = ready.put(
        f"{API}/prices/chicken-breast",
        json={"shop_id": None, "price_eur": 7, "amount": 1, "unit": "pcs"},
    )
    assert bad_unit.status_code == 422
    r = ready.put(
        f"{API}/prices/unobtainium",
        json={"shop_id": None, "price_eur": 7, "amount": 1, "unit": "g"},
    )
    assert r.json()["detail"]["code"] == "unknown_ingredient"
    r = ready.put(
        f"{API}/prices/chicken-breast",
        json={"shop_id": "aibe", "price_eur": 7, "amount": 1000, "unit": "g"},
    )
    assert r.json()["detail"]["code"] == "unknown_shop"
    assert (
        ready.put(
            f"{API}/prices/chicken-breast", json={"price_eur": -1, "amount": 1, "unit": "g"}
        ).status_code
        == 422
    )


def test_not_at_this_shop_is_priced_elsewhere(ready: TestClient) -> None:
    ing = items(shopping(ready))[0]["ingredient_id"]
    r = ready.put(f"{API}/availability/{ing}/lidl", json={"available": False})
    assert r.json()["available"] is False
    s = shopping(ready)
    lidl = next(t for t in s["shops"] if t["shop_id"] == "lidl")
    assert lidl["elsewhere"] == 1
    assert next(i for i in items(s) if i["ingredient_id"] == ing)["available"] is False
    assert ready.delete(f"{API}/availability/{ing}/lidl").status_code == 204
    assert ready.delete(f"{API}/availability/{ing}/lidl").status_code == 404
    bad = ready.put(f"{API}/availability/{ing}/aibe", json={"available": True})
    assert bad.json()["detail"]["code"] == "unknown_shop"


def test_week_without_a_plan_has_nothing_to_buy(ready: TestClient) -> None:
    s = ready.get(f"{API}/shopping/2026-W51").json()
    assert s["has_plan"] is False and s["sections"] == [] and s["totals"]["to_buy_eur"] == 0


def test_the_rows_add_up_to_the_total_to_the_cent(ready: TestClient) -> None:
    for days in ("", "?days=4,5,6,7"):
        s = shopping(ready, days)
        rows = [i["price_eur"] for i in items(s) if i["need"] > 0]
        rows += [i["price_eur"] for i in s["cupboard"] if i["price_eur"] is not None]
        assert round(sum(rows), 2) == s["totals"]["to_buy_eur"]
