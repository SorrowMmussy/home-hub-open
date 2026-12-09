"""Insights in the Hub's API.

Synthetic people only. ``demo`` is the demo seed for the logged-in Hub user: the example
profile (Intermediate, Upper A on Monday, Lower A on Wednesday, then Friday and Saturday) and
four weeks of finished sessions before Monday 30 Nov 2026, in which back squat and bench press
stall. ``long_history`` writes 200 finished sessions straight into the tables.
"""

import os
import shutil
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from homehub.core.config import Settings
from homehub.core.db import make_engine, make_session_factory
from sqlalchemy import delete, event, select
from sqlalchemy.orm import Session, sessionmaker

from homehub_fitness.catalog.loader import default_catalog
from homehub_fitness.config import FitnessConfig
from homehub_fitness.demo import seed_demo
from homehub_fitness.engine import program as prog
from homehub_fitness.models import (
    DeviceActivity,
    Member,
    Program,
    Suggestion,
    Workout,
    WorkoutExercise,
    WorkoutSet,
)
from homehub_fitness.services import insights, members, workouts
from homehub_fitness.services.common import Ctx, require_profile
from tests.conftest import TODAY, Clock, make_settings

API = "/api/fitness"


def member_id(factory: sessionmaker[Session]) -> int:
    with factory() as db:
        found = db.scalar(select(Member.id).where(Member.core_user_id.is_not(None)))
        assert found is not None
        return found


@pytest.fixture(scope="module")
def demo_db(tmp_path_factory: pytest.TempPathFactory, template_db: Path) -> Path:
    """The template database with the demo seed for Hub user 1, made once for this module
    (the seed is deterministic; each test gets its own copy through ``settings``)."""
    folder = tmp_path_factory.mktemp("insights-demo")
    shutil.copyfile(template_db, folder / "test.db")
    engine = make_engine(make_settings(folder))
    before = os.environ.get("HUB_FITNESS_PLAN_ITERATIONS")
    os.environ["HUB_FITNESS_PLAN_ITERATIONS"] = "30"
    try:
        with make_session_factory(engine)() as db:
            who = members.for_core_user(db, 1, datetime(2026, 10, 1)).id
            db.commit()
            seed_demo(db, who, default_catalog(), TODAY, log=lambda _line: None)
    finally:
        if before is None:
            del os.environ["HUB_FITNESS_PLAN_ITERATIONS"]
        else:
            os.environ["HUB_FITNESS_PLAN_ITERATIONS"] = before
        engine.dispose()
    return folder / "test.db"


@pytest.fixture
def settings(tmp_path: Path, demo_db: Path) -> Settings:
    shutil.copyfile(demo_db, tmp_path / "test.db")
    return make_settings(tmp_path)


@pytest.fixture
def demo(client: TestClient, factory: sessionmaker[Session]) -> int:
    """The logged-in Hub user's member, with the demo seed (``demo_db``)."""
    who = member_id(factory)
    with factory() as db:
        assert db.scalar(select(Workout.id).where(Workout.user_id == who)) is not None
    return who


def ctx_of(db: Session, who: int, today: date = TODAY) -> Ctx:
    moment = datetime(today.year, today.month, today.day, 9)
    return Ctx(db, who, default_catalog(), today, FitnessConfig.from_env(), lambda: moment)


@contextmanager
def counted(factory: sessionmaker[Session]) -> Iterator[list[str]]:
    engine = factory.kw["bind"]
    seen: list[str] = []

    def record(conn: Any, cursor: Any, statement: str, *args: Any) -> None:
        seen.append(statement)

    event.listen(engine, "before_cursor_execute", record)
    try:
        yield seen
    finally:
        event.remove(engine, "before_cursor_execute", record)


def finished(client: TestClient, day: date, *, rpe: int | None = None) -> int:
    """Today's planned session started and finished in the Hub logger; its id."""
    w = client.post(f"{API}/workouts", json={"date": day.isoformat(), "client_id": f"w-{day}"})
    assert w.status_code in (200, 201), w.text
    body = {"rpe": rpe} if rpe is not None else {}
    done = client.post(f"{API}/workouts/{w.json()['id']}/finish", json=body)
    assert done.status_code == 200, done.text
    return int(w.json()["id"])


# --- strength ---------------------------------------------------------------------------


