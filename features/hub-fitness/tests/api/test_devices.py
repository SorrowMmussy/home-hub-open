"""Watch data in the Hub.

A file built by ``tests/fit_builder.py`` is uploaded as the request body; what comes back and
what the database holds are totals, zones and set times, next to the right session. Sessions
are logged at 18:30 to 19:30 UTC (``full_session``); files start where each test says.
"""

import json
import logging
from datetime import date, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import select, text
from sqlalchemy.orm import Session, sessionmaker

from homehub_fitness.models import Audit, DeviceActivity
from homehub_fitness.services import devices
from tests import fit_builder as fb
from tests.api.test_workouts import start
from tests.conftest import OTHER, Clock, login

API = "/api/fitness"
MON = date(2026, 11, 30)
OCTET = {"Content-Type": "application/octet-stream"}
EVENING = datetime(2026, 11, 30, 18, 32)  # two minutes into the logged session
MORNING = datetime(2026, 11, 30, 6, 0)
LAT, LONG = 652_000_000, 301_000_000


def upload(client: TestClient, data: bytes, headers: dict[str, str] | None = None) -> Response:
    r: Response = client.post(f"{API}/devices/activities", content=data, headers=headers or OCTET)
    return r


def switch(client: TestClient, on: bool = True) -> dict[str, Any]:
    r = client.put(f"{API}/devices/watch", json={"on": on})
    assert r.status_code == 200, r.text
    out: dict[str, Any] = r.json()
    return out


def session(client: TestClient, clock: Clock, hour: int = 18, cid: str = "w1") -> int:
    """A finished session of every planned set, from ``hour``:30 to an hour later (UTC)."""
    clock.set(MON, hour)
    w = start(client, MON, cid)
    for n, ex in enumerate(w["exercises"]):
        for i in range(ex["sets_planned"]):
            timed = ex["measure"] == "seconds"
            body = {
                "workout_exercise_id": ex["id"], "set_index": i, "done": True, "client_ts": 1,
                "weight_kg": None if timed else 60, "reps": None if timed else 8,
                "seconds": 40 if timed else None,
            }  # fmt: skip
            r = client.put(f"{API}/workouts/{w['id']}/sets/{cid}-{n}-{i}", json=body)
            assert r.status_code == 200, r.text
    clock.set(MON, hour + 1)
    assert client.post(f"{API}/workouts/{w['id']}/finish", json={}).status_code == 200
    return int(w["id"])


def device_of(client: TestClient, workout_id: int) -> dict[str, Any] | None:
    out: dict[str, Any] | None = client.get(f"{API}/workouts/{workout_id}").json()["device"]
    return out


def rows(factory: sessionmaker[Session]) -> list[DeviceActivity]:
    with factory() as db:
        return list(db.scalars(select(DeviceActivity).order_by(DeviceActivity.id)))


def audit(factory: sessionmaker[Session]) -> list[tuple[str, str | None]]:
    with factory() as db:
        found = db.execute(
            select(Audit.action, Audit.detail).where(Audit.action.like("watch%")).order_by(Audit.id)
        )
        return [(a, d) for a, d in found]


def test_watch_data_needs_the_switch(client: TestClient, factory: sessionmaker[Session]) -> None:
    """Off until the member says yes. No profile is needed for any of it."""
    state = client.get(f"{API}/devices/watch").json()
    assert (state["on"], state["activities"]) == (False, 0)
    assert state["consent"] == {"version": "2026-12", "text": devices.WATCH_CONSENT}
    assert "Not the file, not where you were" in state["consent"]["text"]
    r = upload(client, fb.strength(EVENING))
    assert r.status_code == 409 and r.json()["detail"]["code"] == "watch_off"
    assert rows(factory) == [] and audit(factory) == []
    assert switch(client)["on"] is True
    assert switch(client)["on"] is True  # twice is once
    assert audit(factory) == [("watch_on", "2026-12")]  # the version of the text agreed to
    assert upload(client, fb.strength(EVENING)).status_code == 201
    state = switch(client, on=False)
    assert (state["on"], state["activities"]) == (False, 1)  # off keeps what is there
    assert upload(client, fb.strength(MORNING)).status_code == 409
    assert len(rows(factory)) == 1
    assert audit(factory) == [("watch_on", "2026-12"), ("watch_off", None)]


