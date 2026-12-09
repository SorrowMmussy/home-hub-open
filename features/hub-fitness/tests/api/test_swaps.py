"""Swaps the program remembers.

The example member trains 4 days in a gym as Intermediate: Upper A (Mon), Lower A (Wed),
Upper B (Fri), Lower B (Sat). Upper A starts with the bench press; Lower A ends with a plank.
"""

from datetime import date, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from homehub_fitness.models import Audit, ExerciseSwap, ProgramSlot
from homehub_fitness.services import workouts
from homehub_fitness.services.common import Ctx, FitnessError, require_profile
from tests.api.test_workouts import full_session, start
from tests.bot.fake import make_runtime
from tests.conftest import EXAMPLE, OTHER, Clock, login
from tests.members_data import dump

API = "/api/fitness"
MON = date(2026, 11, 30)
WED = date(2026, 12, 2)
BENCH, DB_BENCH, MACHINE, INCLINE = (
    "bench-press",
    "dumbbell-bench-press",
    "machine-chest-press",
    "incline-dumbbell-press",
)
LOG_TABLES = ("fitness_workouts", "fitness_workout_exercises", "fitness_workout_sets")


def program(client: TestClient) -> dict[str, Any]:
    out: dict[str, Any] = client.get(f"{API}/program").json()["program"]
    return out


def slots(p: dict[str, Any]) -> dict[str, list[str]]:
    return {d["name"]: [s["exercise_id"] for s in d["slots"]] for d in p["days"]}


def slot_of(p: dict[str, Any], exercise_id: str, day: str | None = None) -> dict[str, Any]:
    for d in p["days"]:
        for s in d["slots"]:
            if s["exercise_id"] == exercise_id and day in (None, d["name"]):
                found: dict[str, Any] = s
                return found
    raise AssertionError(f"{exercise_id} is not in the program")


def swap(client: TestClient, slot_id: int, to: str) -> dict[str, Any]:
    r = client.post(f"{API}/program/slots/{slot_id}/swap", json={"exercise_id": to})
    assert r.status_code == 200, r.text
    out: dict[str, Any] = r.json()
    return out


def options(client: TestClient, slot_id: int) -> dict[str, Any]:
    r = client.get(f"{API}/program/slots/{slot_id}/alternatives")
    assert r.status_code == 200, r.text
    out: dict[str, Any] = r.json()
    return out


def remembered(client: TestClient) -> dict[str, str]:
    items = client.get(f"{API}/exercise-swaps").json()["items"]
    return {i["exercise_id"]: i["replacement_id"] for i in items}


def edit(client: TestClient, slot_id: int, **body: Any) -> dict[str, Any]:
    r = client.patch(f"{API}/program/slots/{slot_id}", json=body)
    assert r.status_code == 200, r.text
    out: dict[str, Any] = r.json()
    return out


def ctx_of(db: Session, factory: sessionmaker[Session], member_id: int = 1) -> Ctx:
    at = datetime(2026, 11, 30, 7, 30)
    return make_runtime(factory).ctx_for(db, member_id, today=MON, now=lambda: at)


# --- the options ------------------------------------------------------------------------------


def test_the_api_offers_same_movement_first_then_same_muscle(ready: TestClient) -> None:
    p = program(ready)
    squat = slot_of(p, "back-squat")
    out = options(ready, squat["id"])
    tiers = [i["tier"] for i in out["items"]]
    assert tiers == ["same"] * tiers.count("same") + ["muscle"] * tiers.count("muscle")
    assert 0 < tiers.count("same") <= 5 and 0 < tiers.count("muscle") <= 3
    assert out["swapped_away"] == []
    ids = [i["exercise_id"] for i in out["items"]]
    in_day = set(slots(p)["Lower A"])
    assert not in_day & set(ids)  # leg press is in Lower A already: not offered
    assert "leg-press" in in_day and "goblet-squat" in ids
    for i in out["items"]:
        assert set(i) == {"exercise_id", "name_en", "equipment", "tier", "last"}
        assert i["last"] is None  # nothing logged yet
    assert ready.get(f"{API}/program/slots/999999/alternatives").status_code == 404