def test_strength_trend_matches_the_exercise_page(client: TestClient, demo: int) -> None:
    out = client.get(f"{API}/progress/insights").json()
    program = client.get(f"{API}/program").json()["program"]
    mains = []
    for day in program["days"]:
        for slot in day["slots"]:
            if slot["priority"] == 1 and slot["exercise_id"] not in mains:
                mains.append(slot["exercise_id"])
    assert [r["exercise_id"] for r in out["strength"]] == mains[:6]
    assert out["strength"], "the demo has main lifts"
    for row in out["strength"]:
        page = client.get(f"{API}/exercises/{row['exercise_id']}/history", params={"range": "all"})
        page = page.json()
        assert row["trend"] == page["trend"]  # progression.trend_word, the same history
        if row["unit"] == "kg":  # the same e1RM: Epley with the 12-rep cap, as the page shows
            assert row["now"] == max(p["kg"] for p in page["e1rm"][-3:])
    squat = next(r for r in out["strength"] if r["exercise_id"] == "back-squat")
    assert squat["trend"] == "stalled" and squat["change_4w"] is None  # 4 weeks of history
    assert squat["now"] == pytest.approx(80 * (1 + 6 / 30), abs=0.01)


def test_strength_change_over_4_and_12_weeks(
    client: TestClient, factory: sessionmaker[Session], demo: int, clock: Clock
) -> None:
    """Eight weeks later, with the same stalled squat: 4 weeks ago it was the same, so the
    change is 0; 12 weeks ago there was no session yet."""
    later = TODAY + timedelta(weeks=8)
    clock.set(later)
    row = next(
        r
        for r in client.get(f"{API}/progress/insights").json()["strength"]
        if r["exercise_id"] == "back-squat"
    )
    assert row["now"] == row["then_4w"] and row["change_4w"] == 0 and row["change_4w_pct"] == 0
    assert row["then_12w"] is None and row["change_12w"] is None


# --- sets per muscle --------------------------------------------------------------------


def test_volume_weeks_match_the_weekly_volume(client: TestClient, demo: int, clock: Clock) -> None:
    for day, hour in ((TODAY, 7), (TODAY + timedelta(days=2), 20)):  # Monday, Wednesday evening
        clock.set(day, hour)
        if day != TODAY:
            finished(client, day)  # a Hub session with no set done: counts nothing
        out = client.get(f"{API}/progress/insights").json()
        weekly = client.get(f"{API}/progress").json()["volume"]
        assert out["volume"]["weeks"][-1] == weekly["week"]
        now = {g["id"]: g["sets"][-1] for g in out["volume"]["groups"]}
        assert now == {g["id"]: g["done"] for g in weekly["groups"]}
        assert out["volume"]["band"] == weekly["groups"][0]["band"] == [10, 20]
    out = client.get(f"{API}/progress/insights").json()
    assert len(out["volume"]["weeks"]) == 8
    chest = next(g for g in out["volume"]["groups"] if g["id"] == "chest")
    # four full weeks of the same program: the average is each of those weeks
    assert chest["sets"][-5:-1] == [chest["avg_4w"]] * 4
    assert chest["sets"][:3] == [0.0, 0.0, 0.0]  # before the first program
    assert chest["word"] in ("below", "in_range", "above")
    twelve = client.get(f"{API}/progress/insights", params={"weeks": 12}).json()
    assert len(twelve["volume"]["weeks"]) == 12
    assert client.get(f"{API}/progress/insights", params={"weeks": 9}).status_code == 422


# --- weeks as planned -------------------------------------------------------------------


def test_weeks_as_planned_in_the_api(client: TestClient, demo: int, clock: Clock) -> None:
    out = client.get(f"{API}/progress/insights").json()["as_planned"]
    # four full weeks before Monday 30 Nov, every planned session done; this week not counted
    assert (out["weeks"], out["as_planned"]) == (4, 4)
    assert [i["week"] for i in out["items"]] == ["2026-W45", "2026-W46", "2026-W47", "2026-W48"]
    assert all(i["planned"] == i["done"] == 4 for i in out["items"])
    clock.set(TODAY + timedelta(days=7))  # a week with no session at all
    out = client.get(f"{API}/progress/insights").json()["as_planned"]
    assert (out["weeks"], out["as_planned"]) == (5, 4)
    assert out["items"][-1] == {"week": "2026-W49", "planned": 4, "done": 0}
    assert "missed" not in str(out)


# --- effort -----------------------------------------------------------------------------