def test_file_matches_the_session_it_overlaps(ready: TestClient, clock: Clock) -> None:
    """Two sessions that day; the file lands on the one it was recorded in,
    and the session shows its time, heart rate, zones, sets and real rest."""
    switch(ready)
    first = session(ready, clock, 14, "w1")
    second = session(ready, clock, 18, "w2")
    r = upload(ready, fb.strength(EVENING))
    assert r.status_code == 201, r.text
    a = r.json()
    assert (a["match"], a["workout_id"], a["candidates"], a["duplicate"]) == (
        "auto", second, [], False,
    )  # fmt: skip
    assert device_of(ready, first) is None
    shown = device_of(ready, second)
    assert shown is not None and "sets" not in shown
    assert shown == {k: v for k, v in a.items() if k not in ("sets", "candidates", "duplicate")}
    assert (shown["device"], shown["sport"], shown["sport_label"]) == (
        "Garmin Forerunner 265", "strength", "Strength",
    )  # fmt: skip
    assert (shown["date"], shown["started_at"]) == ("2026-11-30", "2026-11-30T18:32:00")
    assert (shown["duration_s"], shown["avg_hr"], shown["max_hr"]) == (825, 118, 156)
    assert shown["zones"] == list(fb.ZONES) and shown["sets_n"] == 4
    assert (shown["aerobic_te"], shown["anaerobic_te"], shown["load"]) == (2.4, 1.1, 62)
    assert len(a["sets"]) == 7 and a["sets"][0] == {
        "start_s": 300, "duration_s": 42, "kind": "active", "reps": 8, "weight_kg": 60.0,
    }  # fmt: skip
    listed = ready.get(f"{API}/devices/activities?from=2026-11-30&to=2026-11-30").json()
    assert [x["id"] for x in listed["activities"]] == [a["id"]] and listed["watch"] is True
    assert ready.get(f"{API}/devices/activities?from=2026-12-01").json()["activities"] == []
    assert ready.get(f"{API}/devices/activities/{a['id']}").json()["sets"] == a["sets"]


def test_the_watch_never_writes_the_log(ready: TestClient, clock: Clock) -> None:
    """Reps and weights of the file are the watch's: the logged sets stay as logged."""
    switch(ready)
    workout_id = session(ready, clock)
    before = ready.get(f"{API}/workouts/{workout_id}").json()
    assert upload(ready, fb.strength(EVENING)).json()["workout_id"] == workout_id
    after = ready.get(f"{API}/workouts/{workout_id}").json()
    assert after["exercises"] == before["exercises"]
    assert before["device"] is None and after["device"] is not None


def test_rest_is_compared_with_the_plan(ready: TestClient, clock: Clock) -> None:
    switch(ready)
    workout_id = session(ready, clock)
    w = ready.get(f"{API}/workouts/{workout_id}").json()
    done = [(e["rest_s"], sum(1 for s in e["sets"] if s["done"])) for e in w["exercises"]]
    planned = round(sum(r * n for r, n in done) / sum(n for _, n in done))
    upload(ready, fb.strength(EVENING))
    shown = device_of(ready, workout_id)
    assert shown is not None
    assert shown["avg_rest_s"] == 120  # the gaps of the file: 120, 150 and 90 seconds
    assert shown["planned_rest_s"] == planned and 30 <= planned <= 300
    # not next to a session: the real rest is still known, there is no plan to hold it against
    alone = upload(ready, fb.strength(datetime(2026, 11, 20, 18, 0))).json()
    assert (alone["avg_rest_s"], alone["planned_rest_s"], alone["workout_id"]) == (120, None, None)


