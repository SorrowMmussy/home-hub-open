"""Two people use Morning on one Hub, on the same dates, and never see or change each other's day.

The core's kit (``homehub.testing.isolation``) walks every route of the module with this case.
"""

from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient
from homehub import migrate
from homehub.app import create_app
from homehub.core.db import make_engine
from homehub.core.purge import purge_space
from homehub.testing import add_user, assert_no_raw_sql, client_for, personal_space, snapshot
from homehub.testing.isolation import IsolationCase, run_isolation
from httpx import Response

import homehub_morning
from homehub_morning import MIGRATIONS
from tests.conftest import API, EP, Clock, make_settings

DAY = "2026-11-25"  # the same date for both people, on purpose
OLD = "2026-11-24"
NEXT = "2026-11-26"
AGENT = ("GET", f"{API}/agent/status")
STAMPS = {"created_at", "updated_at", "committed_at", "evening_done_at", "done_at"}


def make_app(folder: Path) -> FastAPI:
    folder.mkdir(parents=True, exist_ok=True)
    settings = make_settings(folder)
    engine = make_engine(settings)
    migrate.upgrade(engine, {"morning": MIGRATIONS})
    engine.dispose()
    return create_app(settings, eps=[EP])


def ok(response: Response, status: int = 200) -> Any:
    assert response.status_code == status, (response.request.url.path, response.status_code)
    return response.json() if response.content else None


def seed(client: TestClient, tag: str) -> dict[str, Any]:
    ok(client.patch(f"{API}/settings", json={"nudge_morning": "08:00"}))
    # An older day whose evening was skipped: planning the next day puts it back in the inbox.
    ok(client.put(f"{API}/days/{OLD}/plan", json={"highlight": {"title": f"old {tag}"}}))
    quick = ok(client.post(f"{API}/items", json={"title": f"quick {tag}"}), 201)
    parked = ok(client.post(f"{API}/items", json={"title": f"parked {tag}", "state": "later"}), 201)
    plan = {
        "highlight": {"title": f"report {tag}"},
        "extras": [{"title": f"email {tag}"}, {"item_id": quick["id"]}],
        "when": f"when {tag}",
    }
    mits = [m["id"] for m in ok(client.put(f"{API}/days/{DAY}/plan", json=plan))["mits"]]
    ok(client.patch(f"{API}/mits/{mits[0]}", json={"done": True}))
    ok(client.post(f"{API}/days/{DAY}/evening", json={"did_it": "yes", "win": f"good {tag}"}))
    return {"day": DAY, "mit_id": mits[0], "item_id": parked["id"]}


def mutate(client: TestClient, ids: dict[str, Any]) -> None:
    """Every unsafe route on the caller's own rows; the day-wide ones close older open days."""
    item = ids["item_id"]
    ok(client.patch(f"{API}/settings", json={"nudge_evening": "21:30"}))
    ok(client.patch(f"{API}/items/{item}", json={"title": "renamed", "state": "inbox"}))
    fresh = ok(client.post(f"{API}/items", json={"title": "fresh"}), 201)["id"]
    ok(client.patch(f"{API}/mits/{ids['mit_id']}", json={"done": False}))
    ok(client.post(f"{API}/days/{ids['day']}/evening", json={"did_it": "partly"}))
    plan = {"highlight": {"item_id": fresh}, "extras": [{"title": "b"}], "when": "later on"}
    b = ok(client.put(f"{API}/days/{NEXT}/plan", json=plan))["mits"][1]["id"]
    ok(client.put(f"{API}/days/{NEXT}/plan", json={"highlight": {"item_id": fresh}}))
    c = ok(client.post(f"{API}/days/{NEXT}/mits", json={"title": "c"}), 201)["id"]
    ok(client.post(f"{API}/days/{NEXT}/mits", json={"item_id": item}), 201)
    ok(client.patch(f"{API}/mits/{c}", json={"done": True}))
    ok(client.post(f"{API}/days/{NEXT}/evening", json={"win": "a calm day"}))
    # Changing a closed day's plan is refused, and nothing changes (b went back to the inbox).
    ok(client.put(f"{API}/days/{NEXT}/plan", json={"highlight": {"title": "late"}}), 409)
    ok(client.post(f"{API}/days/{NEXT}/mits", json={"title": "late"}), 409)
    assert b