def test_effort_is_rpe_times_minutes(client: TestClient, demo: int, clock: Clock) -> None:
    clock.set(TODAY, 17, 0)
    w = client.post(f"{API}/workouts", json={"date": TODAY.isoformat(), "client_id": "w-mon"})
    clock.set(TODAY, 18, 10)  # 70 minutes in the Hub logger
    done = client.post(f"{API}/workouts/{w.json()['id']}/finish", json={"rpe": 7}).json()
    assert done["workout"]["rpe"] == 7
    out = client.get(f"{API}/progress/insights").json()["effort"]
    assert out["weeks"][-1] == {"week": "2026-W49", "sessions": 1, "rated": 1, "load": 7 * 70}
    assert all(e["load"] is None for e in out["weeks"][:-1])  # nothing was rated before
    assert out["last_week"] is None  # last week had no answer
    # a second session that week without an answer counts as the week's rated average
    clock.set(TODAY + timedelta(days=2), 17, 0)
    w2 = client.post(f"{API}/workouts", json={"date": "2026-12-02", "client_id": "w-wed"})
    clock.set(TODAY + timedelta(days=2), 18, 0)  # 60 minutes
    client.post(f"{API}/workouts/{w2.json()['id']}/finish", json={})
    out = client.get(f"{API}/progress/insights").json()["effort"]
    assert out["weeks"][-1] == {"week": "2026-W49", "sessions": 2, "rated": 1, "load": 2 * 7 * 70}
    # the answer can be changed and taken back
    patched = client.patch(f"{API}/workouts/{w2.json()['id']}", json={"rpe": 5})
    assert patched.status_code == 200 and patched.json()["rpe"] == 5
    out = client.get(f"{API}/progress/insights").json()["effort"]
    assert out["weeks"][-1]["load"] == 7 * 70 + 5 * 60
    assert (
        client.patch(f"{API}/workouts/{w2.json()['id']}", json={"rpe": None}).json()["rpe"] is None
    )


def test_effort_words_compare_with_the_members_own_weeks(
    client: TestClient, factory: sessionmaker[Session], demo: int, clock: Clock
) -> None:
    """Four rated weeks at RPE 6, then one at RPE 8: about a quarter harder than usual."""
    with factory() as db:
        rows = db.scalars(select(Workout).where(Workout.user_id == demo)).all()
        for w in rows:
            w.rpe = 6
        db.commit()
    out = client.get(f"{API}/progress/insights").json()["effort"]
    assert out["last_week"] == {
        "week": "2026-W48",
        "word": "normal",
        "text": "a normal week",
        "ratio": 1.0,
    }
    with factory() as db:
        for w in db.scalars(select(Workout).where(Workout.user_id == demo)).all():
            if w.date >= date(2026, 11, 23):
                w.rpe = 8
        db.commit()
    last = client.get(f"{API}/progress/insights").json()["effort"]["last_week"]
    assert (last["word"], last["text"], last["ratio"]) == (
        "harder",
        "about a quarter harder than usual",
        1.33,
    )


def test_rpe_rules(client: TestClient, demo: int, clock: Clock) -> None:
    clock.set(TODAY, 18)
    wid = finished(client, TODAY)
    assert client.patch(f"{API}/workouts/{wid}", json={"rpe": 11}).status_code == 422
    assert client.patch(f"{API}/workouts/{wid}", json={"rpe": 0}).status_code == 422
    assert client.patch(f"{API}/workouts/{wid}", json={}).status_code == 422  # rpe is required
    assert client.post(f"{API}/workouts/{wid}/finish", json={"rpe": 12}).status_code == 422
    assert client.patch(f"{API}/workouts/999999", json={"rpe": 5}).status_code == 404
    cardio = client.post(
        f"{API}/workouts",
        json={"date": "2026-12-01", "kind": "cardio", "client_id": "c-tue"},
    ).json()
    refused = client.patch(f"{API}/workouts/{cardio['id']}", json={"rpe": 5})
    assert refused.status_code == 409 and refused.json()["detail"]["code"] == "not_strength"
    # a second finish only adds the answer: the session's times stay
    first = client.get(f"{API}/workouts/{wid}").json()
    again = client.post(f"{API}/workouts/{wid}/finish", json={"rpe": 4}).json()["workout"]
    assert again["rpe"] == 4 and again["finished_at"] == first["finished_at"]


