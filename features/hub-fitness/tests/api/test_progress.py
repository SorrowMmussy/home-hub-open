"""Progress, the kcal suggestion rules, volume, adherence, export."""

from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from homehub_fitness.models import TABLES, Suggestion, Target
from homehub_fitness.services.account import GLOBAL_TABLES
from tests.conftest import EXAMPLE, Clock

API = "/api/fitness"
SETUP_DAY = date(2026, 10, 26)  # 5 weeks back: the suggestion waits 28 days after a change
TODAY = date(2026, 11, 30)


def seed_history(
    client: TestClient,
    clock: Clock,
    setup_user: Callable[..., dict[str, Any]],
    *,
    weighins: int = 35,
    log_share: float = 1.0,
    rate: float = -0.2,
    scatter: float = 0.0,
    **profile: Any,
) -> None:
    """Synthetic: set up on 26 Oct, plan each week, log meals, weigh in daily (``scatter`` kg
    alternately under and over the line, a noisy scale)."""
    clock.set(SETUP_DAY)
    setup_user(**profile)
    for monday in (date(2026, 11, 16), date(2026, 11, 23), TODAY):
        clock.set(monday)
        assert (
            client.post(f"{API}/plans/{monday.strftime('%G-W%V')}/generate", json={}).status_code
            == 201
        )
    clock.set(TODAY)
    days = [TODAY - timedelta(days=i) for i in range(1, 15)]
    slots = ["breakfast", "lunch", "snack", "dinner"]
    every = [(d, s) for d in days for s in slots]
    for n, (d, s) in enumerate(every[: round(len(every) * log_share)]):
        client.put(
            f"{API}/logs/{d}/{s}", json={"status": "eaten", "client_id": f"l{n}", "client_ts": 1}
        )
    start = TODAY - timedelta(days=weighins)
    for i in range(weighins):
        d = start + timedelta(days=i)
        kg = round(87.0 + rate / 7 * i + (scatter if i % 2 else -scatter), 2)
        assert client.put(f"{API}/weights/{d}", json={"kg": kg}).status_code == 200


def test_trend_and_the_kcal_suggestion_ac46_ac47(
    client: TestClient, clock: Clock, setup_user: Callable[..., dict[str, Any]]
) -> None:
    seed_history(client, clock, setup_user)
    prog = client.get(f"{API}/progress").json()
    w = prog["weight"]
    assert w["enough_data"] is True and w["status"] == "slower"
    assert abs(w["rate_kg_week"] - (-0.2)) < 0.05 and w["goal_rate_kg_week"] < -0.4
    weights = client.get(f"{API}/weights").json()
    assert len(weights["items"]) == 35 and weights["status"] == "slower"
    items = client.get(f"{API}/suggestions").json()["items"]
    kcal = next(s for s in items if s["kind"] == "kcal")
    p = kcal["payload"]
    assert (p["current_kcal"], p["new_kcal"], p["delta"]) == (2350, 2200, -150)
    # the fitted line at the window's first and last weigh-in (27 days: 3 Nov to 29 Nov)
    assert p["span_days"] == 26 and p["rate_kg_week"] == -0.2
    assert p["from_kg"] == pytest.approx(87.0 - 0.2 / 7 * 8, abs=0.01)
    assert p["to_kg"] == pytest.approx(87.0 - 0.2 / 7 * 34, abs=0.01)
    assert p["protein_g"] == 170 and p["logged_share"] == 1.0
    assert client.get(f"{API}/today").json()["badges"]["progress"] == 1
    assert len(client.get(f"{API}/suggestions").json()["items"]) == len(items)  # idempotent
    applied = client.post(f"{API}/suggestions/{kcal['id']}/apply", json={}).json()
    assert applied["targets"]["kcal"] == 2200 and applied["targets"]["protein_g"] == 170
    hist = client.get(f"{API}/targets/history").json()["items"]
    assert hist[0]["reason"] == "trend" and hist[0]["kcal"] == 2200
    assert client.get(f"{API}/today").json()["badges"]["progress"] == 0
    plan = client.get(f"{API}/plans/2026-W49").json()
    assert plan["targets_changed_since"] == "2026-11-30"
    assert plan["targets"]["kcal"] == 2350  # the current week is never rewritten


