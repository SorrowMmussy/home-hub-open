"""Profile, setup and targets."""

from collections.abc import Callable
from datetime import date
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from homehub_fitness.models import MealPlan, Profile, Program, Target
from homehub_fitness.services import plans
from tests.conftest import EXAMPLE, WEEK, Clock

API = "/api/fitness"


def test_profile_is_null_before_setup(client: TestClient) -> None:
    assert client.get(f"{API}/profile").json() == {"profile": None}
    assert client.get(f"{API}/today").json() == {"date": "2026-11-30", "profile": None}


def test_setup_creates_everything_in_one_go(
    client: TestClient, factory: sessionmaker[Session]
) -> None:
    r = client.post(f"{API}/setup", json=EXAMPLE)
    assert r.status_code == 201
    body = r.json()
    assert body["targets"] | {"fibre_g": 0} == {
        "kcal": 2350,
        "protein_g": 170,
        "fat_g": 70,
        "carbs_g": 260,
        "fibre_g": 0,
        "effective_from": "2026-11-30",
    }
    assert body["profile"]["age"] == 36 and body["profile"]["version"] == 1
    assert body["program"]["template"] == "upper_lower"
    assert [p["week"] for p in body["plans"]] == [WEEK]
    plan = body["plans"][0]
    assert len(plan["days"]) == 7 and all(len(d["entries"]) == 4 for d in plan["days"])
    assert plan["summary"]["cost_eur"] <= 55
    assert all(not d["flags"] for d in plan["days"])
    with factory() as db:
        assert db.scalar(select(func.count()).select_from(Target)) == 1
        assert db.scalar(select(func.count()).select_from(Program)) == 1


def test_setup_twice_is_a_conflict(ready: TestClient) -> None:
    r = ready.post(f"{API}/setup", json=EXAMPLE)
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "profile_exists"


def test_setup_on_a_saturday_plans_next_week_too(client: TestClient, clock: Clock) -> None:
    clock.set(date(2026, 12, 5))
    r = client.post(f"{API}/setup", json=EXAMPLE)
    assert [p["week"] for p in r.json()["plans"]] == ["2026-W49", "2026-W50"]
    first = r.json()["plans"][0]
    planned = [d for d in first["days"] if d["entries"]]
    assert [d["date"] for d in planned] == ["2026-12-05", "2026-12-06"]


def test_failed_setup_leaves_nothing(
    client: TestClient, factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("generator failed")

    monkeypatch.setattr(plans, "generate", boom)
    with pytest.raises(RuntimeError):
        client.post(f"{API}/setup", json=EXAMPLE)
    with factory() as db:
        for table in (Profile, Target, Program, MealPlan):
            assert db.scalar(select(func.count()).select_from(table)) == 0


@pytest.mark.parametrize(
    ("change", "status", "code"),
    [
        ({"training_weekdays": [1, 2]}, 422, None),
        ({"birth_year": 2015}, 422, "bad_birth_year"),
        ({"weight_kg": 20}, 422, None),
        ({"shops": ["aibe"]}, 400, "unknown_shop"),
        ({"exclude_ingredients": ["unobtainium"]}, 400, "unknown_ingredient"),
        ({"exclude_groups": ["vegan"]}, 422, "bad_exclusion"),
        ({"goal": "gain", "pace": "faster"}, 422, None),
        ({"meals_per_day": 6}, 422, None),
    ],
)
def test_setup_validation(
    client: TestClient, change: dict[str, Any], status: int, code: str | None
) -> None:
    r = client.post(f"{API}/setup", json=EXAMPLE | change)
    assert r.status_code == status, r.text
    if code:
        assert r.json()["detail"]["code"] == code


def test_preview_writes_nothing_and_explains(client: TestClient) -> None:
    r = client.post(f"{API}/profile/preview", json=EXAMPLE)
    body = r.json()
    assert body["targets"]["kcal"] == 2350
    labels = [line["label"] for line in body["explanation"]]
    assert labels[0] == "BMR (Mifflin–St Jeor)" and body["explanation"][0]["value"] == 1822.5
    assert body["rails"] == []
    assert client.get(f"{API}/profile").json()["profile"] is None


def test_preview_of_a_small_woman_hits_the_floor_ac11(client: TestClient) -> None:
    woman = EXAMPLE | {
        "sex": "f",
        "birth_year": 1966,
        "height_cm": 160,
        "weight_kg": 50,
        "activity": "sedentary",
        "pace": "faster",
    }
    body = client.post(f"{API}/profile/preview", json=woman).json()
    assert body["targets"]["kcal"] == 1200
    assert "floor" in body["rails"]


def test_put_profile_changes_targets_and_flags_the_program(
    ready: TestClient, setup_user: Callable[..., dict[str, Any]]
) -> None:
    r = ready.put(f"{API}/profile", json=EXAMPLE | {"protein_g_per_kg": 1.6, "session_min": 45})
    body = r.json()
    assert body["target_changed"] is True and body["program_outdated"] is True
    assert body["profile"]["version"] == 2
    assert body["targets"]["protein_g"] == 140
    hist = ready.get(f"{API}/targets/history").json()["items"]
    assert [h["reason"] for h in hist] == ["profile", "setup"]
    same = ready.put(f"{API}/profile", json=EXAMPLE | {"protein_g_per_kg": 1.6, "session_min": 45})
    assert same.json()["target_changed"] is False
    assert same.json()["profile"]["version"] == 2
    t = ready.get(f"{API}/targets").json()
    assert t["current"]["protein_g"] == 140 and t["history_count"] == 2


def test_targets_need_a_profile(client: TestClient) -> None:
    for path in ("/targets", "/targets/history"):
        r = client.get(f"{API}{path}")
        assert r.status_code == 409 and r.json()["detail"]["code"] == "no_profile"
    assert client.put(f"{API}/profile", json=EXAMPLE).status_code == 409