def test_the_logger_offers_the_same_options_with_their_tier(ready: TestClient) -> None:
    w = start(ready, MON, "w1")
    we = w["exercises"][0]
    items = ready.get(f"{API}/workouts/{w['id']}/exercises/{we['id']}/alternatives").json()["items"]
    slot = slot_of(program(ready), BENCH)
    assert items == options(ready, slot["id"])["items"]
    assert {i["tier"] for i in items} <= {"same", "muscle"}


def test_options_keep_the_programs_level_after_a_level_change(ready: TestClient) -> None:
    """The options follow the program's level, not the profile's: a level change without a new
    program does not widen them (and does not narrow them)."""
    slot = slot_of(program(ready), "back-squat")
    before = options(ready, slot["id"])
    r = ready.put(f"{API}/profile", json=EXAMPLE | {"experience": "experienced"})
    assert r.status_code == 200 and r.json()["program_outdated"] is True
    assert r.json()["profile"]["experience_label"] == "Advanced"
    assert options(ready, slot["id"]) == before
    assert program(ready)["experience_label"] == "Intermediate"  # the program's own level


# --- from now on -------------------------------------------------------------------------------


def test_swap_from_now_on_is_remembered_by_a_new_program(ready: TestClient) -> None:
    p = program(ready)
    bench = slot_of(p, BENCH)
    assert DB_BENCH in [i["exercise_id"] for i in options(ready, bench["id"])["items"]]
    out = swap(ready, bench["id"], DB_BENCH)
    assert out["swapped"] == {
        "from": BENCH,
        "to": DB_BENCH,
        "slots_changed": [bench["id"]],
        "slots_kept": [],
    }
    assert slots(out["program"])["Upper A"][0] == DB_BENCH
    assert out["program"]["id"] == p["id"]  # the same program, one slot changed
    items = ready.get(f"{API}/exercise-swaps").json()["items"]
    assert len(items) == 1
    assert (items[0]["exercise_id"], items[0]["name_en"]) == (BENCH, "Barbell bench press")
    assert (items[0]["replacement_id"], items[0]["replacement_name"]) == (
        DB_BENCH,
        "Dumbbell bench press",
    )
    assert items[0]["created_at"]

    new = ready.post(f"{API}/program/generate", json={})
    assert new.status_code == 201 and new.json()["id"] != p["id"]
    fresh = slots(new.json())
    assert fresh["Upper A"][0] == DB_BENCH  # the new program kept the choice
    assert all(BENCH not in day for day in fresh.values())
    # Nothing else moved: every other slot is what the generator picks without swaps.
    plain = slots(p)
    moved = [
        (day, n)
        for day, names in fresh.items()
        for n, x in enumerate(names)
        if plain[day][n] != x
    ]  # fmt: skip
    assert moved == [("Upper A", 0)]

    # Forgotten: the exercise is offered again, and the next new program takes it back.
    assert ready.delete(f"{API}/exercise-swaps/{BENCH}").status_code == 204
    assert ready.delete(f"{API}/exercise-swaps/{BENCH}").status_code == 404
    assert remembered(ready) == {}
    assert slots(program(ready))["Upper A"][0] == DB_BENCH  # forgetting changes no program
    again = ready.post(f"{API}/program/generate", json={})
    assert slots(again.json()) == plain