def test_not_now_snoozes_for_a_week(
    client: TestClient, clock: Clock, setup_user: Callable[..., dict[str, Any]]
) -> None:
    seed_history(client, clock, setup_user)
    kcal = next(s for s in client.get(f"{API}/suggestions").json()["items"] if s["kind"] == "kcal")
    assert client.post(f"{API}/suggestions/{kcal['id']}/dismiss").status_code == 204
    assert all(s["kind"] != "kcal" for s in client.get(f"{API}/suggestions").json()["items"])
    r = client.post(f"{API}/suggestions/{kcal['id']}/dismiss")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "conflict"
    assert client.post(f"{API}/suggestions/999/apply", json={}).status_code == 404


def test_no_suggestion_with_few_weighins(
    client: TestClient, clock: Clock, setup_user: Callable[..., dict[str, Any]]
) -> None:
    seed_history(client, clock, setup_user, weighins=6)
    w = client.get(f"{API}/progress").json()["weight"]
    assert w["enough_data"] is False and w["weighins_missing"] == 2 and w["days_missing"] == 16
    assert w["status"] == "unknown" and w["rate_kg_week"] is None
    assert client.get(f"{API}/suggestions").json()["items"] == []


def test_enough_weighins_but_under_three_weeks(
    client: TestClient, clock: Clock, setup_user: Callable[..., dict[str, Any]]
) -> None:
    seed_history(client, clock, setup_user, weighins=18)
    w = client.get(f"{API}/progress").json()["weight"]
    assert (w["enough_data"], w["weighins_in_window"], w["weighins_missing"]) == (False, 18, 0)
    assert w["days_missing"] == 4  # 17 of 21 days
    assert client.get(f"{API}/suggestions").json()["items"] == []


def test_no_suggestion_while_the_scale_is_too_noisy_to_call(
    client: TestClient, clock: Clock, setup_user: Callable[..., dict[str, Any]]
) -> None:
    seed_history(client, clock, setup_user, scatter=1.0)
    w = client.get(f"{API}/progress").json()["weight"]
    assert w["enough_data"] is True and abs(w["rate_kg_week"] - w["goal_rate_kg_week"]) >= 0.15
    assert w["status"] == "unsure"
    assert client.get(f"{API}/weights").json()["status"] == "unsure"
    assert client.get(f"{API}/suggestions").json()["items"] == []


def test_maintain_uses_the_same_rule(
    client: TestClient, clock: Clock, setup_user: Callable[..., dict[str, Any]]
) -> None:
    seed_history(client, clock, setup_user, goal="maintain")
    w = client.get(f"{API}/progress").json()["weight"]
    assert (w["goal_rate_kg_week"], w["status"]) == (0.0, "losing")
    kcal = next(s for s in client.get(f"{API}/suggestions").json()["items"] if s["kind"] == "kcal")
    assert kcal["payload"]["delta"] == 150


def test_no_suggestion_with_low_adherence(
    client: TestClient, clock: Clock, setup_user: Callable[..., dict[str, Any]]
) -> None:
    seed_history(client, clock, setup_user, log_share=0.5)
    assert client.get(f"{API}/suggestions").json()["items"] == []


@pytest.mark.parametrize(("days", "offered"), [(3, False), (27, False), (28, True)])
def test_the_suggestion_waits_28_days_after_a_target_change(
    client: TestClient,
    clock: Clock,
    setup_user: Callable[..., dict[str, Any]],
    days: int,
    offered: bool,
) -> None:
    seed_history(client, clock, setup_user)
    clock.set(TODAY - timedelta(days=days))
    r = client.put(f"{API}/profile", json=EXAMPLE | {"protein_g_per_kg": 2.1})
    assert r.json()["target_changed"] is True
    clock.set(TODAY)
    kinds = [s["kind"] for s in client.get(f"{API}/suggestions").json()["items"]]
    assert ("kcal" in kinds) is offered


