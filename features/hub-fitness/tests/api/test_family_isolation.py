"""People stay apart in the Hub API: the core's isolation harness on every fitness route.

Fitness keeps its member model (``user_id`` = member id = the core user id of a Hub person; no
``space_id``), so the harness's snapshot is the module's own (:mod:`tests.family`): every row of
every member table, the photo files included. Two worlds, ``bob`` seeds first so ids match, then
``ann``; ``bob`` reads, uses ``ann``'s ids, and calls every write route; ``ann`` must not move.
The ``seed`` moves the worlds' clock back to make history (a suggestion needs five weeks) and
always ends on the fixed Monday, so every world reads the same day.
"""

from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from homehub.testing import add_user, assert_no_raw_sql, client_for, route_census
from homehub.testing.isolation import IsolationCase, run_isolation

import homehub_fitness
from homehub_fitness.services import account
from tests import fit_builder as fb
from tests.conftest import EXAMPLE, TODAY, Clock
from tests.family import make_app, member_id_of, snapshot

API = "/api/fitness"
WEEK = TODAY.strftime("%G-W%V")
SETUP_DAY = date(2026, 10, 26)  # five weeks back: the kcal suggestion waits 28 days
SLOTS = ("breakfast", "lunch", "snack", "dinner")
PLAN_SEED = {"seed": 7}  # the same plan for everyone: catalog ids in paths are then the same
OCTET = {"Content-Type": "application/octet-stream"}
GROUP_CHAT = -1001234567890
NO_MEMBER = 999_999  # a member id nobody has: the owner routes' target in the walk


def _ok(r: Any, *codes: int) -> Any:
    assert r.status_code in (codes or (200,)), (
        f"{r.request.method} {r.request.url.path}: {r.status_code}"
    )
    return r.json() if r.content and "json" in r.headers.get("content-type", "") else None


def clock_of(client: TestClient) -> Clock:
    clock: Clock = client.app.state.family_clock  # type: ignore[attr-defined]
    return clock


def family_app(folder: Path) -> FastAPI:
    """``make_app`` with a settable clock that starts (and every seed ends) on ``TODAY``."""
    app = make_app(folder)
    clock = Clock()
    app.state.family_clock = clock
    app.state.fitness_clock = lambda: clock.today
    app.state.fitness_now = lambda: clock.now
    return app


# ---------------------------------------------------------------------------------------------
# Seed: one person's data through the API, ``tag`` in every free-text field


def _history(client: TestClient, tag: str) -> None:
    """Set up five weeks back, plan three weeks, log two weeks of meals, weigh in 35 days."""
    clock = clock_of(client)
    clock.set(SETUP_DAY)
    _ok(client.post(f"{API}/setup", json=EXAMPLE), 201)
    for monday in (date(2026, 11, 16), date(2026, 11, 23), TODAY):
        clock.set(monday)
        _ok(client.post(f"{API}/plans/{monday.strftime('%G-W%V')}/generate", json=PLAN_SEED), 201)
    clock.set(TODAY)
    days = [TODAY - timedelta(days=i) for i in range(1, 15)]
    for n, (d, s) in enumerate((d, s) for d in days for s in SLOTS):
        body = {"status": "eaten", "client_id": f"{tag}-l{n}", "client_ts": 1}
        _ok(client.put(f"{API}/logs/{d}/{s}", json=body))
    first = TODAY - timedelta(days=35)
    for i in range(35):
        kg = round(87.0 - 0.2 / 7 * i, 2)
        _ok(client.put(f"{API}/weights/{first + timedelta(days=i)}", json={"kg": kg}))


def _workout(client: TestClient, tag: str, cid: str, at: int) -> dict[str, Any]:
    """Today's session with two sets on its first exercise and a note; finished when ``at``."""
    clock = clock_of(client)
    clock.set(TODAY, at)
    w = _ok(client.post(f"{API}/workouts", json={"date": str(TODAY), "client_id": cid}), 200, 201)
    ex = w["exercises"][0]
    for i in range(2):
        timed = ex["measure"] == "seconds"
        body = {
            "workout_exercise_id": ex["id"], "set_index": i, "done": True, "client_ts": 1,
            "weight_kg": None if timed else 60, "reps": None if timed else 8,
            "seconds": 40 if timed else None,
        }  # fmt: skip
        _ok(client.put(f"{API}/workouts/{w['id']}/sets/{cid}-s{i}", json=body))
    _ok(client.patch(f"{API}/workouts/{w['id']}/exercises/{ex['id']}", json={"note": tag}))
    return {"workout": w, "we_id": ex["id"], "client_id": f"{cid}-s0"}


