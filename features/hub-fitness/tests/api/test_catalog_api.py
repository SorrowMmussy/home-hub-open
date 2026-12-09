"""Catalog reads: meta, ingredient search, recipe browser and page."""

from typing import Any

from fastapi.testclient import TestClient

from tests.conftest import WEEK

API = "/api/fitness"


def test_meta(client: TestClient) -> None:
    m = client.get(f"{API}/catalog/meta").json()
    assert m["catalog_version"] and m["prices_as_of"] == "2026-11-01"
    assert [s["id"] for s in m["sections"]][-1] == "frozen"
    assert {s["id"] for s in m["shops"]} == {"lidl", "maxima", "rimi", "iki", "norfa"}
    assert any(g["id"] == "seafood" for g in m["exclusion_groups"])


def test_ingredient_search_is_prefix_and_accent_insensitive(client: TestClient) -> None:
    hits = client.get(f"{API}/catalog/ingredients?q=vistien").json()["items"]
    assert any(i["id"] == "chicken-breast" for i in hits)
    assert client.get(f"{API}/catalog/ingredients?q=chick").json()["items"]
    assert len(client.get(f"{API}/catalog/ingredients").json()["items"]) == 30


def test_recipe_browser_filters_and_sorts(ready: TestClient) -> None:
    def ids(query: str) -> list[dict[str, Any]]:
        r = ready.get(f"{API}/recipes{query}")
        assert r.status_code == 200, r.text
        out: list[dict[str, Any]] = r.json()["items"]
        return out

    hp = ids("?f=high-protein&sort=protein")
    assert hp and all(r["protein_g"] >= 30 for r in hp)
    assert [r["protein_g"] for r in hp] == sorted([r["protein_g"] for r in hp], reverse=True)
    cheap = ids("?f=budget&sort=cost")
    assert all(r["cost_eur"] <= 1.5 for r in cheap)
    assert [r["cost_eur"] for r in cheap] == sorted(r["cost_eur"] for r in cheap)
    quick = ids("?max=15&type=breakfast,snack&sort=time")
    assert all(r["active_min"] <= 15 for r in quick)
    assert all({"breakfast", "snack"} & set(r["meal_types"]) for r in quick)
    assert all(r["fridge_days"] >= 1 for r in ids("?f=leftovers"))
    assert all("lt-classic" in r["tags"] for r in ids("?f=lt-classic"))
    assert ids("?q=saltibarsciai") or ids("?q=cold beet")
    assert ids(f"?slot=dinner&week={WEEK}")
    assert ready.get(f"{API}/recipes?f=vegan").status_code == 422
    assert ready.get(f"{API}/recipes?sort=random").status_code == 422


def test_recipe_page_from_a_plan_entry_ac22_ac27(ready: TestClient) -> None:
    plan = ready.get(f"{API}/plans/{WEEK}").json()
    entry = next(
        (d["date"], e)
        for d in plan["days"]
        for e in d["entries"]
        if e["kind"] == "cook" and e["feeds"]
    )
    day, e = entry
    page = ready.get(f"{API}/recipes/{e['recipe_id']}?entry={day}.{e['slot']}").json()
    assert page["portions"] == e["cook_portions"]
    assert page["cook_note"] and "lunch" in page["cook_note"]
    assert page["entry"]["status"] == "planned"
    staples = [i["staple"] for i in page["ingredients"]]
    assert staples == sorted(staples)  # the cupboard last
    page25 = ready.get(f"{API}/recipes/{e['recipe_id']}?portions=2.5").json()
    assert page25["portions"] == 2.5 and page25["cost_is_estimate"] is True
    assert page25["per_portion"]["kcal"] > 0
    assert ready.get(f"{API}/recipes/nope").status_code == 404
    assert ready.get(f"{API}/recipes/{e['recipe_id']}?portions=9").status_code == 422
    assert ready.get(f"{API}/recipes/{e['recipe_id']}?entry=junk").status_code == 422


def test_exercises(client: TestClient) -> None:
    home = client.get(f"{API}/exercises?equipment=bodyweight").json()["items"]
    assert home and all(x["equipment"] == ["none"] for x in home)
    squats = client.get(f"{API}/exercises?pattern=squat").json()["items"]
    assert squats and all(x["pattern"] == "squat" for x in squats)
    one = client.get(f"{API}/exercises/back-squat").json()
    assert one["exercise"]["step_kg"] == 2.5 and one["prefs"]["step_kg"] is None
    assert client.get(f"{API}/exercises/nope").status_code == 404
    assert client.get(f"{API}/exercises/nope/history").status_code == 404


def test_a_recipe_from_another_week_is_priced_at_that_weeks_shop(ready: TestClient) -> None:
    nxt = "2026-W50"
    assert ready.post(f"{API}/plans/{nxt}/generate", json={"seed": 3}).status_code == 201
    days = ready.get(f"{API}/plans/{nxt}").json()["days"]
    day, e = next((d["date"], e) for d in days for e in d["entries"] if e["kind"] == "cook")
    url = f"{API}/recipes/{e['recipe_id']}?entry={day}.{e['slot']}"
    costs = {}
    for shop in ("lidl", "rimi"):
        ready.put(f"{API}/shopping/{nxt}/prefs", json={"shop_id": shop})
        costs[shop] = ready.get(url).json()["cost_per_portion_eur"]
    assert costs["lidl"] != costs["rimi"]