def test_no_suggestion_while_a_target_change_is_still_ahead(
    client: TestClient, clock: Clock, setup_user: Callable[..., dict[str, Any]]
) -> None:
    """A target row dated after today (negative days since the change) also means "wait"."""
    seed_history(client, clock, setup_user)
    clock.set(TODAY + timedelta(days=3))
    assert client.put(f"{API}/profile", json=EXAMPLE | {"protein_g_per_kg": 2.1}).status_code == 200
    clock.set(TODAY)
    assert client.get(f"{API}/suggestions").json()["items"] == []


def test_no_suggestion_when_on_pace(
    client: TestClient, clock: Clock, setup_user: Callable[..., dict[str, Any]]
) -> None:
    seed_history(client, clock, setup_user, rate=-0.43)
    assert client.get(f"{API}/progress").json()["weight"]["status"] == "on_pace"
    assert client.get(f"{API}/suggestions").json()["items"] == []


def test_adherence_and_volume(
    client: TestClient, clock: Clock, setup_user: Callable[..., dict[str, Any]]
) -> None:
    seed_history(client, clock, setup_user)
    w = client.post(f"{API}/workouts", json={"date": str(TODAY), "client_id": "w1"}).json()
    bench = w["exercises"][0]
    for i in range(3):
        client.put(
            f"{API}/workouts/{w['id']}/sets/s{i}",
            json={
                "workout_exercise_id": bench["id"],
                "set_index": i,
                "weight_kg": 60,
                "reps": 8,
                "done": True,
                "client_ts": 1,
            },
        )
    prog = client.get(f"{API}/progress").json()
    groups = {g["id"]: g for g in prog["volume"]["groups"]}
    assert groups["chest"]["done"] == 3.0
    assert groups["triceps"]["done"] == 1.5  # secondary muscles count half
    assert groups["chest"]["band"] == [10, 20]
    assert groups["quads"]["planned_rest"] > 0
    a = prog["adherence"]
    assert a["meals_planned"] == 28 and a["meals_eaten"] == 28 and a["avg_kcal"] > 0
    assert a["workouts_planned"] == 4


def test_export_has_every_table_and_only_my_rows(
    client: TestClient, clock: Clock, setup_user: Callable[..., dict[str, Any]], anon: TestClient
) -> None:
    setup_user()
    client.put(f"{API}/weights/{TODAY}", json={"kg": 86})
    r = client.get(f"{API}/export")
    assert r.headers["content-disposition"].startswith("attachment;")
    tables = r.json()["tables"]
    assert set(tables) == set(TABLES) - GLOBAL_TABLES  # placed tables: tests/api/test_account.py
    assert [m["id"] for m in tables["fitness_members"]] == [1]
    assert len(tables["fitness_profiles"]) == 1 and len(tables["fitness_weights"]) == 1
    assert len(tables["fitness_meal_entries"]) == 28
    assert tables["fitness_program_slots"]


OLD_PAYLOAD: dict[str, Any] = {  # a kcal suggestion written before the raw-fit rate (no span_days)
    "from_kg": 86.5,
    "to_kg": 85.9,
    "rate_kg_week": -0.2,
    "goal_rate_kg_week": -0.43,
    "logged_share": 0.86,
    "logged": 48,
    "planned": 56,
    "current_kcal": 2350,
    "new_kcal": 2200,
    "delta": -150,
    "protein_g": 170,
    "fat_g": 70,
    "carbs_g": 225,
    "rail": None,
    "tdee": 2829.0,
}