def seed(client: TestClient, tag: str) -> dict[str, Any]:
    clock = clock_of(client)
    _history(client, tag)
    # A suggestion (the kcal one: the trend is slower than the goal), left pending: mutate
    # accepts it, a real write next to the other person's own pending one.
    items = _ok(client.get(f"{API}/suggestions"))["items"]
    kcal = next(s for s in items if s["kind"] == "kcal")
    # Meals today: one eaten, an extra with the tag, an "other" with the tag.
    day = str(TODAY)
    log = {"status": "other", "kcal": 300, "label": tag, "client_id": f"{tag}-o", "client_ts": 1}
    _ok(client.put(f"{API}/logs/{day}/lunch", json=log))
    extra = {"kcal": 120, "label": tag, "client_id": f"{tag}-x", "client_ts": 1}
    log_id = _ok(client.post(f"{API}/logs/{day}/extras", json=extra), 201)["id"]
    # Shopping: a tick, week prefs, an owner price, a shop without an item.
    shopping = _ok(client.get(f"{API}/shopping/{WEEK}"))
    ingredient_id = next(i["ingredient_id"] for g in shopping["sections"] for i in g["items"])
    tick = {"checked": True, "client_ts": 1}
    _ok(client.put(f"{API}/shopping/{WEEK}/items/{ingredient_id}", json=tick))
    _ok(client.put(f"{API}/shopping/{WEEK}/prefs", json={"shop_id": "lidl", "days": [1, 2, 3]}))
    price = {"shop_id": "lidl", "price_eur": 2.49, "amount": 500, "unit": "g"}
    _ok(client.put(f"{API}/prices/{ingredient_id}", json=price))
    _ok(client.put(f"{API}/availability/{ingredient_id}/maxima", json={"available": False}))
    # Program and two sessions: one finished (with a watch file), one open for the walk.
    program = _ok(client.get(f"{API}/program"))
    slot_id = program["program"]["days"][0]["slots"][0]["id"]
    program_day_id = program["program"]["days"][0]["id"]
    done = _workout(client, tag, f"{tag}-w1", 6)
    clock.set(TODAY, 7)
    _ok(client.post(f"{API}/workouts/{done['workout']['id']}/finish", json={"rpe": 6}))
    _ok(client.put(f"{API}/devices/watch", json={"on": True}))
    fit = fb.strength(datetime(TODAY.year, TODAY.month, TODAY.day, 6, 2))
    r = client.post(f"{API}/devices/activities", content=fit, headers=OCTET)
    activity_id = _ok(r, 201)["id"]
    open_ = _workout(client, tag, f"{tag}-w2", 7)
    workout_id, we_id = open_["workout"]["id"], open_["we_id"]
    # A swap "from now on" on the open session; exercise prefs; notify settings.
    alts = _ok(client.get(f"{API}/workouts/{workout_id}/exercises/{we_id}/alternatives"))
    swap_to = alts["items"][0]["exercise_id"]
    body = {"exercise_id": swap_to, "scope": "program"}
    _ok(client.post(f"{API}/workouts/{workout_id}/exercises/{we_id}/swap", json=body))
    swaps = _ok(client.get(f"{API}/exercise-swaps"))["items"]
    exercise_id = swaps[0]["exercise_id"]
    _ok(client.put(f"{API}/exercises/{exercise_id}/prefs", json={"step_kg": 2.5}))
    _ok(client.put(f"{API}/notify", json={"preview_time": "19:30", "cards": "all"}))
    plan = _ok(client.get(f"{API}/plans/{WEEK}"))
    entry_day, entry = next(
        (d["date"], e)
        for d in plan["days"]
        for e in d["entries"]
        if d["date"] > day and e["recipe_id"]
    )
    clock.set(TODAY)
    return {
        "week": WEEK,
        "day": day,
        "slot": "lunch",
        "entry_day": entry_day,
        "entry_slot": entry["slot"],
        "recipe_id": entry["recipe_id"],
        "plan_version": plan["version"],
        "ingredient_id": ingredient_id,
        "shop_id": "maxima",
        "exercise_id": exercise_id,
        "swap_to": swap_to,
        "workout_id": workout_id,
        "done_workout_id": done["workout"]["id"],
        "we_id": we_id,
        "client_id": open_["client_id"],
        "slot_id": slot_id,
        "program_day_id": program_day_id,
        "sid": kcal["id"],
        "log_id": log_id,
        "activity_id": activity_id,
        "member_id": NO_MEMBER,
        "chat_id": GROUP_CHAT,
        "file": sorted(client.app.state.fitness_catalog.media.paths)[0],  # type: ignore[attr-defined]
    }