def test_swap_changes_every_slot_with_that_exercise_and_never_doubles_a_day(
    ready: TestClient,
) -> None:
    p = program(ready)
    # The program editor puts the bench press in two more days (free edits: other movements).
    edit(ready, slot_of(p, "lateral-raise", "Upper B")["id"], exercise_id=BENCH)
    edit(ready, slot_of(p, "cable-crunch", "Lower B")["id"], exercise_id=BENCH)
    assert remembered(ready) == {}  # neither edit was like for like
    p = program(ready)
    assert [d for d, names in slots(p).items() if BENCH in names] == [
        "Upper A",
        "Upper B",
        "Lower B",
    ]
    assert INCLINE in slots(p)["Upper B"]

    first = slot_of(p, BENCH, "Upper A")
    out = swap(ready, first["id"], INCLINE)
    after = slots(out["program"])
    assert after["Upper A"][0] == INCLINE and INCLINE in after["Lower B"]
    assert BENCH not in after["Upper A"] and BENCH not in after["Lower B"]
    # Upper B has the incline press already: its bench press stays and is reported.
    kept = slot_of(p, BENCH, "Upper B")["id"]
    assert out["swapped"]["slots_kept"] == [kept]
    assert sorted(out["swapped"]["slots_changed"]) == sorted(
        [first["id"], slot_of(p, BENCH, "Lower B")["id"]]
    )
    assert BENCH in after["Upper B"]
    for names in after.values():
        assert len(names) == len(set(names))
    warnings = ready.get(f"{API}/program").json()["warnings"]
    assert [(w["code"], w["slot_id"]) for w in warnings] == [("swap_ignored", kept)]
    # Sets, rest and priority of a changed slot stay.
    was, now = first, slot_of(out["program"], INCLINE, "Upper A")
    assert {k: now[k] for k in ("id", "order", "pattern", "priority", "sets", "rest_s")} == {
        k: was[k] for k in ("id", "order", "pattern", "priority", "sets", "rest_s")
    }


def test_swap_refuses_what_is_not_like_for_like(ready: TestClient, client: TestClient) -> None:
    p = program(ready)
    bench = slot_of(p, BENCH)

    def code(to: str, slot_id: int = bench["id"]) -> tuple[int, str]:
        r = ready.post(f"{API}/program/slots/{slot_id}/swap", json={"exercise_id": to})
        return r.status_code, r.json()["detail"]["code"]

    assert code("back-squat") == (400, "not_allowed")  # another movement, another muscle
    assert code(BENCH) == (400, "not_allowed")  # itself
    assert code("overhead-press") == (400, "not_allowed")  # already in that day
    assert code("no-such-exercise") == (400, "unknown_exercise")
    assert code(DB_BENCH, 999999) == (404, "not_found")
    assert ready.post(f"{API}/program/slots/{bench['id']}/swap", json={}).status_code == 422
    assert remembered(ready) == {} and program(ready) == p

    # Another member cannot see or swap my slots, and my swaps are mine.
    swap(ready, bench["id"], DB_BENCH)
    ready.post("/api/auth/logout")
    login(ready, OTHER)
    assert ready.post(f"{API}/setup", json=EXAMPLE).status_code == 201
    assert ready.get(f"{API}/program/slots/{bench['id']}/alternatives").status_code == 404
    r = ready.post(f"{API}/program/slots/{bench['id']}/swap", json={"exercise_id": MACHINE})
    assert r.status_code == 404
    assert remembered(ready) == {}
    assert ready.delete(f"{API}/exercise-swaps/{BENCH}").status_code == 404
    assert slots(program(ready))["Upper A"][0] == BENCH
    ready.post("/api/auth/logout")
    login(ready)
    assert remembered(ready) == {BENCH: DB_BENCH}