def test_rows_from_before_the_rule_change_are_never_rewritten(
    client: TestClient,
    clock: Clock,
    setup_user: Callable[..., dict[str, Any]],
    factory: sessionmaker[Session],
) -> None:
    """PACE-07: old targets, applied and pending suggestions keep their stored values."""
    seed_history(client, clock, setup_user)
    user_id = client.get("/api/auth/me").json()["id"]
    with factory() as db:
        moment = datetime(2026, 11, 9, 7, 30)
        db.add(
            Suggestion(user_id=user_id, kind="kcal", status="applied", key="kcal:2026-W46",
                       payload=OLD_PAYLOAD | {"new_kcal": 2350, "current_kcal": 2500},
                       created_at=moment, resolved_at=moment)
        )  # fmt: skip
        db.add(
            Target(user_id=user_id, effective_from=date(2026, 11, 2), kcal=2350, protein_g=170,
                   fat_g=70, carbs_g=260, reason="trend", details={"suggestion": OLD_PAYLOAD},
                   created_at=moment)
        )  # fmt: skip
        db.add(
            Suggestion(user_id=user_id, kind="kcal", status="pending", key="kcal:2026-W48",
                       payload=OLD_PAYLOAD, created_at=datetime(2026, 11, 23, 7, 30))
        )  # fmt: skip
        db.commit()

    def rows() -> dict[str, list[dict[str, Any]]]:
        tables = client.get(f"{API}/export").json()["tables"]
        return {k: tables[k] for k in ("fitness_targets", "fitness_suggestions")}

    before = rows()
    for path in ("/progress", "/weights", "/suggestions", "/today", "/targets/history"):
        assert client.get(f"{API}{path}").status_code == 200
    assert rows() == before
    pending = client.get(f"{API}/suggestions").json()["items"]
    assert [(s["key"], s["payload"]) for s in pending if s["kind"] == "kcal"] == [
        ("kcal:2026-W48", OLD_PAYLOAD)
    ]  # served as stored; the dialog reads both shapes
    applied = client.post(f"{API}/suggestions/{pending[0]['id']}/apply", json={}).json()
    assert applied["targets"]["kcal"] == 2200
    after = rows()
    assert after["fitness_targets"][: len(before["fitness_targets"])] == before["fitness_targets"]
    old = {s["key"]: s for s in before["fitness_suggestions"]}
    new = {s["key"]: s for s in after["fitness_suggestions"]}
    assert new["kcal:2026-W46"] == old["kcal:2026-W46"]
    assert new["kcal:2026-W48"]["payload"] == OLD_PAYLOAD
    assert new["kcal:2026-W48"]["status"] == "applied"


def _variation(factory: sessionmaker[Session], slot: dict[str, Any], to: str) -> int:
    with factory() as db:
        row = Suggestion(
            user_id=1, kind="variation", status="pending", key=f"variation:{slot['id']}:{to}",
            payload={"slot_id": slot["id"], "from": slot["exercise_id"], "to": to, "text": "t"},
        )  # fmt: skip
        db.add(row)
        db.commit()
        return row.id


def test_stale_variation_suggestion_cannot_edit_an_old_program(
    ready: TestClient, factory: sessionmaker[Session]
) -> None:
    """The slot must belong to the active program, as patch_slot checks."""
    old_slot = ready.get(f"{API}/program").json()["program"]["days"][0]["slots"][0]
    stale = _variation(factory, old_slot, "push-up")
    new = ready.post(f"{API}/program/generate", json={}).json()
    r = ready.post(f"{API}/suggestions/{stale}/apply")
    assert r.status_code == 409, r.text
    assert r.json() == {"detail": {"code": "conflict", "message": "The program changed"}}
    with factory() as db:
        from homehub_fitness.models import ProgramSlot

        slot = db.get(ProgramSlot, old_slot["id"])
        assert slot is not None and slot.exercise_id == old_slot["exercise_id"]  # untouched
        s = db.get(Suggestion, stale)
        assert s is not None and s.status == "pending"
    fresh_slot = new["days"][0]["slots"][0]
    fresh = _variation(factory, fresh_slot, "push-up")  # the same on the active program: works
    r = ready.post(f"{API}/suggestions/{fresh}/apply")
    assert r.status_code == 200, r.text
    slots = r.json()["program"]["days"][0]["slots"]
    assert next(s for s in slots if s["id"] == fresh_slot["id"])["exercise_id"] == "push-up"