def scrub(value: Any) -> Any:
    """Timestamps come from the clock; drop them before comparing answers."""
    if isinstance(value, dict):
        return {k: scrub(v) for k, v in value.items() if k not in STAMPS}
    if isinstance(value, list):
        return [scrub(v) for v in value]
    return value


def case() -> IsolationCase:
    day, mit, item = f"{API}/days/{{day}}", f"{API}/mits/{{mit_id}}", f"{API}/items/{{item_id}}"
    return IsolationCase(
        module="morning",
        make_app=make_app,
        seed=seed,
        mutate=mutate,
        bodies={
            ("PATCH", f"{API}/settings"): {"nudge_morning": "06:00"},
            ("PUT", f"{day}/plan"): {"highlight": {"title": "x"}},
            ("POST", f"{day}/evening"): {"did_it": "no"},
            ("POST", f"{day}/mits"): {"title": "x"},
            ("PATCH", mit): {"done": True},
            ("POST", f"{API}/items"): {"title": "x"},
            ("PATCH", item): {"title": "x"},
        },
        foreign_bodies=[
            ("POST", f"{day}/mits", lambda own, foreign: {"item_id": foreign["item_id"]}),
            (
                "PUT",
                f"{day}/plan",
                lambda own, foreign: {"highlight": {"item_id": foreign["item_id"]}},
            ),
            (
                "PUT",
                f"{day}/plan",
                lambda own, foreign: {
                    "highlight": {"title": "mine"},
                    "extras": [{"item_id": foreign["item_id"], "title": "taken over"}],
                },
            ),
        ],
        exempt={AGENT: "agent token, no login (tests/test_agent.py)"},
        query={
            ("GET", f"{API}/today"): {"date": DAY},
            ("GET", f"{API}/history"): {"date": DAY},
        },
        scrub=scrub,
    )


def test_two_people_on_the_same_dates_stay_apart(tmp_path: Path, clock: Clock) -> None:
    run_isolation(case(), tmp_path)


def test_no_raw_sql_outside_migrations() -> None:
    assert_no_raw_sql(Path(homehub_morning.__file__).parent)


def test_same_day_committed_by_two_people(tmp_path: Path, clock: Clock) -> None:
    app = make_app(tmp_path)
    add_user(app, "zoe", role="owner")
    add_user(app, "ann")
    with client_for(app, "zoe") as zoe, client_for(app, "ann") as ann:
        seed(zoe, "ZOE-1")
        seed(ann, "ANN-2")
        for client, mine, theirs in ((zoe, "ZOE-1", "ANN-2"), (ann, "ANN-2", "ZOE-1")):
            r = client.get(f"{API}/today", params={"date": DAY})
            titles = sorted(m["title"] for m in r.json()["mits"])
            assert titles == sorted(f"{w} {mine}" for w in ("report", "email", "quick")), titles
            assert r.json()["day"]["win"] == f"good {mine}"
            inbox = [i["title"] for i in r.json()["inbox"]]
            # Unfinished things went back to the inbox, oldest first.
            assert inbox == [f"old {mine}", f"quick {mine}", f"email {mine}"]
            for path in ("/today", "/history", "/settings"):
                answer = client.get(API + path, params={"date": DAY} if path != "/settings" else {})
                assert answer.status_code == 200, path
                assert theirs not in answer.text and theirs.lower() not in answer.text, path


def test_purge_space_deletes_one_persons_rows(tmp_path: Path, clock: Clock) -> None:
    app = make_app(tmp_path)
    add_user(app, "zoe", role="owner")
    add_user(app, "ann")
    with client_for(app, "zoe") as zoe, client_for(app, "ann") as ann:
        seed(zoe, "ZOE-1")
        seed(ann, "ANN-2")
    zoe_space, ann_space = personal_space(app, "zoe"), personal_space(app, "ann")
    kept = snapshot(app, zoe_space)
    assert all(snapshot(app, ann_space).values())  # ann has rows in every table
    module = next(m for m in app.state.modules if m.name == "morning")
    assert module.spec.purge_space is homehub_morning.purge_space
    purge_space(app.state.session_factory, app.state.modules, ann_space)
    assert snapshot(app, ann_space) == {t: [] for t in kept}
    assert snapshot(app, zoe_space) == kept