def test_minutes_come_from_the_watch_then_the_logger_then_the_estimate(
    client: TestClient, factory: sessionmaker[Session], demo: int, clock: Clock
) -> None:
    clock.set(TODAY, 17, 0)
    w = client.post(f"{API}/workouts", json={"date": TODAY.isoformat(), "client_id": "w-m"})
    wid = int(w.json()["id"])
    clock.set(TODAY, 17, 5)  # 5 minutes: too short to be the logger's real time
    assert client.post(f"{API}/workouts/{wid}/finish", json={}).status_code == 200
    with factory() as db:
        ctx = ctx_of(db, demo)
        row = db.get(Workout, wid)
        assert row is not None
        planned = [(we.sets_planned, we.rest_s) for we in workouts.workout_exercises(ctx, row)]
        estimate = prog.round_minutes(prog.est_minutes(planned))
        assert insights.session_minutes(ctx, row) == (estimate, "estimate")
        row.finished_at = row.started_at + timedelta(minutes=64)
        db.commit()
        assert insights.session_minutes(ctx, row) == (64, "logger")
        row.finished_at = row.started_at + timedelta(minutes=200)  # left open: not real
        db.commit()
        assert insights.session_minutes(ctx, row) == (estimate, "estimate")
        db.add(
            DeviceActivity(
                user_id=demo, source="fit_upload", external_id="x" * 64, sport="strength",
                started_at=row.started_at, duration_s=58 * 60 + 20, workout_id=wid,
                match="auto", sets_n=0,
            )
        )  # fmt: skip
        db.commit()
        assert insights.session_minutes(ctx, row) == (58, "watch")
        # a session the bot opened has no real start: the logger rule is skipped for it
        db.query(DeviceActivity).delete()
        row.client_id = workouts.bot_session_id(demo, row.date)
        row.finished_at = row.started_at + timedelta(minutes=64)
        db.commit()
        assert insights.session_minutes(ctx, row) == (estimate, "estimate")


# --- the level --------------------------------------------------------------------------


def beginner_with_history(
    client: TestClient, factory: sessionmaker[Session], demo: int, weeks: int
) -> None:
    """The demo member as a Beginner, with ``weeks`` training weeks of 2 finished sessions."""
    with factory() as db:
        profile = require_profile(ctx_of(db, demo))
        profile.experience = "new"
        ids = db.scalars(select(Workout.id).where(Workout.user_id == demo)).all()
        we_ids = db.scalars(
            select(WorkoutExercise.id).where(WorkoutExercise.workout_id.in_(ids))
        ).all()
        db.execute(delete(WorkoutSet).where(WorkoutSet.workout_exercise_id.in_(we_ids)))
        db.execute(delete(WorkoutExercise).where(WorkoutExercise.id.in_(we_ids)))
        db.execute(delete(Workout).where(Workout.id.in_(ids)))
        for k in range(weeks):
            monday = TODAY - timedelta(weeks=k + 1)
            for day in (monday, monday + timedelta(days=2)):
                at = datetime(day.year, day.month, day.day, 17)
                db.add(
                    Workout(
                        user_id=demo, date=day, kind="strength", name="Full body",
                        status="finished", is_deload=False, started_at=at,
                        finished_at=at + timedelta(hours=1), notes="", client_id=f"b-{day}",
                    )
                )  # fmt: skip
        db.commit()


def level_items(client: TestClient) -> list[dict[str, Any]]:
    items = client.get(f"{API}/suggestions").json()["items"]
    return [s for s in items if s["kind"] == "level"]


def test_level_up_is_asked_once(
    client: TestClient, factory: sessionmaker[Session], demo: int, clock: Clock
) -> None:
    beginner_with_history(client, factory, demo, 11)  # 22 sessions in 11 weeks: not yet
    assert level_items(client) == []
    badges = client.get(f"{API}/today").json()["badges"]
    beginner_with_history(client, factory, demo, 12)
    (item,) = level_items(client)
    assert item["key"] == "level:new"
    assert (item["payload"]["to"], item["payload"]["label"]) == ("some", "Intermediate")
    assert (item["payload"]["training_weeks"], item["payload"]["sessions"]) == (12, 24)
    assert len(level_items(client)) == 1  # idempotent
    # The Workouts tab counts it: its attention row shows it.
    counted = badges | {"workouts": badges["workouts"] + 1}
    assert client.get(f"{API}/today").json()["badges"] == counted
    assert client.post(f"{API}/suggestions/{item['id']}/dismiss").status_code == 204
    with factory() as db:
        row = db.get(Suggestion, item["id"])
        assert row is not None and row.snooze_until == TODAY + timedelta(days=28)
    for later in (TODAY + timedelta(days=1), TODAY + timedelta(days=40)):
        clock.set(later)
        assert level_items(client) == []  # made once: never asked again
    # an Intermediate is never asked (nothing after Beginner is suggested)
    with factory() as db:
        db.query(Suggestion).delete()
        require_profile(ctx_of(db, demo)).experience = "some"
        db.commit()
    assert level_items(client) == []