# ---------------------------------------------------------------------------------------------
# Writes


def mutate(client: TestClient, ids: dict[str, Any]) -> None:
    """Every unsafe route on the caller's own ids, then a third person's export and purge."""
    w, we, day, week = ids["workout_id"], ids["we_id"], ids["day"], ids["week"]
    calls: list[tuple[str, str, Any]] = [
        ("PUT", "/profile", EXAMPLE | {"weight_kg": 85}),
        ("POST", "/profile/preview", EXAMPLE),
        ("POST", "/setup", EXAMPLE),
        ("PUT", f"/weights/{day}", {"kg": 84.5}),
        ("DELETE", f"/weights/{day}", None),
        ("PUT", f"/logs/{day}/dinner", {"status": "eaten", "client_id": "m-l", "client_ts": 2}),
        ("DELETE", f"/logs/{day}/dinner", None),
        ("POST", f"/logs/{day}/extras", {"kcal": 50, "client_id": "m-x", "client_ts": 2}),
        ("DELETE", f"/logs/{day}/extras/{ids['log_id']}", None),
        ("PATCH", f"/plans/{week}/entries/{ids['entry_day']}/{ids['entry_slot']}",
         {"plan_version": ids["plan_version"], "locked": True}),
        ("PUT", f"/shopping/{week}/items/{ids['ingredient_id']}",
         {"at_home": True, "client_ts": 3}),
        ("PUT", f"/shopping/{week}/prefs", {"shop_id": "rimi"}),
        ("DELETE", f"/shopping/{week}/items", None),
        ("PUT", f"/prices/{ids['ingredient_id']}", {"price_eur": 3, "amount": 1000, "unit": "g"}),
        ("DELETE", f"/prices/{ids['ingredient_id']}", None),
        ("PUT", f"/availability/{ids['ingredient_id']}/{ids['shop_id']}", {"available": True}),
        ("DELETE", f"/availability/{ids['ingredient_id']}/{ids['shop_id']}", None),
        ("PUT", f"/exercises/{ids['exercise_id']}/prefs", {"rest_s": 120}),
        ("PATCH", f"/workouts/{w}/exercises/{we}", {"note": "mutated"}),
        ("PATCH", f"/workouts/{w}", {"rpe": 9}),  # how hard it was
        ("PUT", f"/workouts/{w}/sets/{ids['client_id']}",
         {"workout_exercise_id": we, "set_index": 0, "done": True, "client_ts": 9, "reps": 5}),
        ("DELETE", f"/workouts/{w}/sets/{ids['client_id']}", None),
        ("POST", f"/workouts/{w}/exercises", {"exercise_id": "plank"}),
        ("DELETE", f"/workouts/{w}/exercises/{we}", None),
        ("POST", f"/workouts/{w}/finish", {}),
        ("POST", "/workouts", {"date": day, "client_id": "m-w"}),
        ("POST", f"/devices/activities/{ids['activity_id']}/match", {"workout_id": None}),
        ("UPLOAD", "/devices/activities", fb.strength(datetime(2026, 11, 30, 7, 5))),
        ("DELETE", f"/devices/activities/{ids['activity_id']}", None),
        ("DELETE", "/devices/activities", None),
        ("PUT", "/devices/watch", {"on": False}),
        ("PUT", "/notify", {"preview": "off"}),
        ("PUT", "/notify/email", {"address": "m@example.org", "consent": True,
                                  "consent_version": "2026-12c"}),
        ("POST", "/notify/email/code", None),
        ("POST", "/notify/email/confirm", {"code": "123456"}),
        ("DELETE", "/notify/email", None),
        ("POST", f"/suggestions/{ids['sid']}/apply", {}),
        ("POST", f"/suggestions/{ids['sid']}/dismiss", None),
        ("DELETE", f"/exercise-swaps/{ids['exercise_id']}", None),
        ("PATCH", f"/program/slots/{ids['slot_id']}", {"sets": 4}),
        ("POST", "/program/generate", {}),
        ("POST", "/group/link-code", None),
        ("PUT", f"/group/chats/{ids['chat_id']}", {"announce_prs": False}),
        *(
            ("POST", f"/group/members/{ids['member_id']}/{action}", None)
            for action in ("approve", "decline", "remove")
        ),
        *(
            ("POST", f"/group/members/{ids['member_id']}/email/{action}", {"stamp": 0})
            for action in ("approve", "decline")
        ),
    ]  # fmt: skip
    # The routes that need an answer first: regenerate then undo, swaps to a real alternative.
    version = _ok(client.post(f"{API}/plans/{week}/generate", json=PLAN_SEED), 201)["version"]
    _ok(client.post(f"{API}/plans/{week}/undo", json={"plan_version": version}))
    alts = _ok(client.get(f"{API}/workouts/{w}/exercises/{we}/alternatives"))["items"]
    body = {"exercise_id": alts[0]["exercise_id"], "scope": "today"}
    _ok(client.post(f"{API}/workouts/{w}/exercises/{we}/swap", json=body))
    alts = _ok(client.get(f"{API}/program/slots/{ids['slot_id']}/alternatives"))["items"]
    body = {"exercise_id": alts[0]["exercise_id"]}
    _ok(client.post(f"{API}/program/slots/{ids['slot_id']}/swap", json=body))
    for method, path, body in calls:
        if method == "UPLOAD":
            r = client.post(API + path, content=body, headers=OCTET)
        else:
            r = client.request(method, API + path, **({} if body is None else {"json": body}))
        assert r.status_code < 500, f"{method} {path}: {r.status_code}"
    _third_person(client.app)  # type: ignore[arg-type]


