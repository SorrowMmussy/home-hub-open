"""Every route needs the core login (401), and users never see each other's data."""

import re

import pytest
from fastapi.testclient import TestClient

from tests.conftest import OTHER, WEEK, login
from tests.test_module import ROUTES

API = "/api/fitness"
SAMPLE = {
    "day": "2026-11-30", "slot": "lunch", "log_id": "1", "week": WEEK, "recipe_id": "lentil-soup",
    "exercise_id": "plank", "ingredient_id": "salt", "shop_id": "lidl", "slot_id": "1",
    "workout_id": "1", "we_id": "1", "client_id": "x", "sid": "1", "member_id": "1",
    "chat_id": "-100", "activity_id": "1",
}  # fmt: skip


@pytest.mark.parametrize(("method", "path"), sorted(ROUTES))
def test_anonymous_requests_get_401(anon: TestClient, method: str, path: str) -> None:
    url = API + re.sub(r"\{(\w+)\}", lambda m: SAMPLE[m.group(1)], path)
    r = anon.request(method, url, json={})
    assert r.status_code == 401, (method, url, r.status_code)


def test_users_are_isolated(ready: TestClient) -> None:
    w = ready.post(f"{API}/workouts", json={"date": "2026-11-30", "client_id": "w1"}).json()
    ready.post("/api/auth/logout")
    login(ready, OTHER)
    assert ready.get(f"{API}/profile").json() == {"profile": None}
    assert ready.get(f"{API}/today").json()["profile"] is None
    assert ready.get(f"{API}/plans/{WEEK}").status_code == 409
    r = ready.post(f"{API}/setup", json={**__import__("tests.conftest").conftest.EXAMPLE})
    assert r.status_code == 201
    assert ready.get(f"{API}/workouts/{w['id']}").status_code == 404
    # Client ids are per user: bob's "w1" is his own session, not a clash with alice's.
    mine = ready.post(f"{API}/workouts", json={"date": "2026-11-30", "client_id": "w1"})
    assert mine.status_code == 201 and mine.json()["id"] != w["id"]


def _set(w: dict[str, object], cid: str) -> dict[str, object]:
    we = w["exercises"][0]  # type: ignore[index]
    return {"workout_exercise_id": we["id"], "set_index": 0, "weight_kg": 40, "reps": 8,
            "done": True, "client_ts": 1}  # fmt: skip


def test_another_user_cannot_claim_my_set_ids(ready: TestClient) -> None:
    """Server-made set ids are guessable; bob using one first must not block alice (R2)."""
    w = ready.post(f"{API}/workouts", json={"date": "2026-11-30", "client_id": "wa"}).json()
    cid = f"{w['id']}:{w['exercises'][0]['id']}:0"
    ready.post("/api/auth/logout")
    login(ready, OTHER)
    ready.post(f"{API}/setup", json={**__import__("tests.conftest").conftest.EXAMPLE})
    wb = ready.post(f"{API}/workouts", json={"date": "2026-11-30", "client_id": "wb"}).json()
    assert ready.put(f"{API}/workouts/{wb['id']}/sets/{cid}", json=_set(wb, cid)).status_code == 200
    ready.post("/api/auth/logout")
    login(ready)
    r = ready.put(f"{API}/workouts/{w['id']}/sets/{cid}", json=_set(w, cid))
    assert r.status_code == 200, r.text
    assert ready.delete(f"{API}/workouts/{w['id']}/sets/{cid}").status_code == 204


def test_a_reused_log_client_id_is_a_409_not_a_500(ready: TestClient) -> None:
    body = {"status": "skipped", "client_id": "L1", "client_ts": 1}
    assert ready.put(f"{API}/logs/2026-11-30/breakfast", json=body).status_code == 200
    r = ready.put(f"{API}/logs/2026-11-30/lunch", json=body)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "conflict"
    ready.post("/api/auth/logout")
    login(ready, OTHER)
    ready.post(f"{API}/setup", json={**__import__("tests.conftest").conftest.EXAMPLE})
    assert ready.put(f"{API}/logs/2026-11-30/breakfast", json=body).status_code == 200