@pytest.mark.parametrize("path", ["swap", "patch_slot", "swap_slot"])
def test_swap_between_timed_and_counted_fixes_the_range(
    ready: TestClient, clock: Clock, path: str
) -> None:
    """Plank (30-60 s) → dead bug: 10 to 15 reps, not "30 to 60 reps" (and back again)."""
    plank = slot_of(program(ready), "plank")
    assert (plank["rep_lo"], plank["rep_hi"]) == (30, 60)

    def now() -> dict[str, Any]:
        return next(s for d in program(ready)["days"] for s in d["slots"] if s["id"] == plank["id"])

    if path == "patch_slot":
        edit(ready, plank["id"], exercise_id="dead-bug")
    elif path == "swap_slot":
        swap(ready, plank["id"], "dead-bug")
    else:
        clock.set(WED, 18)
        w = start(ready, WED, "w-wed")
        we = next(e for e in w["exercises"] if e["exercise_id"] == "plank")
        assert (we["rep_lo"], we["rep_hi"], we["sets"][0]["seconds"]) == (30, 60, 30)
        r = ready.post(
            f"{API}/workouts/{w['id']}/exercises/{we['id']}/swap",
            json={"exercise_id": "dead-bug", "scope": "program"},
        )
        got = next(e for e in r.json()["exercises"] if e["id"] == we["id"])
        assert (got["exercise_id"], got["swapped_from"]) == ("dead-bug", "plank")
        assert (got["rep_lo"], got["rep_hi"], got["measure"]) == (10, 15, "reps")
        assert [(s["reps"], s["seconds"]) for s in got["sets"]] == [(10, None)] * got[
            "sets_planned"
        ]
    s = now()
    assert (s["exercise_id"], s["rep_lo"], s["rep_hi"]) == ("dead-bug", 10, 15)
    assert (s["sets"], s["rest_s"], s["priority"]) == (
        plank["sets"],
        plank["rest_s"],
        plank["priority"],
    )
    assert remembered(ready) == {"plank": "dead-bug"}  # like for like on every path

    # And back: a counted exercise for a timed one takes the seconds range.
    if path == "patch_slot":
        edit(ready, plank["id"], exercise_id="plank")
    else:
        swap(ready, plank["id"], "plank")
    s = now()
    assert (s["exercise_id"], s["rep_lo"], s["rep_hi"]) == ("plank", 30, 60)
    assert remembered(ready) == {"dead-bug": "plank"}


def test_a_swap_within_one_measure_keeps_the_range_and_an_edit_may_set_its_own(
    ready: TestClient,
) -> None:
    p = program(ready)
    bench, plank = slot_of(p, BENCH), slot_of(p, "plank")
    edit(ready, bench["id"], rep_lo=4, rep_hi=6)
    out = swap(ready, bench["id"], DB_BENCH)
    s = slot_of(out["program"], DB_BENCH)
    assert (s["rep_lo"], s["rep_hi"]) == (4, 6)  # reps → reps: the member's own range stays
    s = slot_of(edit(ready, plank["id"], exercise_id="dead-bug", rep_lo=8, rep_hi=12), "dead-bug")
    assert (s["rep_lo"], s["rep_hi"]) == (8, 12)  # an explicit range wins over the default


def test_just_today_remembers_nothing(ready: TestClient, factory: sessionmaker[Session]) -> None:
    p = program(ready)
    w = start(ready, MON, "w1")
    we = w["exercises"][0]
    r = ready.post(
        f"{API}/workouts/{w['id']}/exercises/{we['id']}/swap",
        json={"exercise_id": DB_BENCH, "scope": "today"},
    )
    assert r.json()["exercises"][0]["exercise_id"] == DB_BENCH
    assert remembered(ready) == {}
    assert program(ready) == p
    with factory() as db:
        assert db.scalars(select(Audit).where(Audit.action == "swap")).all() == []
    new = ready.post(f"{API}/program/generate", json={}).json()
    assert slots(new) == slots(p)  # the bench press is back, as it should be


