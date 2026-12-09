"""A catalog upgrade never clobbers user data."""

import json
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from homehub.app import create_app
from homehub.core.config import Settings

from homehub_fitness.catalog.loader import DATA_DIR
from tests.conftest import EXAMPLE, FITNESS, WEEK, Clock, login

API = "/api/fitness"


def cells(plan: dict[str, Any]) -> list[tuple[str, str, str, float]]:
    return [
        (d["date"], e["slot"], e["recipe_id"], e["portion"])
        for d in plan["days"]
        for e in d["entries"]
    ]


def app_client(settings: Settings, clock: Clock) -> TestClient:
    app = create_app(settings, eps=[FITNESS])
    app.state.fitness_clock = lambda: clock.today
    app.state.fitness_now = lambda: clock.now
    return login(TestClient(app))


def test_v2_catalog_keeps_plans_logs_and_owner_prices(
    settings: Settings, clock: Clock, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HUB_FITNESS_PLAN_ITERATIONS", "100")

    v1 = app_client(settings, clock)
    body = v1.post(f"{API}/setup", json=EXAMPLE).json()
    plan_v1 = body["plans"][0]
    dinner = plan_v1["days"][1]["entries"][-1]["recipe_id"]
    v1.put(
        f"{API}/logs/2026-11-30/breakfast",
        json={"status": "eaten", "client_id": "l1", "client_ts": 1},
    )
    log_v1 = v1.get(f"{API}/today").json()["meals"][0]["log"]
    v1.put(
        f"{API}/prices/chicken-breast",
        json={"shop_id": "lidl", "price_eur": 7.29, "amount": 1000, "unit": "g"},
    )
    prices_v1 = v1.get(f"{API}/prices").json()
    v1.close()

    folder = tmp_path / "catalog-v2"
    shutil.copytree(DATA_DIR, folder)
    meta = json.loads((folder / "meta.json").read_text())
    meta["catalog_version"] = "2099.1.1"
    (folder / "meta.json").write_text(json.dumps(meta))
    recipes = json.loads((folder / "recipes.json").read_text())
    for r in recipes:
        if r["id"] == dinner:
            r["retired"] = True
    (folder / "recipes.json").write_text(json.dumps(recipes, ensure_ascii=False))
    ingredients = json.loads((folder / "ingredients.json").read_text())
    for i in ingredients:
        if i["id"] == "chicken-breast":
            i["price"]["min"], i["price"]["max"] = 20.0, 22.0
    (folder / "ingredients.json").write_text(json.dumps(ingredients, ensure_ascii=False))
    monkeypatch.setenv("HUB_FITNESS_CATALOG_DIR", str(folder))

    v2 = app_client(settings, clock)
    assert v2.get(f"{API}/catalog/meta").json()["catalog_version"] == "2099.1.1"
    plan_v2 = v2.get(f"{API}/plans/{WEEK}").json()
    assert cells(plan_v2) == cells(plan_v1)
    retired = [e for d in plan_v2["days"] for e in d["entries"] if e["recipe_id"] == dinner]
    assert retired and all(e["retired"] for e in retired)
    assert v2.get(f"{API}/today").json()["meals"][0]["log"] == log_v1
    assert v2.get(f"{API}/prices").json() == prices_v1
    resolved = v2.get(f"{API}/prices/chicken-breast/resolved?shop_id=lidl").json()
    assert (resolved["source"], resolved["unit_price_eur"]) == ("owner", 7.29)
    page = v2.get(f"{API}/recipes/{dinner}").json()
    assert page["recipe"]["retired"] is True
    assert all(r["id"] != dinner for r in v2.get(f"{API}/recipes").json()["items"])
    regenerated = v2.post(f"{API}/plans/{WEEK}/generate", json={}).json()
    assert all(
        e["recipe_id"] != dinner or e["locked"]
        for d in regenerated["days"]
        for e in d["entries"]
        if d["date"] > "2026-11-30"
    )
    v2.close()


def _food_before_tidy(folder: Path) -> None:
    """Catalog 2026.11.1 as shipped: one beetroot id with a cooked pack, cubes free of allergens."""

    def edit(name: str, change: Callable[[Any], object]) -> None:
        path = folder / f"{name}.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        change(data)
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    def ingredients(d: list[dict[str, Any]]) -> None:
        d[:] = [i for i in d if i["id"] != "beetroot-cooked"]
        for i in d:
            if i["id"] == "beetroot":
                i["packs"] = [{"amount": 500, "label": "500 g cooked, vacuum"}] + i["packs"]
            if i["id"] in ("bouillon-veg", "bouillon-chicken"):
                i["groups"] = [g for g in i["groups"] if g not in ("dairy", "gluten")]

    def recipes(d: list[dict[str, Any]]) -> None:
        for r in d:
            for item in r["ingredients"]:
                if item["id"] == "beetroot-cooked":
                    item["id"] = "beetroot"

    edit("meta", lambda d: d.update(catalog_version="2026.11.1"))
    edit("ingredients", ingredients)
    edit("recipes", recipes)
    edit("ids.lock", lambda d: d["ingredients"].remove("beetroot-cooked"))


def _shelf(shop: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {i["ingredient_id"]: i for s in shop["sections"] for i in s["items"]}


def test_food_tidy_keeps_old_plans_logs_and_ticks_food05(
    settings: Settings, clock: Clock, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Catalog 2026.12.1: beets split, stock cubes gained gluten and dairy."""
    monkeypatch.setenv("HUB_FITNESS_PLAN_ITERATIONS", "100")
    old = tmp_path / "catalog-2026.11.1"
    shutil.copytree(DATA_DIR, old)
    _food_before_tidy(old)
    monkeypatch.setenv("HUB_FITNESS_CATALOG_DIR", str(old))

    v1 = app_client(settings, clock)
    assert v1.get(f"{API}/catalog/meta").json()["catalog_version"] == "2026.11.1"
    version = v1.post(f"{API}/setup", json=EXAMPLE).json()["plans"][0]["version"]
    v1.patch(
        f"{API}/plans/{WEEK}/entries/2026-12-01/dinner",
        json={"plan_version": version, "recipe_id": "saltibarsciai"},
    ).raise_for_status()
    v1.put(
        f"{API}/logs/2026-11-30/breakfast",
        json={"status": "eaten", "client_id": "l1", "client_ts": 1},
    ).raise_for_status()
    shelf_v1 = _shelf(v1.get(f"{API}/shopping/{WEEK}").json())
    assert "beetroot" in shelf_v1 and "beetroot-cooked" not in shelf_v1
    v1.put(
        f"{API}/shopping/{WEEK}/items/beetroot",
        json={"checked": True, "checked_amount": shelf_v1["beetroot"]["need"], "client_ts": 2},
    ).raise_for_status()
    plan_v1 = v1.get(f"{API}/plans/{WEEK}").json()
    log_v1 = v1.get(f"{API}/today").json()["meals"][0]["log"]
    v1.close()

    monkeypatch.delenv("HUB_FITNESS_CATALOG_DIR")
    v2 = app_client(settings, clock)
    assert v2.get(f"{API}/catalog/meta").json()["catalog_version"] == "2026.12.1"
    lock_v1 = json.loads((old / "ids.lock.json").read_text())
    lock_v2 = json.loads((DATA_DIR / "ids.lock.json").read_text())
    for kind, ids in lock_v1.items():
        assert set(ids) <= set(lock_v2[kind]), kind  # nothing renamed or removed
    assert set(lock_v2["ingredients"]) - set(lock_v1["ingredients"]) == {"beetroot-cooked"}
    plan_v2 = v2.get(f"{API}/plans/{WEEK}").json()
    assert cells(plan_v2) == cells(plan_v1)
    assert plan_v2["version"] == plan_v1["version"]
    assert v2.get(f"{API}/today").json()["meals"][0]["log"] == log_v1
    shelf_v2 = _shelf(v2.get(f"{API}/shopping/{WEEK}").json())
    cooked = shelf_v2["beetroot-cooked"]
    assert cooked["need"] == shelf_v1["beetroot"]["need"] and not cooked["checked"]
    assert cooked["used_in"] == shelf_v1["beetroot"]["used_in"]
    raw = shelf_v2["beetroot"]  # the old tick stays, shown as no longer needed
    assert raw["checked"] and raw["no_longer_needed"] and raw["price_eur"] == 0
    page = v2.get(f"{API}/recipes/saltibarsciai").json()
    assert "beetroot-cooked" in {i["id"] for i in page["ingredients"]}
    v2.close()