def test_level_up_apply_changes_only_the_level(
    client: TestClient, factory: sessionmaker[Session], demo: int
) -> None:
    beginner_with_history(client, factory, demo, 12)
    before = client.get(f"{API}/profile").json()
    program = client.get(f"{API}/program").json()
    targets = client.get(f"{API}/targets").json()
    (item,) = level_items(client)
    applied = client.post(f"{API}/suggestions/{item['id']}/apply", json={})
    assert applied.status_code == 200, applied.text
    assert applied.json()["program_outdated"] is True
    after = client.get(f"{API}/profile").json()
    assert after["profile"]["experience"] == "some"
    changed = {k for k in before["profile"] if before["profile"][k] != after["profile"].get(k)}
    assert changed <= {"experience", "experience_label", "version", "updated_at"}
    assert client.get(f"{API}/program").json() == program  # a new program only when asked
    assert client.get(f"{API}/targets").json() == targets
    again = client.post(f"{API}/suggestions/{item['id']}/apply", json={})
    assert again.status_code == 409
    with factory() as db:
        assert db.scalar(select(Program).where(Program.user_id == demo, Program.is_active))


def test_level_apply_refuses_a_level_changed_since(
    client: TestClient, factory: sessionmaker[Session], demo: int
) -> None:
    beginner_with_history(client, factory, demo, 12)
    (item,) = level_items(client)
    with factory() as db:
        require_profile(ctx_of(db, demo)).experience = "experienced"
        db.commit()
    refused = client.post(f"{API}/suggestions/{item['id']}/apply", json={})
    assert refused.status_code == 409
    assert client.get(f"{API}/profile").json()["profile"]["experience"] == "experienced"


# --- a fixed number of statements -------------------------------------------------------


def long_history(factory: sessionmaker[Session], who: int, n: int) -> None:
    """``n`` finished sessions of the active program's days, on its training days going back
    from the demo's first week, each with every slot's sets done (straight into the tables)."""
    with factory() as db:
        ctx = ctx_of(db, who)
        program = workouts.active_program(ctx)
        assert program is not None
        days = workouts.program_days(ctx, program)
        slots = {d.id: workouts.day_slots(ctx, d) for d in days}
        day = date(2026, 11, 1)
        made = 0
        while made < n:
            if day.isoweekday() in program.weekdays:
                pd = days[made % len(days)]
                at = datetime(day.year, day.month, day.day, 17)
                w = Workout(
                    user_id=who, date=day, kind="strength", program_id=program.id,
                    program_day_id=pd.id, name=pd.name, status="finished", is_deload=False,
                    started_at=at, finished_at=at + timedelta(minutes=55), notes="",
                    client_id=f"old-{made}", rpe=6,
                )  # fmt: skip
                db.add(w)
                db.flush()
                for s in slots[pd.id]:
                    we = WorkoutExercise(
                        workout_id=w.id, order=s.order, exercise_id=s.exercise_id,
                        slot_id=s.id, sets_planned=s.sets, rep_lo=s.rep_lo, rep_hi=s.rep_hi,
                        rest_s=s.rest_s, target_reps=[],
                    )  # fmt: skip
                    db.add(we)
                    db.flush()
                    for i in range(s.sets):
                        db.add(
                            WorkoutSet(
                                workout_exercise_id=we.id, set_index=i, client_id=f"{we.id}-{i}",
                                weight_kg=40, reps=8, done=True, is_warmup=False, client_ts=1,
                            )
                        )  # fmt: skip
                made += 1
            day -= timedelta(days=1)
        db.commit()


def test_insights_take_a_fixed_number_of_statements(
    client: TestClient, factory: sessionmaker[Session], demo: int
) -> None:
    counts = []
    for extra in (0, 184):  # the demo's 16 sessions, then 200
        if extra:
            long_history(factory, demo, extra)
        with factory() as db:
            ctx = ctx_of(db, demo)
            profile = require_profile(ctx)
            db.expire_all()
            with counted(factory) as seen:
                out = insights.insights(ctx, profile, 12)
            counts.append(len(seen))
            sessions = db.scalar(
                select(Workout.id).where(Workout.user_id == demo).order_by(Workout.id.desc())
            )
            assert sessions is not None
        assert out["strength"]
    with factory() as db:
        total = len(db.scalars(select(Workout.id).where(Workout.user_id == demo)).all())
    assert total == 200
    assert counts[0] == counts[1] <= 12, counts


def test_insights_need_a_profile_and_stay_with_the_member(
    client: TestClient, factory: sessionmaker[Session], demo: int
) -> None:
    from tests.conftest import OTHER, login

    with factory() as db:
        assert db.scalar(select(Workout.id).where(Workout.user_id == demo)) is not None
    other = login(client, OTHER)
    refused = other.get(f"{API}/progress/insights")
    assert refused.status_code == 409  # no profile of their own; never the demo's numbers
