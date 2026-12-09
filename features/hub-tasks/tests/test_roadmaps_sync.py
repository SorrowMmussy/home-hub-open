"""Roadmap sync, auth and progress."""

import pytest
import sqlalchemy as sa
from alembic import command
from fastapi.testclient import TestClient
from homehub import migrate
from homehub.core.config import Settings
from homehub.core.db import make_engine
from sqlalchemy.orm import Session

from homehub_tasks import MIGRATIONS
from homehub_tasks.roadmaps.models import Event, Item, Milestone, Part
from homehub_tasks.roadmaps.service import percent
from tests.conftest import TOKEN, bearer
from tests.roadmap_samples import BASE, detail, item, kinds, milestone, part, put, sample

TABLES = {
    "tasks_rm_project",
    "tasks_rm_milestone",
    "tasks_rm_part",
    "tasks_rm_item",
    "tasks_rm_decision",
    "tasks_rm_proof_image",
    "tasks_rm_event",
}


def test_ac01_migration_creates_and_drops_the_tables(
    settings: Settings, client: TestClient
) -> None:
    engine = make_engine(settings)
    assert set(sa.inspect(engine).get_table_names()) >= TABLES
    command.downgrade(migrate.make_config(engine, {"tasks": MIGRATIONS}), "tasks0001")
    names = set(sa.inspect(engine).get_table_names())
    assert not names & TABLES
    assert "tasks_task" in names
    engine.dispose()


def test_ac02_reads_need_the_hub_login(client: TestClient) -> None:
    put(client, sample())
    for path in ("", "/demo", "/demo/events", "/proof-images/1"):
        assert client.get(f"{BASE}{path}").status_code == 401, path
        # The agent token is not a login.
        assert client.get(f"{BASE}{path}", headers=bearer()).status_code == 401, path


def test_ac03_writes_take_the_token_or_the_login(client: TestClient) -> None:
    assert client.put(f"{BASE}/demo", json=sample()).status_code == 401
    assert client.put(f"{BASE}/demo", json=sample(), headers=bearer("wrong")).status_code == 403
    assert client.put(f"{BASE}/demo", json=sample(), headers=bearer()).status_code == 200


def test_ac03_login_writes_are_recorded_under_the_username(logged_in: TestClient) -> None:
    assert logged_in.put(f"{BASE}/demo", json=sample() | {"by": "someone else"}).status_code == 200
    assert detail(logged_in)["events"][0]["by"] == "alice"