def test_from_now_on_in_the_logger_goes_through_the_same_swap(
    ready: TestClient, factory: sessionmaker[Session]
) -> None:
    p = program(ready)
    edit(ready, slot_of(p, "lateral-raise", "Upper B")["id"], exercise_id=BENCH)
    w = start(ready, MON, "w1")
    we = w["exercises"][0]
    url = f"{API}/workouts/{w['id']}/exercises/{we['id']}/swap"
    # Just today first: the session has the machine press, the program still the bench press.
    ready.post(url, json={"exercise_id": MACHINE, "scope": "today"})
    r = ready.post(url, json={"exercise_id": DB_BENCH, "scope": "program"})
    got = r.json()["exercises"][0]
    assert (got["exercise_id"], got["swapped_from"]) == (DB_BENCH, BENCH)
    after = slots(program(ready))
    # "From now on" is about what the program holds: every bench press slot changed.
    assert after["Upper A"][0] == DB_BENCH and DB_BENCH in after["Upper B"]
    assert all(BENCH not in day for day in after.values())
    assert remembered(ready) == {BENCH: DB_BENCH}
    with factory() as db:
        rows = db.scalars(select(Audit).where(Audit.action == "swap")).all()
        assert [(a.actor_id, a.subject_id, a.detail) for a in rows] == [(1, 1, None)]


def test_swap_never_touches_logged_sets_or_weights(
    ready: TestClient, clock: Clock, factory: sessionmaker[Session]
) -> None:
    done = full_session(ready, clock, MON, "w-mon", 60, 8)
    assert done["workout"]["status"] == "finished"
    ready.put(f"{API}/weights/{MON.isoformat()}", json={"kg": 85.4})
    engine = factory.kw["bind"]

    def logged() -> dict[str, Any]:
        rows = dump(engine)
        return {t: rows[t] for t in (*LOG_TABLES, "fitness_weights", "fitness_programs")}

    before = logged()
    history = ready.get(f"{API}/exercises/{BENCH}/history").json()
    clock.set(MON + timedelta(days=1))
    bench = slot_of(program(ready), BENCH)
    swap(ready, bench["id"], DB_BENCH)
    assert logged() == before
    assert ready.get(f"{API}/exercises/{BENCH}/history").json() == history
    assert ready.get(f"{API}/workouts/{done['workout']['id']}").json() == done["workout"]
    # The new exercise takes its targets from its own history: none yet.
    plan = ready.get(f"{API}/workouts/plan?date=2026-12-07").json()
    first = plan["day"]["exercises"][0]
    assert (first["exercise_id"], first["target_weight_kg"], first["last"]) == (
        DB_BENCH,
        None,
        None,
    )
    assert first["slot_id"] == bench["id"]

    # A new program and an undo do not touch them either.
    with factory() as db:
        ctx = ctx_of(db, factory)
        workouts.undo_swap(ctx, out_snapshot(db, factory, bench["id"], MACHINE))
    assert logged() == before
    before_new = {t: rows for t, rows in before.items() if t != "fitness_programs"}
    ready.post(f"{API}/program/generate", json={})
    assert {t: rows for t, rows in logged().items() if t != "fitness_programs"} == before_new


def out_snapshot(
    db: Session, factory: sessionmaker[Session], slot_id: int, to: str
) -> dict[str, Any]:
    """Swap through the service (as the bot does) and hand back the undo snapshot."""
    ctx = ctx_of(db, factory)
    out = workouts.swap_slot(ctx, require_profile(ctx), slot_id, to)
    snapshot: dict[str, Any] = out["snapshot"]
    return snapshot


# --- swapped away, chains, forgetting ----------------------------------------------------------


def test_swapped_away_is_not_offered_until_forgotten(ready: TestClient) -> None:
    p = program(ready)
    bench = slot_of(p, BENCH)
    swap(ready, bench["id"], DB_BENCH)
    out = options(ready, bench["id"])  # the slot holds the dumbbell press now
    ids = [i["exercise_id"] for i in out["items"]]
    assert BENCH not in ids
    assert out["swapped_away"] == [{"exercise_id": BENCH, "name_en": "Barbell bench press"}]
    # Not in another slot's options, and not in the logger's.
    incline = slot_of(p, INCLINE, "Upper B")
    assert BENCH not in [i["exercise_id"] for i in options(ready, incline["id"])["items"]]
    w = start(ready, MON, "w1")
    we = w["exercises"][0]
    assert we["exercise_id"] == DB_BENCH
    items = ready.get(f"{API}/workouts/{w['id']}/exercises/{we['id']}/alternatives").json()["items"]
    assert BENCH not in [i["exercise_id"] for i in items]

    assert ready.delete(f"{API}/exercise-swaps/{BENCH}").status_code == 204
    out = options(ready, bench["id"])
    assert BENCH in [i["exercise_id"] for i in out["items"]] and out["swapped_away"] == []
    assert slots(program(ready))["Upper A"][0] == DB_BENCH  # the program did not change by itself