def test_one_session_that_day_matches_without_overlap(ready: TestClient, clock: Clock) -> None:
    """A bot session has no real start time, so the only session of the day is the one."""
    switch(ready)
    workout_id = session(ready, clock)
    a = upload(ready, fb.strength(MORNING)).json()  # twelve hours before the session's window
    assert (a["match"], a["workout_id"]) == ("auto", workout_id)
    shown = device_of(ready, workout_id)
    assert shown is not None and shown["id"] == a["id"]


def test_two_candidates_ask(ready: TestClient, clock: Clock) -> None:
    switch(ready)
    first = session(ready, clock, 14, "w1")
    second = session(ready, clock, 18, "w2")
    a = upload(ready, fb.strength(MORNING)).json()
    assert (a["match"], a["workout_id"]) == ("none", None)
    assert [c["workout_id"] for c in a["candidates"]] == [first, second]
    assert a["candidates"][0]["date"] == "2026-11-30" and a["candidates"][0]["name"]
    assert device_of(ready, first) is None and device_of(ready, second) is None
    url = f"{API}/devices/activities/{a['id']}/match"
    picked = ready.post(url, json={"workout_id": second}).json()
    assert (picked["match"], picked["workout_id"]) == ("manual", second)
    shown = device_of(ready, second)
    assert shown is not None and shown["id"] == a["id"] and shown["match"] == "manual"
    # "not this session": it stands alone, and no later session takes it by itself
    alone = ready.post(url, json={"workout_id": None}).json()
    assert (alone["match"], alone["workout_id"]) == ("manual", None)
    assert [c["workout_id"] for c in alone["candidates"]] == [first, second]
    session(ready, clock, 20, "w3")
    assert ready.get(f"{API}/devices/activities/{a['id']}").json()["workout_id"] is None
    assert ready.post(url, json={"workout_id": 987_654}).status_code == 404
    assert ready.post(url, json={}).status_code == 422


def test_a_run_is_kept_unmatched(ready: TestClient, clock: Clock) -> None:
    switch(ready)
    workout_id = session(ready, clock)
    a = upload(ready, fb.run(EVENING)).json()
    assert (a["sport"], a["sport_label"], a["match"], a["workout_id"]) == (
        "run", "Run", "none", None,
    )  # fmt: skip
    assert a["candidates"] == [] and a["sets_n"] == 0 and a["duration_s"] == 1800
    assert device_of(ready, workout_id) is None
    assert ready.get(f"{API}/devices/activities/{a['id']}").json()["candidates"] == []


def test_a_file_sent_before_the_session_is_logged(ready: TestClient, clock: Clock) -> None:
    """The other order: the file first. It waits, and lands when the session is there."""
    switch(ready)
    clock.set(MON, 17)
    a = upload(ready, fb.strength(datetime(2026, 11, 30, 16, 0))).json()
    assert (a["match"], a["workout_id"], a["candidates"]) == ("none", None, [])
    workout_id = session(ready, clock)
    shown = device_of(ready, workout_id)
    assert shown is not None and shown["id"] == a["id"] and shown["match"] == "auto"


def test_a_session_holds_one_activity(ready: TestClient, clock: Clock) -> None:
    switch(ready)
    workout_id = session(ready, clock)
    first = upload(ready, fb.strength(EVENING)).json()
    second = upload(ready, fb.strength(MORNING)).json()
    assert first["workout_id"] == workout_id
    assert (second["match"], second["workout_id"], second["candidates"]) == ("none", None, [])
    # the member says the morning one is the session's: the evening one goes back to waiting
    url = f"{API}/devices/activities/{second['id']}/match"
    assert ready.post(url, json={"workout_id": workout_id}).json()["workout_id"] == workout_id
    shown = device_of(ready, workout_id)
    assert shown is not None and shown["id"] == second["id"]
    back = ready.get(f"{API}/devices/activities/{first['id']}").json()
    assert (back["match"], back["workout_id"]) == ("none", None)


