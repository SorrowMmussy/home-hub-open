"""Meal plans: generate, regenerate, undo, edits, alternatives."""

from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.conftest import EXAMPLE, WEEK, Clock

API = "/api/fitness"


def plan(client: TestClient, week: str = WEEK) -> dict[str, Any]:
    out: dict[str, Any] = client.get(f"{API}/plans/{week}").json()
    return out


def cells(p: dict[str, Any]) -> dict[tuple[str, str], tuple[str, float, str]]:
    return {
        (d["date"], e["slot"]): (e["recipe_id"], e["portion"], e["kind"])
        for d in p["days"]
        for e in d["entries"]
    }


def patch(client: TestClient, version: int, date: str, slot: str, **body: Any) -> Any:
    return client.patch(
        f"{API}/plans/{WEEK}/entries/{date}/{slot}", json={"plan_version": version} | body
    )


def test_empty_week_and_range_rules(ready: TestClient) -> None:
    empty = plan(ready, "2026-W51")
    weeks = {"first": "2026-W49", "last": "2026-W53"}  # the setup week to 4 weeks ahead
    assert empty == {"week": "2026-W51", "plan": None, "plan_from": "2026-12-14", "weeks": weeks}
    assert plan(ready)["weeks"] == weeks
    for week in ("2026-W47", "2027-W01"):  # W53 is 4 weeks ahead, W01 5
        r = ready.post(f"{API}/plans/{week}/generate", json={})
        assert r.status_code == 400 and r.json()["detail"]["code"] == "week_out_of_range"
    assert ready.post(f"{API}/plans/2026-W53/generate", json={}).status_code == 201
    assert ready.get(f"{API}/plans/2026-49").status_code == 422


def test_planning_needs_a_profile(client: TestClient) -> None:
    for r in (
        client.get(f"{API}/plans/{WEEK}"),
        client.post(f"{API}/plans/{WEEK}/generate", json={}),
        client.get(f"{API}/shopping/{WEEK}"),
        client.get(f"{API}/program"),
    ):
        assert r.status_code == 409 and r.json()["detail"]["code"] == "no_profile"


def test_regenerate_keeps_locked_and_logged_then_undo(ready: TestClient) -> None:
    first = plan(ready)
    v1 = first["version"]
    before = cells(first)
    patch(ready, v1, "2026-12-02", "dinner", locked=True)
    patch(ready, v1, "2026-12-05", "breakfast", locked=True)
    ready.put(
        f"{API}/logs/2026-11-30/breakfast",
        json={"status": "eaten", "client_id": "l1", "client_ts": 1},
    )
    locked = plan(ready)
    r = ready.post(f"{API}/plans/{WEEK}/generate", json={})
    assert r.status_code == 201
    second = r.json()
    assert second["version"] == v1 + 1 and second["seed"] == first["seed"] + 1
    after = cells(second)
    for key in (("2026-12-02", "dinner"), ("2026-12-05", "breakfast"), ("2026-11-30", "breakfast")):
        assert after[key] == before[key]
    assert after != before
    assert second["can_undo"]
    undone = ready.post(f"{API}/plans/{WEEK}/undo", json={"plan_version": second["version"]})
    assert undone.status_code == 200
    assert cells(undone.json()) == cells(locked) and undone.json()["version"] == v1
    stale = ready.post(f"{API}/plans/{WEEK}/undo", json={"plan_version": second["version"]})
    assert stale.status_code == 409 and stale.json()["detail"]["code"] == "plan_changed"


def test_generate_with_a_seed_is_reproducible(ready: TestClient) -> None:
    a = ready.post(f"{API}/plans/{WEEK}/generate", json={"seed": 7}).json()
    b = ready.post(f"{API}/plans/{WEEK}/generate", json={"seed": 7}).json()
    assert cells(a) == cells(b) and a["version"] + 1 == b["version"]


def test_swap_portion_lock_and_cook_fresh(ready: TestClient) -> None:
    p = plan(ready)
    v = p["version"]
    alts = ready.get(f"{API}/plans/{WEEK}/entries/2026-12-01/dinner/alternatives").json()["items"]
    assert 1 <= len(alts) <= 8
    fields = {"recipe_id", "kcal", "protein_g", "active_min", "reason", "delta_cost_eur"}
    assert fields <= set(alts[0])
    swapped = patch(ready, v, "2026-12-01", "dinner", recipe_id=alts[0]["recipe_id"]).json()
    assert cells(swapped)[("2026-12-01", "dinner")][0] == alts[0]["recipe_id"]
    portion = patch(ready, v, "2026-12-01", "dinner", portion=1.75).json()
    assert cells(portion)[("2026-12-01", "dinner")][1] == 1.75
    leftover = next((k for k, c in cells(portion).items() if c[2] == "leftover"), None)
    if leftover is not None:
        fresh = patch(ready, v, leftover[0], leftover[1], cook_fresh=True).json()
        assert cells(fresh)[leftover][2] == "cook"