def test_swap_chain_and_swap_back(ready: TestClient) -> None:
    bench = slot_of(program(ready), BENCH)
    swap(ready, bench["id"], DB_BENCH)  # A → B
    assert remembered(ready) == {BENCH: DB_BENCH}
    swap(ready, bench["id"], MACHINE)  # B → C: A leads to C too, one step
    assert remembered(ready) == {BENCH: MACHINE, DB_BENCH: MACHINE}
    new = ready.post(f"{API}/program/generate", json={}).json()
    names = [x for day in slots(new).values() for x in day]
    assert MACHINE in names and BENCH not in names and DB_BENCH not in names
    slot = slot_of(new, MACHINE, "Upper A")
    # C → A: asked for by name it is wanted again, so the row that swapped A away goes.
    out = swap(ready, slot["id"], BENCH)
    assert slots(out["program"])["Upper A"][0] == BENCH
    assert remembered(ready) == {MACHINE: BENCH, DB_BENCH: BENCH}


def test_program_editor_edit_changes_one_slot(ready: TestClient) -> None:
    """The editor keeps its own rule: that one slot, any exercise that fits the equipment. Only
    a like-for-like change is remembered as a swap."""
    p = program(ready)
    other = slot_of(p, "lateral-raise", "Upper B")
    edit(ready, other["id"], exercise_id=BENCH)  # a free edit: another movement
    assert remembered(ready) == {}
    first = slot_of(p, BENCH, "Upper A")
    after = slots(edit(ready, first["id"], exercise_id=DB_BENCH))
    assert after["Upper A"][0] == DB_BENCH
    assert BENCH in after["Upper B"]  # the other bench press slot did not change
    assert remembered(ready) == {BENCH: DB_BENCH}  # like for like: a preference
    # A free edit to an exercise that was swapped away means it is wanted again.
    back = slots(edit(ready, slot_of(p, "barbell-curl")["id"], exercise_id=BENCH))
    assert BENCH in back["Upper A"] and remembered(ready) == {}
    # Sets and rest alone change nothing about swaps; equipment is still checked.
    edit(ready, first["id"], sets=4)
    r = ready.put(f"{API}/profile", json=EXAMPLE | {"equipment": ["bodyweight"]})
    assert r.status_code == 200
    ready.post(f"{API}/program/generate", json={})
    slot = program(ready)["days"][0]["slots"][0]
    bad = ready.patch(f"{API}/program/slots/{slot['id']}", json={"exercise_id": BENCH})
    assert bad.status_code == 400 and bad.json()["detail"]["code"] == "not_allowed"


# --- undo (the bot's; the service is tested here) ----------------------------------------------


def swap_rows(db: Session, member_id: int = 1) -> list[tuple[str, str, datetime]]:
    rows = db.scalars(
        select(ExerciseSwap)
        .where(ExerciseSwap.user_id == member_id)
        .order_by(ExerciseSwap.exercise_id)
    ).all()
    return [(r.exercise_id, r.replacement_id, r.created_at) for r in rows]


def slot_rows(db: Session) -> list[tuple[int, str, int, int, int, int]]:
    rows = db.scalars(select(ProgramSlot).order_by(ProgramSlot.id)).all()
    return [(s.id, s.exercise_id, s.sets, s.rep_lo, s.rep_hi, s.rest_s) for s in rows]