def test_same_file_twice_is_one_row(
    ready: TestClient, clock: Clock, factory: sessionmaker[Session]
) -> None:
    switch(ready)
    clock.set(MON, 20)
    fit = fb.strength(EVENING)
    first = upload(ready, fit)
    again = upload(ready, fit)
    assert (first.status_code, again.status_code) == (201, 200)
    assert again.json()["duplicate"] is True and again.json()["id"] == first.json()["id"]
    # the zip Garmin exports holds the same bytes: the same activity
    zipped = upload(ready, fb.zipped(("1_ACTIVITY.fit", fit)))
    assert zipped.status_code == 200 and zipped.json()["id"] == first.json()["id"]
    # other bytes, the same start and duration (the same recording from another source)
    other = upload(ready, fb.strength(EVENING, serial=42, kcal=305))
    assert other.status_code == 200 and other.json()["id"] == first.json()["id"]
    (row,) = rows(factory)
    assert row.kcal == 310 and len(row.external_id) == 64 and row.source == "fit_upload"


def _everything(value: Any) -> list[Any]:
    if isinstance(value, dict):
        return [x for v in value.values() for x in _everything(v)] + [value]
    if isinstance(value, list):
        return [x for v in value for x in _everything(v)] + [value]
    return [value]


def test_positions_are_never_kept(
    ready: TestClient,
    clock: Clock,
    factory: sessionmaker[Session],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A file with a position in every record, the lap and the session. No column, no
    JSON, no log line and no answer holds a coordinate or a value for each second; the file
    itself is nowhere."""
    caplog.set_level(logging.DEBUG)
    switch(ready)
    workout_id = session(ready, clock)
    name = "<i>Watch of Ann at home</i>"
    fit = fb.strength(EVENING, positions=(LAT, LONG), record_every_s=1, product_name=name)
    answer = upload(ready, fb.zipped(("9_ACTIVITY.fit", fit)))
    assert answer.status_code == 201
    with factory() as db:
        stored = [tuple(r) for r in db.execute(text("SELECT * FROM fitness_device_activities"))]
        columns = set(db.execute(text("SELECT * FROM fitness_device_activities")).keys())
        everything = [
            str(tuple(r))
            for table in ("fitness_device_activities", "fitness_audit", "fitness_bot_actions")
            for r in db.execute(text(f"SELECT * FROM {table}"))
        ]
    assert len(stored) == 1
    assert not [c for c in columns if any(w in c for w in ("lat", "long", "position", "file"))]
    texts = [
        answer.text,
        ready.get(f"{API}/workouts/{workout_id}").text,
        ready.get(f"{API}/devices/activities").text,
        json.dumps(ready.get(f"{API}/export").json()),
        caplog.text,
        *everything,
    ]
    semicircles = [LAT, LONG, LAT + 900, LONG + 900, LAT - 900, LONG - 900, LAT + 1, LONG - 1]
    degrees = [f"{LAT * 180 / 2**31:.3f}"[:6], f"{LONG * 180 / 2**31:.3f}"[:6]]  # 54.64, 25.22
    for body in texts:
        assert not [n for n in semicircles if str(n) in body]
        assert not [d for d in degrees if d in body]
        assert name not in body and "Watch of Ann" not in body
    # nothing per second: 825 records went by; the longest list kept is the 7 set spans
    kept = _everything(answer.json()) + _everything(ready.get(f"{API}/export").json())
    assert max(len(x) for x in kept if isinstance(x, list)) < 60
    # and the file's bytes are nowhere: not in the data folder, not in the database
    data_dir = ready.app.state.fitness_config.data_dir  # type: ignore[attr-defined]
    assert not data_dir.exists() or not [p for p in data_dir.rglob("*") if p.is_file()]
    assert all(len(str(value)) < 2000 for row in stored for value in row)


def test_device_name_comes_from_our_table(
    ready: TestClient, clock: Clock, factory: sessionmaker[Session]
) -> None:
    switch(ready)
    clock.set(MON, 20)
    evil = "<script>alert(1)</script>'; DROP TABLE fitness_members;--"
    known = upload(ready, fb.strength(EVENING, product_name=evil, sport_name=evil)).json()
    unknown = upload(ready, fb.strength(MORNING, manufacturer=9_999, product_name=evil)).json()
    assert known["device"] == "Garmin Forerunner 265" and unknown["device"] is None
    assert [r.device for r in rows(factory)] == ["Garmin Forerunner 265", None]
    everything = ready.get(f"{API}/devices/activities").text + json.dumps(
        ready.get(f"{API}/export").json()
    )
    assert "script" not in everything and "DROP TABLE" not in everything


def test_device_name_is_shown(ready: TestClient, clock: Clock) -> None:
    """Garmin's attribution rule: the device is named wherever its numbers are shown."""
    switch(ready)
    workout_id = session(ready, clock)
    upload(ready, fb.strength(EVENING, product=fb.FENIX7))
    shown = device_of(ready, workout_id)
    assert shown is not None and shown["device"] == "Garmin Fenix 7"
    assert ready.get(f"{API}/devices/activities").json()["activities"][0]["device"] == (
        "Garmin Fenix 7"
    )


def test_calories_are_marked_rough(ready: TestClient, clock: Clock) -> None:
    switch(ready)
    clock.set(MON, 20)
    a = upload(ready, fb.strength(EVENING)).json()
    assert (a["kcal"], a["kcal_rough"]) == (310, True)
    none = upload(ready, fb.strength(MORNING, kcal=None)).json()
    assert (none["kcal"], none["kcal_rough"]) == (None, False)


def test_not_a_fit_file_is_refused(ready: TestClient, factory: sessionmaker[Session]) -> None:
    """Every bad body gets a short answer of ours and stores nothing."""
    switch(ready)
    fit = fb.strength(EVENING)
    cases = [
        (b"", "not a FIT file"),
        (b"just some text, long enough to be more than a header", "not a FIT file"),
        (fit[:300], "damaged"),
        (fb.zipped(("a.fit", fit), ("b.txt", b"x")), "nothing else"),
        (fb.zipped(("a.fit", b"\x00" * (devices.MAX_BYTES + 1))), "larger than 8 MB"),
        (fb.strength(datetime(2031, 1, 1, 10, 0)), "not a real one"),  # years in the future
    ]
    for body, words in cases:
        r = upload(ready, body)
        code = r.json()["detail"]["code"]
        assert code == ("too_big" if "8 MB" in words else "not_a_fit_file"), (words, r.text)
        assert r.status_code == (413 if code == "too_big" else 400)
        assert words in r.json()["detail"]["message"]
    # the body is capped whatever the headers say
    big = b"\x00" * (devices.MAX_BYTES + 1)
    assert upload(ready, big).status_code == 413  # Content-Length says so
    chunks = (big[i : i + 1024 * 1024] for i in range(0, len(big), 1024 * 1024))
    streamed = ready.post(f"{API}/devices/activities", content=chunks, headers=OCTET)
    assert streamed.status_code == 413 and streamed.json()["detail"]["code"] == "too_big"
    # only the raw file is taken: a form another site could post is not
    for kind in ("text/plain", "multipart/form-data; boundary=x", "application/json"):
        r = upload(ready, fit, {"Content-Type": kind})
        assert r.status_code == 415 and r.json()["detail"]["code"] == "bad_type"
    assert rows(factory) == []


def test_export_and_delete_cover_watch_data(
    ready: TestClient, clock: Clock, factory: sessionmaker[Session]
) -> None:
    """The export holds the rows; one call deletes them all."""
    switch(ready)
    workout_id = session(ready, clock)
    first = upload(ready, fb.strength(EVENING)).json()
    upload(ready, fb.run(MORNING))
    exported = ready.get(f"{API}/export").json()["tables"]["fitness_device_activities"]
    assert [r["sport"] for r in exported] == ["strength", "run"]
    assert exported[0]["workout_id"] == workout_id and exported[0]["zones"] == list(fb.ZONES)
    # one activity
    assert ready.delete(f"{API}/devices/activities/{first['id']}").status_code == 204
    assert ready.delete(f"{API}/devices/activities/{first['id']}").status_code == 404
    assert device_of(ready, workout_id) is None
    # all of it
    upload(ready, fb.strength(EVENING))
    assert ready.delete(f"{API}/devices/activities").json() == {"deleted": 2}
    assert rows(factory) == [] and device_of(ready, workout_id) is None
    state = ready.get(f"{API}/devices/watch").json()
    assert (state["on"], state["activities"]) == (True, 0)  # the switch is the member's own
    assert audit(factory)[-1] == ("watch_delete", "n:2")
    assert ready.get(f"{API}/export").json()["tables"]["fitness_device_activities"] == []


def test_another_members_activity_is_not_found(ready: TestClient, clock: Clock) -> None:
    switch(ready)
    workout_id = session(ready, clock)
    mine = upload(ready, fb.strength(EVENING)).json()
    ready.post("/api/auth/logout")
    login(ready, OTHER)
    switch(ready)
    url = f"{API}/devices/activities/{mine['id']}"
    assert ready.get(url).status_code == 404
    assert ready.delete(url).status_code == 404
    assert ready.post(f"{url}/match", json={"workout_id": None}).status_code == 404
    assert ready.get(f"{API}/devices/activities").json()["activities"] == []
    assert ready.delete(f"{API}/devices/activities").json() == {"deleted": 0}
    # the same file is this member's own activity, and never lands on the other's session
    theirs = upload(ready, fb.strength(EVENING))
    assert theirs.status_code == 201 and theirs.json()["id"] != mine["id"]
    assert (theirs.json()["workout_id"], theirs.json()["candidates"]) == (None, [])
    r = ready.post(f"{API}/devices/activities/{theirs.json()['id']}/match",
                   json={"workout_id": workout_id})  # fmt: skip
    assert r.status_code == 404
    ready.post("/api/auth/logout")
    login(ready)
    assert ready.get(url).json()["workout_id"] == workout_id


def test_an_open_session_is_matched_by_its_logged_sets(ready: TestClient, clock: Clock) -> None:
    """Uploaded while the session is still open: its window runs to the last logged set."""
    switch(ready)
    clock.set(MON, 18)
    w = start(ready, MON, "open")
    ex = w["exercises"][0]
    for i, minute in enumerate((35, 40, 45)):
        clock.set(MON, 18, minute)
        body = {"workout_exercise_id": ex["id"], "set_index": i, "done": True, "client_ts": 1,
                "weight_kg": 60, "reps": 8}  # fmt: skip
        assert ready.put(f"{API}/workouts/{w['id']}/sets/open-{i}", json=body).status_code == 200
    a = upload(ready, fb.strength(EVENING + timedelta(minutes=1))).json()
    assert (a["match"], a["workout_id"]) == ("auto", w["id"])


def test_linking_telegram_keeps_the_hub_rows_watch_switch(
    ready: TestClient, clock: Clock, factory: sessionmaker[Session]
) -> None:
    """A Hub member with watch data links a fresh Telegram account: the Telegram row's
    switches come over, and the yes to watch data stays with the data it allows."""
    from homehub_fitness.services import members

    switch(ready)
    clock.set(MON, 20)
    upload(ready, fb.strength(EVENING))
    now = datetime(2026, 11, 30, 20, 0)
    with factory() as db:
        members.create_telegram(
            db, tg_user_id=777, display_name="Al", now=now, status="active",
            settings={"announce_prs": True},
        )  # fmt: skip
        row = members.link(db, core_user_id=1, tg_user_id=777, now=now)
        db.commit()
        assert row.id == 1 and row.settings["announce_prs"] is True
        assert row.settings["watch"] is True
    assert ready.get(f"{API}/devices/watch").json()["on"] is True
    assert upload(ready, fb.strength(MORNING)).status_code == 201