def test_ac03_no_token_configured_means_no_agent_writes(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HUB_AGENT_TOKEN", "")
    assert client.put(f"{BASE}/demo", json=sample(), headers=bearer("")).status_code == 403


def test_ac04_sync_creates_the_roadmap_in_file_order(logged_in: TestClient) -> None:
    result = put(logged_in, sample())
    assert result["created"] is True and result["changed"] is True
    assert (result["milestones"]["added"], result["parts"]["added"], result["items"]["added"]) == (
        2,
        3,
        5,
    )
    roadmap = detail(logged_in)
    assert roadmap["name"] == "Demo project"
    assert roadmap["repo"] == "https://example.com/demo"
    assert [m["code"] for m in roadmap["milestones"]] == ["M0", "M1"]
    assert [p["key"] for p in milestone(roadmap, "M0")["parts"]] == ["api", "web"]
    assert [i["key"] for i in part(roadmap, "api")["items"]] == ["AC-01", "AC-02", "AC-03"]
    assert part(roadmap, "api")["milestone"] == "M0"
    assert roadmap["progress"] == {"done": 0, "total": 6, "unit": "items", "percent": 0}
    # One history row for a new roadmap, not one per item.
    assert kinds(roadmap) == ["project_created"]
    assert roadmap["events"][0]["detail"] == "2 milestones, 3 parts, 5 items"


def test_ac05_sync_is_idempotent(logged_in: TestClient, db: Session) -> None:
    put(logged_in, sample())
    before = detail(logged_in)
    result = put(logged_in, sample())
    assert result["created"] is False and result["changed"] is False
    after = detail(logged_in)
    assert after == before
    assert db.scalar(sa.select(sa.func.count()).select_from(Item)) == 5
    assert db.scalar(sa.select(sa.func.count()).select_from(Part)) == 3
    assert db.scalar(sa.select(sa.func.count()).select_from(Milestone)) == 2
    assert db.scalar(sa.select(sa.func.count()).select_from(Event)) == 1


def test_ac05_sync_updates_names_order_and_moves_items(logged_in: TestClient) -> None:
    put(logged_in, sample())
    body = sample()
    api, web = body["milestones"][0]["parts"]
    web["items"].append(api["items"].pop(0))  # AC-01 moves to "web"
    api["name"] = "Backend API"
    body["milestones"].reverse()
    result = put(logged_in, body)
    assert result["changed"] is True and result["items"]["added"] == 0
    roadmap = detail(logged_in)
    assert [m["code"] for m in roadmap["milestones"]] == ["M1", "M0"]
    assert part(roadmap, "api")["name"] == "Backend API"
    assert [i["key"] for i in part(roadmap, "web")["items"]] == ["AC-04", "AC-05", "AC-01"]


def test_ac06_sync_keeps_live_state_it_does_not_mention(logged_in: TestClient) -> None:
    put(logged_in, sample())
    headers = bearer()
    tick = {"keys": ["AC-01"], "by": "lane t1", "link": "https://example.com/c/1"}
    assert logged_in.post(f"{BASE}/demo/items:done", json=tick, headers=headers).status_code == 200
    state = {"status": "stuck", "waiting_on": "the owner", "lane": "t2", "lane_state": "running"}
    assert logged_in.patch(f"{BASE}/demo/parts/web", json=state).status_code == 200
    proof = {"proof": "12 tests pass", "exit_met": "2026-11-16"}
    assert logged_in.patch(f"{BASE}/demo/milestones/M0", json=proof).status_code == 200
    assert logged_in.patch(f"{BASE}/demo", json={"next": "Ship it"}).status_code == 200

    assert put(logged_in, sample())["changed"] is False
    roadmap = detail(logged_in)
    done = item(roadmap, "AC-01")
    assert (done["status"], done["done_by"], done["link"]) == (
        "done",
        "alice",
        "https://example.com/c/1",
    )
    web = part(roadmap, "web")
    assert (web["status"], web["waiting_on"], web["lane"], web["lane_state"]) == (
        "stuck",
        "the owner",
        "t2",
        "running",
    )
    m0 = milestone(roadmap, "M0")
    assert m0["status"] == "exit_met" and m0["exit_met_at"].startswith("2026-11-16")
    assert m0["proof"]["text"] == "12 tests pass"
    assert roadmap["next"] == "Ship it"


def test_ac06_sync_applies_live_state_the_file_states(logged_in: TestClient) -> None:
    body = sample()
    body["next"] = "Start M1"
    api = body["milestones"][0]["parts"][0]
    api["proof"] = "3 tests pass"
    for entry in api["items"]:
        entry |= {"done": "2026-11-20", "by": "lane t1"}
    body["milestones"][1]["parts"][0] |= {"status": "done", "proof": "Docs published"}
    put(logged_in, body)
    roadmap = detail(logged_in)
    assert part(roadmap, "api")["status"] == "done"
    assert item(roadmap, "AC-02")["done_at"].startswith("2026-11-20")
    assert item(roadmap, "AC-02")["done_by"] == "lane t1"
    assert part(roadmap, "docs")["status"] == "done"
    assert roadmap["next"] == "Start M1"
    assert put(logged_in, body)["changed"] is False


def test_ac07_removed_items_are_dropped_and_come_back(logged_in: TestClient, db: Session) -> None:
    put(logged_in, sample())
    tick = {"keys": ["AC-01"], "by": "lane t1", "link": "https://example.com/c/1"}
    logged_in.post(f"{BASE}/demo/items:done", json=tick, headers=bearer())
    body = sample()
    del body["milestones"][0]["parts"][0]["items"][:2]  # AC-01 (done) and AC-02 (open) leave
    result = put(logged_in, body)
    assert result["items"]["removed"] == 2
    roadmap = detail(logged_in)
    gone = item(roadmap, "AC-01")
    assert gone["status"] == "dropped"
    assert gone["done_by"] == "alice" and gone["link"] == "https://example.com/c/1"
    assert gone["done_at"] is not None
    assert item(roadmap, "AC-02")["status"] == "dropped"
    assert part(roadmap, "api")["progress"] == {
        "done": 0,
        "total": 1,
        "unit": "items",
        "percent": 0,
    }
    assert kinds(roadmap)[:2] == ["item_dropped", "item_dropped"]

    result = put(logged_in, sample())
    assert result["items"]["restored"] == 2 and result["items"]["added"] == 0
    roadmap = detail(logged_in)
    assert item(roadmap, "AC-01")["status"] == "done"
    assert item(roadmap, "AC-02")["status"] == "open"
    assert db.scalar(sa.select(sa.func.count()).select_from(Item)) == 5


def test_ac08_removed_parts_and_milestones_are_hidden_not_deleted(
    logged_in: TestClient, db: Session
) -> None:
    put(logged_in, sample())
    body = sample()
    del body["milestones"][1]
    del body["milestones"][0]["parts"][1]
    result = put(logged_in, body)
    assert result["milestones"]["removed"] == 1 and result["parts"]["removed"] == 2
    roadmap = detail(logged_in)
    assert [m["code"] for m in roadmap["milestones"]] == ["M0"]
    assert [p["key"] for p in roadmap["milestones"][0]["parts"]] == ["api"]
    assert roadmap["progress"]["total"] == 3
    assert db.scalar(sa.select(sa.func.count()).select_from(Milestone)) == 2
    assert db.scalar(sa.select(sa.func.count()).select_from(Part)) == 3
    assert {"milestone_removed", "part_removed", "item_dropped"} <= set(kinds(roadmap))
    # A removed part cannot be written to.
    response = logged_in.patch(f"{BASE}/demo/parts/web", json={"note": "x"})
    assert response.status_code == 404

    assert put(logged_in, sample())["parts"]["restored"] == 2
    assert [m["code"] for m in detail(logged_in)["milestones"]] == ["M0", "M1"]


def test_ac09_duplicate_keys_are_refused_and_nothing_is_written(logged_in: TestClient) -> None:
    body = sample()
    body["milestones"][0]["parts"][1]["items"][0]["key"] = "AC-01"
    response = logged_in.put(f"{BASE}/demo", json=body)
    assert response.status_code == 422 and "AC-01" in response.json()["detail"]
    assert logged_in.get(f"{BASE}/demo").status_code == 404

    body = sample()
    body["milestones"][1]["code"] = "M0"
    assert logged_in.put(f"{BASE}/demo", json=body).status_code == 422
    body = sample()
    body["milestones"][1]["parts"][0]["key"] = "api"
    assert logged_in.put(f"{BASE}/demo", json=body).status_code == 422
    assert logged_in.get(BASE).json() == []


def test_ac09_bad_shapes_are_refused(logged_in: TestClient) -> None:
    assert logged_in.put(f"{BASE}/Not_A_Slug", json=sample()).status_code == 422
    assert logged_in.put(f"{BASE}/decisions", json=sample()).status_code == 422
    assert logged_in.put(f"{BASE}/demo", json=sample() | {"surprise": 1}).status_code == 422
    body = sample()
    body["milestones"][0]["parts"][0]["items"][0]["key"] = "has space"
    assert logged_in.put(f"{BASE}/demo", json=body).status_code == 422


def test_a_part_without_a_key_gets_one_from_its_name(logged_in: TestClient) -> None:
    body = sample()
    del body["milestones"][1]["parts"][0]["key"]
    body["milestones"][1]["parts"][0]["name"] = "User Docs & FAQ"
    put(logged_in, body)
    assert milestone(detail(logged_in), "M1")["parts"][0]["key"] == "user-docs-faq"


def test_ac13_progress_counts_items_and_itemless_parts(logged_in: TestClient) -> None:
    put(logged_in, sample())
    logged_in.post(f"{BASE}/demo/items:done", json={"keys": ["AC-01", "AC-04"]})
    roadmap = detail(logged_in)
    assert part(roadmap, "api")["progress"] == {
        "done": 1,
        "total": 3,
        "unit": "items",
        "percent": 33,
    }
    assert milestone(roadmap, "M0")["progress"] == {
        "done": 2,
        "total": 5,
        "unit": "items",
        "percent": 40,
    }
    # "docs" has no items: it is one unit, counted in parts.
    assert milestone(roadmap, "M1")["progress"] == {
        "done": 0,
        "total": 1,
        "unit": "parts",
        "percent": 0,
    }
    assert roadmap["progress"] == {"done": 2, "total": 6, "unit": "items", "percent": 33}
    listed = logged_in.get(BASE).json()
    assert [(p["slug"], p["progress"]["percent"], p["needs_you"]) for p in listed] == [
        ("demo", 33, 0)
    ]


def test_ac13_percent_is_never_100_early_or_0_once_started() -> None:
    assert percent(0, 0) == 0
    assert percent(0, 7) == 0
    assert percent(1, 1000) == 1
    assert percent(999, 1000) == 99
    assert percent(1000, 1000) == 100
    assert percent(1, 3) == 33


def test_ac26_next_and_archive(logged_in: TestClient) -> None:
    put(logged_in, sample())
    put(logged_in, sample() | {"name": "Other"}, slug="other")
    response = logged_in.patch(
        f"{BASE}/demo", json={"next": "Lane t1: wire the API", "by": "planner"}, headers={}
    )
    assert response.status_code == 200 and response.json()["next"] == "Lane t1: wire the API"
    assert logged_in.patch(f"{BASE}/demo", json={"archived": True}).json()["archived"] is True
    assert [p["slug"] for p in logged_in.get(BASE).json()] == ["other"]
    assert [p["slug"] for p in logged_in.get(f"{BASE}?archived=true").json()] == ["other", "demo"]
    assert kinds(detail(logged_in))[:2] == ["project_archived", "next_set"]
    assert logged_in.patch(f"{BASE}/demo", json={}).status_code == 422
    assert logged_in.patch(f"{BASE}/nope", json={"next": "x"}).status_code == 404


def test_ac25_the_token_never_appears_in_responses(logged_in: TestClient) -> None:
    put(logged_in, sample())
    logged_in.post(f"{BASE}/demo/items:done", json={"keys": ["AC-01"]}, headers=bearer())
    for path in ("", "/demo", "/demo/events", "/decisions"):
        assert TOKEN not in logged_in.get(f"{BASE}{path}").text