def test_undo_swap_restores_slots_ranges_and_rows(
    ready: TestClient, factory: sessionmaker[Session]
) -> None:
    plank = slot_of(program(ready), "plank")
    old = datetime(2026, 11, 1, 12)
    with factory() as db:
        # Earlier choices: the dead bug was swapped away for the plank, and so was the side plank.
        db.add(
            ExerciseSwap(user_id=1, exercise_id="dead-bug", replacement_id="plank", created_at=old)
        )
        db.add(
            ExerciseSwap(
                user_id=1, exercise_id="side-plank", replacement_id="plank", created_at=old
            )
        )
        db.commit()
        rows_before, slots_before = swap_rows(db), slot_rows(db)
        ctx = ctx_of(db, factory)
        out = workouts.swap_slot(ctx, require_profile(ctx), plank["id"], "dead-bug")
        assert out["slots_changed"] == [plank["id"]] and out["slots_kept"] == []
        assert [(x, y) for x, y, _ in swap_rows(db)] == [
            ("plank", "dead-bug"),
            ("side-plank", "dead-bug"),
        ]
        changed = next(s for s in slot_rows(db) if s[0] == plank["id"])
        assert changed[1:] == ("dead-bug", plank["sets"], 10, 15, plank["rest_s"])

        back = workouts.undo_swap(ctx, out["snapshot"])
        assert slot_of(back, "plank")["id"] == plank["id"]
        assert slot_rows(db) == slots_before  # the exercise and its 30-60 s range
        assert swap_rows(db) == rows_before  # every row, with its own date
    assert remembered(ready) == {"dead-bug": "plank", "side-plank": "plank"}


def test_undo_restores_every_changed_slot_and_an_overwritten_row(
    ready: TestClient, factory: sessionmaker[Session]
) -> None:
    p = program(ready)
    edit(ready, slot_of(p, "lateral-raise", "Upper B")["id"], exercise_id=BENCH)
    with factory() as db:
        ctx = ctx_of(db, factory)
        profile = require_profile(ctx)
        # A row that the swap overwrites (left by an earlier program): bench press → machine.
        db.add(ExerciseSwap(user_id=1, exercise_id=BENCH, replacement_id=MACHINE,
                            created_at=datetime(2026, 11, 1, 12)))  # fmt: skip
        db.commit()
        rows_before, slots_before = swap_rows(db), slot_rows(db)
        out = workouts.swap_slot(ctx, profile, slot_of(p, BENCH, "Upper A")["id"], DB_BENCH)
        assert len(out["slots_changed"]) == 2
        assert [(x, y) for x, y, _ in swap_rows(db)] == [(BENCH, DB_BENCH)]
        workouts.undo_swap(ctx, out["snapshot"])
        assert slot_rows(db) == slots_before and swap_rows(db) == rows_before


def test_undo_works_when_the_swap_kept_a_slot(
    ready: TestClient, factory: sessionmaker[Session]
) -> None:
    """Upper B has the bench press and the incline press: a swap to the incline press keeps
    that bench press slot, and Undo is not confused by it."""
    p = program(ready)
    edit(ready, slot_of(p, "lateral-raise", "Upper B")["id"], exercise_id=BENCH)
    with factory() as db:
        ctx = ctx_of(db, factory)
        rows_before, slots_before = swap_rows(db), slot_rows(db)
        out = workouts.swap_slot(
            ctx, require_profile(ctx), slot_of(p, BENCH, "Upper A")["id"], INCLINE
        )
        assert len(out["slots_kept"]) == 1 and out["snapshot"]["kept"] == out["slots_kept"]
        workouts.undo_swap(ctx, out["snapshot"])
        assert slot_rows(db) == slots_before and swap_rows(db) == rows_before
    # The editor put the bench press twice into one day: the swap changes the first and keeps
    # the second (never the new exercise twice), and Undo puts the first back next to it.
    edit(ready, slot_of(p, "barbell-curl", "Upper A")["id"], exercise_id=BENCH)
    assert slots(program(ready))["Upper A"].count(BENCH) == 2
    with factory() as db:
        ctx = ctx_of(db, factory)
        rows_before, slots_before = swap_rows(db), slot_rows(db)
        out = workouts.swap_slot(
            ctx, require_profile(ctx), slot_of(p, BENCH, "Upper A")["id"], DB_BENCH
        )
        upper_a = slots(out["program"])["Upper A"]
        assert upper_a.count(DB_BENCH) == 1 and upper_a.count(BENCH) == 1
        workouts.undo_swap(ctx, out["snapshot"])
        assert slot_rows(db) == slots_before and swap_rows(db) == rows_before