def _third_person(app: FastAPI) -> None:
    """A throwaway third person: seeded, exported, then purged through the module's hook."""
    add_user(app, "cat")
    with client_for(app, "cat") as cat:
        seed(cat, "CAT-3b8e")
        exported = cat.get(f"{API}/export")
        assert exported.status_code == 200 and b"CAT-3b8e" in exported.content
    module = next(m for m in app.state.modules if m.name == "fitness")
    assert module.spec.purge_user is not None
    with app.state.session_factory() as db:
        from tests.family import core_user_id

        module.spec.purge_user(db, core_user_id(app, "cat"))
        db.commit()
    assert snapshot(app, "cat") == {}


# A valid body per unsafe route (the foreign-id walk sends them with the other person's ids).
SET = {"workout_exercise_id": 1, "set_index": 0, "done": True, "client_ts": 1, "reps": 5}
BODIES: dict[tuple[str, str], Any] = {
    ("PUT", "/api/fitness/availability/{ingredient_id}/{shop_id}"): {"available": True},
    ("DELETE", "/api/fitness/availability/{ingredient_id}/{shop_id}"): None,
    ("DELETE", "/api/fitness/devices/activities"): None,
    ("DELETE", "/api/fitness/devices/activities/{activity_id}"): None,
    ("POST", "/api/fitness/devices/activities/{activity_id}/match"): {"workout_id": None},
    ("PUT", "/api/fitness/devices/watch"): {"on": True},
    ("DELETE", "/api/fitness/exercise-swaps/{exercise_id}"): None,
    ("PUT", "/api/fitness/exercises/{exercise_id}/prefs"): {"rest_s": 90},
    ("PUT", "/api/fitness/group/chats/{chat_id}"): {"announce_prs": True},
    ("POST", "/api/fitness/group/link-code"): None,
    ("POST", "/api/fitness/group/members/{member_id}/approve"): None,
    ("POST", "/api/fitness/group/members/{member_id}/decline"): None,
    ("POST", "/api/fitness/group/members/{member_id}/remove"): None,
    ("POST", "/api/fitness/group/members/{member_id}/email/approve"): {"stamp": 0},
    ("POST", "/api/fitness/group/members/{member_id}/email/decline"): {"stamp": 0},
    ("POST", "/api/fitness/logs/{day}/extras"): {"kcal": 10, "client_id": "f-x", "client_ts": 1},
    ("DELETE", "/api/fitness/logs/{day}/extras/{log_id}"): None,
    ("PUT", "/api/fitness/logs/{day}/{slot}"): {
        "status": "eaten",
        "client_id": "f",
        "client_ts": 1,
    },
    ("DELETE", "/api/fitness/logs/{day}/{slot}"): None,
    ("PUT", "/api/fitness/notify"): {"preview": "off"},
    ("PUT", "/api/fitness/notify/email"): {
        "address": "f@example.org",
        "consent": True,
        "consent_version": "2026-12c",
    },
    ("DELETE", "/api/fitness/notify/email"): None,
    ("POST", "/api/fitness/notify/email/code"): None,
    ("POST", "/api/fitness/notify/email/confirm"): {"code": "123456"},
    ("PATCH", "/api/fitness/plans/{week}/entries/{day}/{slot}"): {
        "plan_version": 1,
        "locked": True,
    },
    ("POST", "/api/fitness/plans/{week}/generate"): {},
    ("POST", "/api/fitness/plans/{week}/undo"): {"plan_version": 1},
    ("PUT", "/api/fitness/prices/{ingredient_id}"): {"price_eur": 1, "amount": 1, "unit": "pcs"},
    ("DELETE", "/api/fitness/prices/{ingredient_id}"): None,
    ("PUT", "/api/fitness/profile"): EXAMPLE,
    ("POST", "/api/fitness/profile/preview"): EXAMPLE,
    ("POST", "/api/fitness/program/generate"): {},
    ("PATCH", "/api/fitness/program/slots/{slot_id}"): {"sets": 3},
    ("POST", "/api/fitness/program/slots/{slot_id}/swap"): {"exercise_id": "push-up"},
    ("POST", "/api/fitness/setup"): EXAMPLE,
    ("DELETE", "/api/fitness/shopping/{week}/items"): None,
    ("PUT", "/api/fitness/shopping/{week}/items/{ingredient_id}"): {
        "checked": False,
        "client_ts": 1,
    },
    ("PUT", "/api/fitness/shopping/{week}/prefs"): {"shop_id": "lidl"},
    ("POST", "/api/fitness/suggestions/{sid}/apply"): {},
    ("POST", "/api/fitness/suggestions/{sid}/dismiss"): None,
    ("PUT", "/api/fitness/weights/{day}"): {"kg": 80},
    ("DELETE", "/api/fitness/weights/{day}"): None,
    ("POST", "/api/fitness/workouts"): {"date": str(TODAY), "client_id": "f-w"},
    ("POST", "/api/fitness/workouts/{workout_id}/exercises"): {"exercise_id": "plank"},
    ("DELETE", "/api/fitness/workouts/{workout_id}/exercises/{we_id}"): None,
    ("PATCH", "/api/fitness/workouts/{workout_id}/exercises/{we_id}"): {"note": "x"},
    ("PATCH", "/api/fitness/workouts/{workout_id}"): {"rpe": 3},
    ("POST", "/api/fitness/workouts/{workout_id}/exercises/{we_id}/swap"): {
        "exercise_id": "push-up",
        "scope": "today",
    },
    ("POST", "/api/fitness/workouts/{workout_id}/finish"): {},
    ("PUT", "/api/fitness/workouts/{workout_id}/sets/{client_id}"): SET,
    ("DELETE", "/api/fitness/workouts/{workout_id}/sets/{client_id}"): None,
}

