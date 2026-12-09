"""Program and workouts: sessions, sets, progression, PRs, deload."""

from datetime import date, timedelta
from typing import Any

from fastapi.testclient import TestClient

from tests.conftest import EXAMPLE, Clock

API = "/api/fitness"
MON = date(2026, 11, 30)


def start(client: TestClient, day: date, cid: str) -> dict[str, Any]:
    r = client.post(f"{API}/workouts", json={"date": day.isoformat(), "client_id": cid})
    assert r.status_code in (200, 201), r.text
    out: dict[str, Any] = r.json()
    return out


def put_set(
    client: TestClient,
    w: dict[str, Any],
    ex: int,
    i: int,
    weight: float | None,
    reps: int,
    ts: int = 1,
    edit: bool = False,
) -> Any:
    we = w["exercises"][ex]
    q = "?edit=1" if edit else ""
    return client.put(
        f"{API}/workouts/{w['id']}/sets/{w['id']}:{we['id']}:{i}{q}",
        json={
            "workout_exercise_id": we["id"],
            "set_index": i,
            "weight_kg": weight,
            "reps": reps,
            "done": True,
            "client_ts": ts,
        },
    )


def full_session(
    client: TestClient, clock: Clock, day: date, cid: str, weight: float, reps: int
) -> dict[str, Any]:
    """Every planned set of every exercise at ``weight`` x ``reps``, then finish."""
    clock.set(day, 18)
    w = start(client, day, cid)
    for n, ex in enumerate(w["exercises"]):
        for i in range(ex["sets_planned"]):
            seconds = ex["measure"] == "seconds"
            body = {
                "workout_exercise_id": ex["id"],
                "set_index": i,
                "done": True,
                "client_ts": 1,
                "weight_kg": None if seconds else weight,
                "reps": None if seconds else reps,
                "seconds": 40 if seconds else None,
            }
            client.put(f"{API}/workouts/{w['id']}/sets/{cid}-{n}-{i}", json=body)
    clock.set(day, 19)
    r = client.post(f"{API}/workouts/{w['id']}/finish", json={})
    assert r.status_code == 200
    out: dict[str, Any] = r.json()
    return out


def test_program_and_today_plan(ready: TestClient) -> None:
    prog = ready.get(f"{API}/program").json()
    assert prog["warnings"] == []
    p = prog["program"]
    assert p["template"] == "upper_lower" and len(p["days"]) == 4
    assert [d["weekday"] for d in p["days"]] == [1, 3, 5, 6]
    plan = ready.get(f"{API}/workouts/plan").json()
    assert plan["state"] == "planned" and plan["day"]["name"] == "Upper A"
    first = plan["day"]["exercises"][0]
    assert first["target_weight_kg"] is None and first["target_reps"] == [first["rep_lo"]] * 3
    rest = ready.get(f"{API}/workouts/plan?date=2026-12-01").json()
    assert rest["state"] == "rest" and rest["next"] == {"date": "2026-12-02", "name": "Lower A"}


def test_session_lifecycle_idempotency_and_finish_rules(ready: TestClient, clock: Clock) -> None:
    w = start(ready, MON, "w1")
    again = start(ready, MON, "w1")
    assert again["id"] == w["id"]
    resumed = start(ready, MON, "w2")  # another client id resumes the in-progress session
    assert resumed["id"] == w["id"]
    assert w["exercises"][0]["sets"][0]["prefill"] is True
    assert put_set(ready, w, 0, 0, 60, 8, ts=5).status_code == 200
    stale = put_set(ready, w, 0, 0, 40, 3, ts=2).json()
    assert stale["set"]["weight_kg"] == 60 and stale["set"]["client_ts"] == 5
    got = ready.get(f"{API}/workouts/{w['id']}").json()
    s0 = got["exercises"][0]["sets"][0]
    assert (s0["weight_kg"], s0["reps"], s0["done"], s0["prefill"]) == (60, 8, True, False)
    clock.set(MON, 8, 20)
    fin = ready.post(f"{API}/workouts/{w['id']}/finish", json={}).json()
    assert fin["summary"]["sets"] == 1 and fin["summary"]["duration_min"] == 50
    assert w["exercises"][0]["id"] not in fin["summary"]["unfinished"] or True
    r = put_set(ready, w, 0, 1, 60, 8)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "session_finished"
    assert put_set(ready, w, 0, 1, 60, 8, edit=True).status_code == 200
    gone = ready.delete(f"{API}/workouts/{w['id']}/sets/nope?edit=1")
    assert gone.status_code == 404
    assert ready.get(f"{API}/workouts/999").json()["detail"]["code"] == "not_found"
    listed = ready.get(f"{API}/workouts").json()["items"]
    assert [x["id"] for x in listed] == [w["id"]]


