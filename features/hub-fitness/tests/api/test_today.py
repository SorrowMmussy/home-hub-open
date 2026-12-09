"""Today, meal logs and weigh-ins."""

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from homehub_fitness.models import MealLog
from tests.conftest import WEEK, Clock

API = "/api/fitness"
DAY = "2026-11-30"


def log(client: TestClient, slot: str, ts: int, **body: object) -> dict[str, object]:
    payload = {"status": "eaten", "client_id": f"c-{slot}-{ts}", "client_ts": ts} | body
    r = client.put(f"{API}/logs/{DAY}/{slot}", json=payload)
    assert r.status_code == 200, r.text
    out: dict[str, object] = r.json()
    return out


def test_today_lists_the_plan_and_the_workout(ready: TestClient) -> None:
    t = ready.get(f"{API}/today").json()
    assert t["profile"] is True and t["plan_week"] == WEEK and t["has_plan"]
    assert [m["slot"] for m in t["meals"]] == ["breakfast", "lunch", "snack", "dinner"]
    assert all(m["status"] == "planned" for m in t["meals"])
    assert t["eaten"] == {"kcal": 0, "protein_g": 0, "fat_g": 0, "carbs_g": 0}
    assert t["workout"]["state"] == "planned" and t["workout"]["name"] == "Upper A"
    assert t["badges"] == {"progress": 0, "workouts": 0}


def test_ate_it_snapshots_the_planned_numbers(ready: TestClient) -> None:
    meal = ready.get(f"{API}/today").json()["meals"][0]
    out = log(ready, "breakfast", 1)
    assert (out["kcal"], out["protein_g"]) == (meal["kcal"], meal["protein_g"])
    assert out["recipe_id"] == meal["recipe_id"]
    t = ready.get(f"{API}/today").json()
    assert t["eaten"]["kcal"] == meal["kcal"] and t["meals"][0]["status"] == "eaten"


def test_something_else_replaces_the_planned_meal_ac14(ready: TestClient) -> None:
    out = log(ready, "lunch", 1, status="other", kcal=800, protein_g=30, label="Pizza")
    assert (out["kcal"], out["label"]) == (800, "Pizza")
    assert ready.get(f"{API}/today").json()["eaten"]["kcal"] == 800
    day = ready.get(f"{API}/plans/{WEEK}").json()["days"][0]
    lunch = next(e for e in day["entries"] if e["slot"] == "lunch")
    assert lunch["log"] == {"status": "other", "kcal": 800, "protein_g": 30}
    assert ready.delete(f"{API}/logs/{DAY}/lunch").status_code == 204
    assert ready.get(f"{API}/today").json()["eaten"]["kcal"] == 0
    assert ready.delete(f"{API}/logs/{DAY}/lunch").status_code == 404


def test_log_replays_are_idempotent_and_older_writes_lose(
    ready: TestClient, factory: sessionmaker[Session]
) -> None:
    log(ready, "dinner", 5, status="skipped")
    log(ready, "dinner", 5, status="skipped")
    stale = log(ready, "dinner", 3, status="other", kcal=999)
    assert stale["status"] == "skipped"
    with factory() as db:
        assert db.scalar(select(func.count()).select_from(MealLog)) == 1


def test_log_validation(ready: TestClient) -> None:
    bad = ready.put(
        f"{API}/logs/{DAY}/lunch", json={"status": "other", "client_id": "x", "client_ts": 1}
    )
    assert bad.status_code == 422
    assert (
        ready.put(
            f"{API}/logs/{DAY}/brunch", json={"status": "eaten", "client_id": "x", "client_ts": 1}
        ).status_code
        == 422
    )
    r = ready.put(
        f"{API}/logs/2026-12-14/lunch", json={"status": "eaten", "client_id": "y", "client_ts": 1}
    )
    assert r.status_code == 404 and r.json()["detail"]["code"] == "not_found"


def test_logging_needs_a_profile(client: TestClient) -> None:
    r = client.put(
        f"{API}/logs/{DAY}/lunch", json={"status": "skipped", "client_id": "x", "client_ts": 1}
    )
    assert r.status_code == 409 and r.json()["detail"]["code"] == "no_profile"


def test_extras_are_idempotent_on_client_id(
    ready: TestClient, factory: sessionmaker[Session]
) -> None:
    body = {"kcal": 250, "protein_g": 5, "label": "Cake", "client_id": "e1", "client_ts": 1}
    a = ready.post(f"{API}/logs/{DAY}/extras", json=body)
    b = ready.post(f"{API}/logs/{DAY}/extras", json=body)
    assert a.status_code == b.status_code == 201 and a.json()["id"] == b.json()["id"]
    t = ready.get(f"{API}/today").json()
    assert t["eaten"]["kcal"] == 250 and t["extras"][0]["slot_label"] == "Extra"
    assert ready.delete(f"{API}/logs/{DAY}/extras/{a.json()['id']}").status_code == 204
    assert ready.delete(f"{API}/logs/{DAY}/extras/{a.json()['id']}").status_code == 404


def test_weights_one_per_day(ready: TestClient, clock: Clock) -> None:
    assert ready.put(f"{API}/weights/{DAY}", json={"kg": 85.8}).json()["kg"] == 85.8
    second = ready.put(f"{API}/weights/{DAY}", json={"kg": 85.6}).json()
    assert second["kg"] == 85.6 and second["trend_kg"] == 85.6
    items = ready.get(f"{API}/weights").json()["items"]
    assert len(items) == 1
    assert ready.get(f"{API}/today").json()["weight"]["today_kg"] == 85.6
    future = ready.put(f"{API}/weights/2026-12-01", json={"kg": 85})
    assert future.status_code == 400 and future.json()["detail"]["code"] == "not_allowed"
    assert ready.put(f"{API}/weights/{DAY}", json={"kg": 20}).status_code == 422
    assert ready.delete(f"{API}/weights/{DAY}").status_code == 204
    assert ready.delete(f"{API}/weights/{DAY}").status_code == 404


def test_a_future_date_on_today_means_today(ready: TestClient) -> None:
    assert ready.get(f"{API}/today?date=2026-12-03").json()["date"] == DAY
    past = ready.get(f"{API}/today?date=2026-11-29").json()
    assert past["date"] == "2026-11-29" and past["meals"] == []