EXEMPT = {
    (
        "GET",
        "/api/fitness/agent/bot",
    ): "bearer HUB_AGENT_TOKEN, no login; counts only: test_agent_bot_returns_counts_only",
    (
        "POST",
        "/api/fitness/devices/activities",
    ): "a file upload (application/octet-stream, not JSON); seeded and called in mutate, "
    "and test_watch_upload_lands_on_the_caller_only",
}

# The owner routes act on *another* member by design and answer 403 ``not_owner`` to both test
# people whatever the id; the walk gives them one id nobody has, and
# test_owner_routes_refuse_both_people checks own, other and unknown ids.
OWNER_ROUTES = [
    (m, p) for (m, p) in BODIES if p.startswith("/api/fitness/group/members/{member_id}")
]

CASE = IsolationCase(
    module="fitness",
    make_app=family_app,
    seed=seed,
    mutate=mutate,
    bodies=BODIES,
    exempt=EXEMPT,
    param_keys={
        ("PATCH", "/api/fitness/plans/{week}/entries/{day}/{slot}"): {
            "day": "entry_day",
            "slot": "entry_slot",
        },
        ("GET", "/api/fitness/plans/{week}/entries/{day}/{slot}/alternatives"): {
            "day": "entry_day",
            "slot": "entry_slot",
        },
    },
    foreign_bodies=[
        (
            "PUT",
            "/api/fitness/workouts/{workout_id}/sets/{client_id}",
            lambda own, other: SET | {"workout_exercise_id": other["we_id"]},
        ),
        (
            "POST",
            "/api/fitness/devices/activities/{activity_id}/match",
            lambda own, other: {"workout_id": other["done_workout_id"]},
        ),
        (
            "POST",
            "/api/fitness/workouts",
            # tomorrow: today's open session would be resumed before the day is looked at
            lambda own, other: {
                "date": str(TODAY + timedelta(days=1)),
                "client_id": "f-pd",
                "program_day_id": other["program_day_id"],
            },
        ),
    ],
    query={("GET", "/api/fitness/prices/{ingredient_id}/resolved"): {"shop_id": "lidl"}},
    snapshot=snapshot,
    foreign_ok=(404,),
)