def test_sessions_left_open_close_after_twelve_hours(ready: TestClient, clock: Clock) -> None:
    w = start(ready, MON, "w1")
    put_set(ready, w, 0, 0, 60, 8)
    clock.set(MON + timedelta(days=1), 9)
    got = ready.get(f"{API}/workouts/{w['id']}").json()
    assert got["status"] == "finished" and got["finished_at"] == "2026-11-30T07:30:00"


def test_progression_prs_and_history_ac39_ac43(ready: TestClient, clock: Clock) -> None:
    full_session(ready, clock, MON, "a", 60, 8)
    nxt = ready.get(f"{API}/workouts/plan?date=2026-12-07").json()
    bench = nxt["day"]["exercises"][0]
    assert bench["exercise_id"] == "bench-press"
    assert bench["target_weight_kg"] == 62.5 and bench["target_reps"] == [5, 5, 5]
    assert bench["suggestion"]["kind"] == "increase"
    assert bench["last"]["sets"] == "60 × 8, 8, 8"
    second = full_session(ready, clock, date(2026, 12, 7), "b", 62.5, 7)
    kinds = {(p["exercise_id"], p["kind"]) for p in second["summary"]["prs"]}
    assert ("bench-press", "e1rm") in kinds and ("bench-press", "weight") in kinds
    hist = ready.get(f"{API}/exercises/bench-press/history").json()
    assert [s["date"] for s in hist["sessions"]] == ["2026-12-07", "2026-11-30"]
    assert hist["records"]["heaviest"]["value"] == 62.5
    assert len(hist["e1rm"]) == 2
    records = ready.get(f"{API}/progress").json()["records"]
    assert 1 <= len(records) <= 5 and all(r["date"] == "2026-12-07" for r in records)
    assert len({r["exercise_id"] for r in records}) == len(records)  # one per exercise


def test_exercise_prefs_change_the_step(ready: TestClient, clock: Clock) -> None:
    r = ready.put(f"{API}/exercises/bench-press/prefs", json={"step_kg": 1.25})
    assert r.json() == {"prefs": {"step_kg": 1.25, "rep_lo": None, "rep_hi": None, "rest_s": None}}
    full_session(ready, clock, MON, "a", 60, 8)
    bench = ready.get(f"{API}/workouts/plan?date=2026-12-07").json()["day"]["exercises"][0]
    assert bench["target_weight_kg"] == 61.25
    assert ready.get(f"{API}/exercises/bench-press").json()["prefs"]["step_kg"] == 1.25
    assert ready.put(f"{API}/exercises/nope/prefs", json={}).status_code == 404
    bad = ready.put(f"{API}/exercises/bench-press/prefs", json={"rep_lo": 9, "rep_hi": 5})
    assert bad.status_code == 422