def test_undo_after_a_new_program_is_refused(
    ready: TestClient, factory: sessionmaker[Session]
) -> None:
    bench = slot_of(program(ready), BENCH)
    with factory() as db:
        snapshot = out_snapshot(db, factory, bench["id"], DB_BENCH)
    ready.post(f"{API}/program/generate", json={})
    with factory() as db:
        ctx = ctx_of(db, factory)
        rows, held = swap_rows(db), slot_rows(db)
        with pytest.raises(FitnessError) as err:
            workouts.undo_swap(ctx, snapshot)
        assert (err.value.status, err.value.code) == (409, "program_changed")
        assert swap_rows(db) == rows and slot_rows(db) == held  # nothing happened
    assert remembered(ready) == {BENCH: DB_BENCH}


def test_undo_is_refused_when_the_slot_changed_since(
    ready: TestClient, factory: sessionmaker[Session]
) -> None:
    p = program(ready)
    bench = slot_of(p, BENCH)
    with factory() as db:
        snapshot = out_snapshot(db, factory, bench["id"], DB_BENCH)
    edit(ready, bench["id"], exercise_id=MACHINE)  # the slot holds something else now
    with factory() as db:
        ctx = ctx_of(db, factory)
        with pytest.raises(FitnessError) as err:
            workouts.undo_swap(ctx, snapshot)
        assert err.value.code == "program_changed"
    # The old exercise came back into the day another way: undoing would double it.
    ready.post(f"{API}/program/generate", json={})
    p = program(ready)
    first = slot_of(p, MACHINE, "Upper A")
    with factory() as db:
        snapshot = out_snapshot(db, factory, first["id"], INCLINE)
    edit(ready, slot_of(p, "barbell-curl")["id"], exercise_id=MACHINE)
    with factory() as db:
        ctx = ctx_of(db, factory)
        with pytest.raises(FitnessError):
            workouts.undo_swap(ctx, snapshot)
    names = slots(program(ready))["Upper A"]
    assert len(names) == len(set(names))


# --- back after a break ----------------------------------------------------------------


def test_back_after_three_weeks_the_plan_starts_lighter(ready: TestClient, clock: Clock) -> None:
    full_session(ready, clock, MON, "w-mon", 60, 8)
    week_later = ready.get(f"{API}/workouts/plan?date=2026-12-07").json()["day"]["exercises"][0]
    assert week_later["target_weight_kg"] == 62.5  # every set at the top: one step up
    assert week_later["suggestion"]["kind"] == "increase"
    clock.set(MON + timedelta(days=21))
    back = ready.get(f"{API}/workouts/plan?date=2026-12-21").json()["day"]["exercises"]
    bench = back[0]
    assert bench["exercise_id"] == BENCH and bench["target_weight_kg"] == 52.5
    assert bench["target_reps"] == [bench["rep_lo"]] * bench["sets"]
    assert bench["suggestion"] == {
        "kind": "break",
        "text": "Back after 3 weeks: 10% lighter today, then build back up.",  # design v2: no space
    }
    assert bench["last"] == {"date": "2026-11-30", "sets": "60 × 8, 8, 8"}
    # The session that starts that day gets the same targets.
    w = start(ready, MON + timedelta(days=21), "w-back")
    first = w["exercises"][0]
    assert first["suggestion"]["kind"] == "break"
    assert [s["weight_kg"] for s in first["sets"]] == [52.5] * first["sets_planned"]