def test_run_isolation(tmp_path: Path) -> None:
    run_isolation(CASE, tmp_path)


# ---------------------------------------------------------------------------------------------
# What the walk leaves out, each with its own test


def test_declared_for_everyone_with_personal_data(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    module = next(m for m in app.state.modules if m.name == "fitness")
    assert (module.spec.access, module.spec.spaces) == ("all", "personal")
    assert module.spec.purge_user is not None and module.spec.purge_space is not None
    assert route_census(app, "fitness")  # the walk has routes to census


def _two_people(tmp_path: Path) -> FastAPI:
    app = family_app(tmp_path)
    add_user(app, "zoe", role="owner")
    add_user(app, "ann")
    add_user(app, "bob")
    return app


def test_agent_bot_returns_counts_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The agent token works for the box: counts and states, never a name or a value."""
    from homehub_fitness.services import group, members

    monkeypatch.setenv("HUB_AGENT_TOKEN", "agent-token-for-tests")
    app = _two_people(tmp_path)
    with app.state.session_factory() as db:
        for n, status in enumerate(("active", "pending")):
            row = members.create_telegram(
                db, tg_user_id=7000 + n, display_name=f"ANN-91c4 {n}", tg_username=f"ANN91c4{n}",
                now=datetime(2026, 11, 30, 7), status=status, consent_version="2026-12",
            )  # fmt: skip
            group.enqueue(db, row.tg_user_id or 0, "text", {"text": "ANN-91c4"}, row.created_at)
        db.commit()
    with client_for(app, "bob") as bob:
        headers = {"Authorization": "Bearer agent-token-for-tests"}
        r = bob.get(f"{API}/agent/bot", headers=headers)
        assert r.status_code == 200
        body = r.json()
        assert set(body) == {
            "running", "last_seen_at", "members_active", "pending", "outbox_waiting",
            "chats_allowed",
        }  # fmt: skip
        assert body["members_active"] == 1 and body["pending"] == 1
        assert all(isinstance(body[k], bool | int) for k in set(body) - {"last_seen_at"})
        for path in ("/agent/bot", "/agent/media", "/agent/outbound"):
            r = bob.get(API + path, headers=headers)
            assert r.status_code == 200 and b"ANN" not in r.content and b"91c4" not in r.content
        assert bob.get(f"{API}/agent/bot").status_code == 401  # a login is not the token


def test_watch_upload_lands_on_the_caller_only(tmp_path: Path) -> None:
    """The upload (raw bytes, so outside the JSON walk): bob's file is bob's; ann sees none."""
    app = _two_people(tmp_path)
    with client_for(app, "ann") as ann, client_for(app, "bob") as bob:
        for c in (ann, bob):
            _ok(c.post(f"{API}/setup", json=EXAMPLE), 201)
            _ok(c.put(f"{API}/devices/watch", json={"on": True}))
        before = snapshot(app, "ann")
        fit = fb.strength(datetime(TODAY.year, TODAY.month, TODAY.day, 6, 2))
        r = bob.post(f"{API}/devices/activities", content=fit, headers=OCTET)
        activity_id = _ok(r, 201)["id"]
        assert snapshot(app, "ann") == before
        assert _ok(ann.get(f"{API}/devices/activities"))["activities"] == []
        assert ann.get(f"{API}/devices/activities/{activity_id}").status_code == 404
        assert [a["id"] for a in _ok(bob.get(f"{API}/devices/activities"))["activities"]] == [
            activity_id
        ]


def test_owner_routes_refuse_both_people(tmp_path: Path) -> None:
    """The group panel's routes act on another member by design; to a person who is not the
    fitness owner they answer 403 ``not_owner`` for their own id, the other's and an unknown one."""
    app = _two_people(tmp_path)
    with client_for(app, "ann") as ann, client_for(app, "bob") as bob:
        for c in (ann, bob):
            _ok(c.get(f"{API}/group/me"))  # makes the member rows
        ids = [member_id_of(app, "ann"), member_id_of(app, "bob"), NO_MEMBER]
        before = snapshot(app, "ann"), snapshot(app, "bob")
        for c in (ann, bob):
            for method, path in OWNER_ROUTES:
                for member_id in ids:
                    body = {"stamp": 0} if "/email/" in path else None
                    url = path.replace("{member_id}", str(member_id))
                    r = c.request(method, url, json=body)
                    assert r.status_code == 403, (method, path)
                    assert r.json()["detail"]["code"] == "not_owner"
            assert c.get(f"{API}/group").status_code == 403
            r = c.put(f"{API}/group/chats/{GROUP_CHAT}", json={"announce_prs": False})
            assert r.status_code == 403
        assert (snapshot(app, "ann"), snapshot(app, "bob")) == before


# Raw SQL the source scan finds, each on purpose: none of it reads a member's rows.
RAW_SQL_ALLOWED = {
    "models.py:text(": "partial-index predicates in the table definitions (DDL)",
    "bot/runner.py:text(": "the bot's start-up check reads alembic_version (no member data)",
    "engine/shopping.py: table(": "PriceBook.table(), a method name, not SQL",
}

# Places that use SQLAlchemy Core tables or the core's own tables on purpose. Member rows found
# through the one map export and delete use (``account.scopes()``), and the CLI that names a Hub
# login. Anything else that needs them must be named here first.
CORE_TABLE_PLACES = {
    "services/account.py": "scopes(), root_tables(), export, delete_all, purge_user",
    "services/members.py": "has_data: any row in a root table, by member id",
    "__main__.py": "the CLI looks up a Hub login (homehub.core.models.User) by name",
    "models.py": "TABLES: the table names (test_account checks every table is placed)",
}


def test_no_raw_sql() -> None:
    assert_no_raw_sql(Path(homehub_fitness.__file__).parent, allow=set(RAW_SQL_ALLOWED))


def test_core_tables_only_in_the_named_places() -> None:
    import re

    needle = re.compile(
        r"metadata\.tables|sorted_tables|root_tables\(\)|scopes\(\)|homehub\.core\.models"
    )
    root = Path(homehub_fitness.__file__).parent
    found = set()
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(root)
        if "migrations" in rel.parts:
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.lstrip().startswith("#") and needle.search(line):
                found.add(rel.as_posix())
    assert found == set(CORE_TABLE_PLACES)
    assert account.GLOBAL_TABLES  # left out of every snapshot on purpose