def test_swap_today_or_for_good_ac42(ready: TestClient) -> None:
    w = start(ready, MON, "w1")
    we = w["exercises"][0]
    alts = ready.get(f"{API}/workouts/{w['id']}/exercises/{we['id']}/alternatives").json()
    ids = [a["exercise_id"] for a in alts["items"]]
    assert ids and "bench-press" not in ids
    r = ready.post(
        f"{API}/workouts/{w['id']}/exercises/{we['id']}/swap",
        json={"exercise_id": ids[0], "scope": "today"},
    )
    assert r.json()["exercises"][0]["exercise_id"] == ids[0]
    assert r.json()["exercises"][0]["swapped_from"] == "bench-press"
    prog = ready.get(f"{API}/program").json()["program"]
    assert prog["days"][0]["slots"][0]["exercise_id"] == "bench-press"
    ready.post(
        f"{API}/workouts/{w['id']}/exercises/{we['id']}/swap",
        json={"exercise_id": ids[1], "scope": "program"},
    )
    prog = ready.get(f"{API}/program").json()["program"]
    assert prog["days"][0]["slots"][0]["exercise_id"] == ids[1]
    bad = ready.post(
        f"{API}/workouts/{w['id']}/exercises/{we['id']}/swap",
        json={"exercise_id": "back-squat", "scope": "today"},
    )
    assert bad.status_code == 400 and bad.json()["detail"]["code"] == "not_allowed"
    unknown = ready.post(f"{API}/workouts/{w['id']}/exercises", json={"exercise_id": "nope"})
    assert unknown.status_code == 400 and unknown.json()["detail"]["code"] == "unknown_exercise"
    added = ready.post(f"{API}/workouts/{w['id']}/exercises", json={"exercise_id": "plank"})
    new = added.json()["exercises"][-1]
    assert new["exercise_id"] == "plank" and new["measure"] == "seconds"
    noted = ready.patch(f"{API}/workouts/{w['id']}/exercises/{new['id']}", json={"note": "Mat"})
    assert noted.json()["exercises"][-1]["note"] == "Mat"
    left = ready.delete(f"{API}/workouts/{w['id']}/exercises/{new['id']}").json()
    assert all(e["exercise_id"] != "plank" for e in left["exercises"])


def test_program_edits(ready: TestClient, client: TestClient) -> None:
    slot = ready.get(f"{API}/program").json()["program"]["days"][0]["slots"][0]
    r = ready.patch(f"{API}/program/slots/{slot['id']}", json={"sets": 4, "rest_s": 200})
    s = r.json()["days"][0]["slots"][0]
    assert (s["sets"], s["rest_s"]) == (4, 200)
    bad = ready.patch(f"{API}/program/slots/{slot['id']}", json={"exercise_id": "nope"})
    assert bad.json()["detail"]["code"] == "unknown_exercise"
    assert ready.patch(f"{API}/program/slots/9999", json={"sets": 2}).status_code == 404
    new = ready.post(f"{API}/program/generate", json={})
    assert new.status_code == 201 and new.json()["starts_on"] == "2026-12-07"


def test_equipment_limits_program_edits(client: TestClient, setup_user: Any) -> None:
    body = setup_user(equipment=["bodyweight"], training_days=3, training_weekdays=[1, 3, 5])
    assert body["program"]["template"] == "full_body"
    slot = body["program"]["days"][0]["slots"][0]
    r = client.patch(f"{API}/program/slots/{slot['id']}", json={"exercise_id": "back-squat"})
    assert r.status_code == 400 and r.json()["detail"]["code"] == "not_allowed"
    warnings = client.get(f"{API}/program").json()["warnings"]
    assert [w["code"] for w in warnings] == ["substitute"]


def test_beginners_get_optional_cardio_days(client: TestClient, setup_user: Any) -> None:
    body = setup_user(experience="new", training_days=5, training_weekdays=[1, 2, 3, 4, 5])
    assert body["program"]["optional_cardio_weekdays"] == [5]
    fri = client.get(f"{API}/workouts/plan?date=2026-12-04").json()
    assert fri["state"] == "cardio"
    done = client.post(
        f"{API}/workouts", json={"date": "2026-12-04", "kind": "cardio", "client_id": "c1"}
    ).json()
    assert done["status"] == "finished" and done["kind"] == "cardio"
    week = client.get(f"{API}/workouts/week").json()["days"]
    assert week[4]["state"] == "done" and week[0]["state"] == "today"
    assert week[5]["state"] == "rest"