def test_entry_errors(ready: TestClient) -> None:
    v = plan(ready)["version"]
    r = patch(ready, v + 1, "2026-12-01", "dinner", locked=True)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "plan_changed"
    r = patch(ready, v, "2026-12-01", "dinner", recipe_id="unobtainium")
    assert r.status_code == 400 and r.json()["detail"]["code"] == "unknown_recipe"
    assert patch(ready, v, "2026-12-01", "dinner", portion=0.6).status_code == 422
    assert patch(ready, v, "2026-12-01", "brunch", locked=True).status_code == 422
    r = ready.get(f"{API}/plans/2026-W51/entries/2026-12-14/dinner/alternatives")
    assert r.status_code == 404 and r.json()["detail"]["code"] == "not_found"


def test_a_swap_that_breaks_the_diet_is_not_allowed(client: TestClient, setup_user: Any) -> None:
    setup_user(diet="vegetarian")
    v = plan(client)["version"]
    r = patch(client, v, "2026-12-01", "dinner", recipe_id="chili-con-carne")
    assert r.status_code == 400 and r.json()["detail"]["code"] == "not_allowed"
    alts = client.get(f"{API}/plans/{WEEK}/entries/2026-12-01/dinner/alternatives?limit=30")
    recipes = client.get(f"{API}/recipes").json()
    assert recipes["applied"]["diet"] == "vegetarian"
    assert all(r["diet"] == "vegetarian" for r in recipes["items"])
    veg = {r["id"] for r in recipes["items"]}
    assert {a["recipe_id"] for a in alts.json()["items"]} <= veg


def test_target_change_never_rewrites_a_plan_ac25(ready: TestClient, clock: Clock) -> None:
    before = plan(ready)
    clock.set(clock.today.replace(day=1, month=12))
    ready.put(f"{API}/profile", json=EXAMPLE | {"protein_g_per_kg": 2.2})
    after = plan(ready)
    assert cells(after) == cells(before)
    assert after["targets_changed_since"] == "2026-12-01"
    assert after["targets"] == before["targets"]


def test_plan_summary_matches_the_whole_week_shopping_list(ready: TestClient) -> None:
    p = plan(ready)
    shop = ready.get(f"{API}/shopping/{WEEK}?days=1-7&shop={p['shop_id']}").json()
    assert p["summary"]["cost_eur"] == shop["totals"]["to_buy_eur"]
    assert p["summary"]["items_to_buy"] == shop["totals"]["items"]
    assert p["summary"]["estimate"] is True


@pytest.mark.parametrize("meals", [2, 3, 5])
def test_other_meal_counts(client: TestClient, setup_user: Any, meals: int) -> None:
    body = setup_user(meals_per_day=meals)
    p = body["plans"][0]
    assert all(len(d["entries"]) == meals for d in p["days"])
    labels = {e["slot_label"] for d in p["days"] for e in d["entries"]}
    if meals == 5:
        assert {"Morning snack", "Afternoon snack"} <= labels


def test_week_keys_are_strict(ready: TestClient) -> None:
    """ "2026-W50\\n" made a second current plan for the same dates."""
    for week in ("2026-W50%0A", "%D9%A2%D9%A0%D9%A2%D9%A6-W49", "9999-W52"):
        assert ready.post(f"{API}/plans/{week}/generate", json={}).status_code == 422, week
        assert ready.get(f"{API}/shopping/{week}").status_code == 422, week
    assert ready.get(f"{API}/workouts/week?week=9999-W52").status_code == 422


def test_the_weeks_shop_prices_the_plan_too(ready: TestClient) -> None:
    """Switching the shop on Shopping changes the Meals cost and the next generation."""
    ready.put(f"{API}/shopping/{WEEK}/prefs", json={"shop_id": "rimi"})
    p = plan(ready)
    shop = ready.get(f"{API}/shopping/{WEEK}?days=1-7").json()
    assert p["shop_id"] == "rimi" == shop["shop_id"]
    assert p["summary"]["cost_eur"] == shop["totals"]["to_buy_eur"]
    again = ready.post(f"{API}/plans/{WEEK}/generate", json={"seed": 7})
    assert again.status_code == 201 and again.json()["shop_id"] == "rimi"