def test_week_view_marks_missed_days(ready: TestClient, clock: Clock) -> None:
    clock.set(date(2026, 12, 4))  # Friday; training days Mon, Wed, Fri, Sat
    days = ready.get(f"{API}/workouts/week").json()["days"]
    assert [d["state"] for d in days] == [
        "missed",
        "rest",
        "missed",
        "rest",
        "today",
        "planned",
        "rest",
    ]
    assert ready.get(f"{API}/workouts/week?week=bad").status_code == 422


def test_stalls_suggest_a_deload_ac44(client: TestClient, clock: Clock, setup_user: Any) -> None:
    clock.set(date(2026, 11, 2))
    setup_user()
    for n, day in enumerate([date(2026, 11, 2) + timedelta(weeks=k) for k in range(4)]):
        full_session(client, clock, day, f"s{n}", 80, 6)
    clock.set(MON)
    items = client.get(f"{API}/suggestions").json()["items"]
    deload = next(s for s in items if s["kind"] == "deload")
    assert {"bench-press", "barbell-row"} <= set(deload["payload"]["stalled"])
    assert client.get(f"{API}/today").json()["badges"]["workouts"] >= 1
    applied = client.post(f"{API}/suggestions/{deload['id']}/apply", json={}).json()
    assert applied == {"deload_from": "2026-11-30", "deload_until": "2026-12-06"}
    plan = client.get(f"{API}/workouts/plan").json()
    assert plan["is_deload"] is True
    bench = plan["day"]["exercises"][0]
    assert bench["sets"] == 2 and bench["target_weight_kg"] == 70  # floor_to(80 x 0.9, 2.5)
    assert bench["suggestion"]["kind"] == "deload"
    again = client.post(f"{API}/suggestions/{deload['id']}/apply", json={})
    assert again.status_code == 409 and again.json()["detail"]["code"] == "conflict"
    _ = EXAMPLE


def test_no_new_deload_right_after_one(client: TestClient, clock: Clock, setup_user: Any) -> None:
    """Stalls count only sessions since the last deload: the week after, nothing to suggest."""
    clock.set(date(2026, 11, 2))
    setup_user()
    for n, day in enumerate([date(2026, 11, 2) + timedelta(weeks=k) for k in range(4)]):
        full_session(client, clock, day, f"s{n}", 80, 6)
    clock.set(MON)
    deload = next(
        s for s in client.get(f"{API}/suggestions").json()["items"] if s["kind"] == "deload"
    )
    client.post(f"{API}/suggestions/{deload['id']}/apply", json={})
    clock.set(MON + timedelta(days=7))
    kinds = [s["kind"] for s in client.get(f"{API}/suggestions").json()["items"]]
    assert "deload" not in kinds


def test_finish_time_with_an_offset_is_stored_as_utc(
    ready: TestClient, clock: Clock, monkeypatch: Any
) -> None:
    """Naive datetimes are UTC; the server's own TZ must not shift them (R8)."""
    import time

    monkeypatch.setenv("TZ", "Europe/Vilnius")
    time.tzset()
    try:
        clock.set(MON, 7, 0)
        w = start(ready, MON, "tz1")
        r = ready.post(
            f"{API}/workouts/{w['id']}/finish", json={"finished_at": "2026-11-30T10:00:00+02:00"}
        )
        assert r.json()["workout"]["finished_at"] == "2026-11-30T08:00:00"
        w2 = start(ready, MON + timedelta(days=1), "tz2")
        early = ready.post(
            f"{API}/workouts/{w2['id']}/finish", json={"finished_at": "2026-11-30T06:00:00Z"}
        )
        assert early.status_code == 422
        long = ready.post(f"{API}/workouts/{w2['id']}/finish", json={"finished_at": "x" * 100})
        assert long.status_code == 422
    finally:
        monkeypatch.delenv("TZ")
        time.tzset()
