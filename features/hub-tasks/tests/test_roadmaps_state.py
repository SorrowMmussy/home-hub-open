"""Ticks, part and milestone state, history."""

from datetime import datetime

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from homehub_tasks.roadmaps.models import Item
from tests.conftest import bearer
from tests.roadmap_samples import BASE, detail, item, kinds, milestone, part, put, sample


def test_ac10_bulk_tick_with_the_agent_token(client: TestClient) -> None:
    put(client, sample())
    body = {
        "keys": ["AC-01", "AC-02"],
        "by": "lane garden-robot-t1",
        "link": "https://example.com/pull/7",
    }
    response = client.post(f"{BASE}/demo/items:done", json=body, headers=bearer())
    assert response.status_code == 200
    assert response.json() == {"changed": ["AC-01", "AC-02"], "unchanged": []}


def test_ac10_ticking_again_keeps_the_first_date(logged_in: TestClient, db: Session) -> None:
    put(logged_in, sample())
    first = {"keys": ["AC-01"], "by": "lane t1", "link": "https://example.com/pull/7"}
    logged_in.cookies.clear()
    assert logged_in.post(f"{BASE}/demo/items:done", json=first, headers=bearer()).json() == {
        "changed": ["AC-01"],
        "unchanged": [],
    }
    row = db.scalar(select(Item).where(Item.key == "AC-01"))
    assert row is not None and row.done_by == "lane t1"
    row.done_at = datetime(2026, 11, 1, 9, 0)
    db.commit()

    again = {"keys": ["AC-01", "AC-02", "AC-01"], "by": "lane t2"}
    result = logged_in.post(f"{BASE}/demo/items:done", json=again, headers=bearer()).json()
    assert result == {"changed": ["AC-02"], "unchanged": ["AC-01"]}
    db.expire_all()
    rows = {i.key: i for i in db.scalars(select(Item))}
    assert rows["AC-01"].done_at == datetime(2026, 11, 1, 9, 0)
    assert rows["AC-01"].done_by == "lane t1"
    assert rows["AC-01"].link == "https://example.com/pull/7"
    assert rows["AC-02"].done_by == "lane t2" and rows["AC-02"].link is None


def test_ac11_unknown_key_ticks_nothing(logged_in: TestClient) -> None:
    put(logged_in, sample())
    response = logged_in.post(f"{BASE}/demo/items:done", json={"keys": ["AC-01", "AC-99"]})
    assert response.status_code == 404 and "AC-99" in response.json()["detail"]
    assert item(detail(logged_in), "AC-01")["status"] == "open"
    assert logged_in.post(f"{BASE}/nope/items:done", json={"keys": ["AC-01"]}).status_code == 404
    assert logged_in.post(f"{BASE}/demo/items:done", json={"keys": []}).status_code == 422


def test_ac11_dropped_items_cannot_be_ticked(logged_in: TestClient) -> None:
    put(logged_in, sample())
    body = sample()
    del body["milestones"][0]["parts"][0]["items"][0]
    put(logged_in, body)
    assert logged_in.post(f"{BASE}/demo/items:done", json={"keys": ["AC-01"]}).status_code == 404


def test_ac12_reopen_and_ac25_history(logged_in: TestClient) -> None:
    put(logged_in, sample())
    logged_in.post(f"{BASE}/demo/items:done", json={"keys": ["AC-01"]})
    result = logged_in.post(f"{BASE}/demo/items:reopen", json={"keys": ["AC-01", "AC-02"]}).json()
    assert result == {"changed": ["AC-01"], "unchanged": ["AC-02"]}
    roadmap = detail(logged_in)
    reopened = item(roadmap, "AC-01")
    assert (reopened["status"], reopened["done_at"], reopened["done_by"]) == ("open", None, None)
    assert kinds(roadmap) == ["item_reopened", "item_done", "project_created"]
    newest = roadmap["events"][0]
    assert (newest["by"], newest["ref_kind"], newest["ref"], newest["detail"]) == (
        "alice",
        "item",
        "AC-01",
        "Health check",
    )
    assert newest["at"]
    events = logged_in.get(f"{BASE}/demo/events?limit=2").json()
    assert [e["kind"] for e in events] == ["item_reopened", "item_done"]


def test_ac14_stuck_needs_waiting_on(logged_in: TestClient) -> None:
    put(logged_in, sample())
    response = logged_in.patch(f"{BASE}/demo/parts/api", json={"status": "stuck"})
    assert response.status_code == 422 and "waiting_on" in response.json()["detail"]
    assert part(detail(logged_in), "api")["status"] == "idle"

    body = {"status": "stuck", "waiting_on": "vendor test account", "by": "lane t1"}
    response = logged_in.patch(f"{BASE}/demo/parts/api", json=body, headers=bearer())
    assert response.status_code == 200
    api = part(response.json(), "api")
    assert (api["status"], api["waiting_on"]) == ("stuck", "vendor test account")
    assert response.json()["events"][0]["detail"] == "stuck: waiting on vendor test account"
    # Clearing the reason while it stays stuck is refused too.
    assert logged_in.patch(f"{BASE}/demo/parts/api", json={"waiting_on": None}).status_code == 422

    # Back to automatic: the stale reason goes away.
    response = logged_in.patch(f"{BASE}/demo/parts/api", json={"status": None})
    api = part(response.json(), "api")
    assert (api["status"], api["waiting_on"]) == ("idle", None)
    assert logged_in.patch(f"{BASE}/demo/parts/nope", json={"note": "x"}).status_code == 404
    assert logged_in.patch(f"{BASE}/demo/parts/api", json={}).status_code == 422
    assert logged_in.patch(f"{BASE}/demo/parts/api", json={"status": "weird"}).status_code == 422


def test_ac15_done_needs_proof(logged_in: TestClient) -> None:
    put(logged_in, sample())
    response = logged_in.patch(f"{BASE}/demo/parts/docs", json={"status": "done"})
    assert response.status_code == 422 and "proof" in response.json()["detail"]
    assert part(detail(logged_in), "docs")["status"] == "idle"

    body = {"status": "done", "proof": "58 tests pass"}
    response = logged_in.patch(f"{BASE}/demo/parts/docs", json=body)
    assert response.status_code == 200
    docs = part(response.json(), "docs")
    assert docs["status"] == "done" and docs["proof"]["text"] == "58 tests pass"
    assert docs["done_at"] is not None
    assert docs["progress"] == {"done": 1, "total": 1, "unit": "parts", "percent": 100}
    assert milestone(response.json(), "M1")["progress"]["percent"] == 100


def test_ac15_done_is_refused_while_items_are_open(logged_in: TestClient) -> None:
    put(logged_in, sample())
    body = {"status": "done", "proof": "58 tests pass"}
    response = logged_in.patch(f"{BASE}/demo/parts/api", json=body)
    assert response.status_code == 422 and "3 items are still open" in response.json()["detail"]
    # Nothing of the refused request is kept, not even the proof.
    assert part(detail(logged_in), "api")["proof"]["text"] is None


def test_ac16_all_items_done_needs_proof_to_read_done(logged_in: TestClient) -> None:
    put(logged_in, sample())
    logged_in.post(f"{BASE}/demo/items:done", json={"keys": ["AC-04"]})
    web = part(detail(logged_in), "web")
    assert (web["status"], web["needs_proof"]) == ("in_progress", False)

    logged_in.post(f"{BASE}/demo/items:done", json={"keys": ["AC-05"]})
    web = part(detail(logged_in), "web")
    assert (web["status"], web["needs_proof"], web["progress"]["percent"]) == (
        "in_progress",
        True,
        100,
    )

    response = logged_in.patch(f"{BASE}/demo/parts/web", json={"proof": "9 tests pass"})
    web = part(response.json(), "web")
    assert (web["status"], web["needs_proof"]) == ("done", False)
    assert web["done_at"] is not None

    # A new open item reopens the part even if it was closed by hand.
    assert logged_in.patch(f"{BASE}/demo/parts/web", json={"status": "done"}).status_code == 200
    body = sample()
    body["milestones"][0]["parts"][1]["items"].append({"key": "AC-06", "title": "Late addition"})
    put(logged_in, body)
    assert part(detail(logged_in), "web")["status"] == "in_progress"


def test_ac17_exit_met_needs_proof(logged_in: TestClient) -> None:
    put(logged_in, sample())
    response = logged_in.patch(f"{BASE}/demo/milestones/M0", json={"exit_met": True})
    assert response.status_code == 422 and "proof" in response.json()["detail"]

    body = {"exit_met": "2026-11-16", "proof": "Deployed 3 times, 41 tests pass", "by": "lane t1"}
    response = logged_in.patch(f"{BASE}/demo/milestones/M0", json=body, headers=bearer())
    assert response.status_code == 200
    m0 = milestone(response.json(), "M0")
    assert m0["status"] == "exit_met"
    assert m0["exit_met_at"] == "2026-11-16T12:00:00"
    assert m0["proof"]["text"] == "Deployed 3 times, 41 tests pass"
    assert "milestone_exit_met" in kinds(response.json())

    # Saying "met" again keeps the date; clearing it works.
    again = logged_in.patch(f"{BASE}/demo/milestones/M0", json={"exit_met": True}).json()
    assert milestone(again, "M0")["exit_met_at"] == "2026-11-16T12:00:00"
    cleared = logged_in.patch(f"{BASE}/demo/milestones/M0", json={"exit_met": False}).json()
    assert milestone(cleared, "M0")["status"] == "not_started"
    assert logged_in.patch(f"{BASE}/demo/milestones/M9", json={"exit_met": 1}).status_code == 404


def test_ac18_milestone_chip_status(logged_in: TestClient) -> None:
    put(logged_in, sample())
    assert milestone(detail(logged_in), "M0")["status"] == "not_started"
    logged_in.post(f"{BASE}/demo/items:done", json={"keys": ["AC-01"]})
    assert milestone(detail(logged_in), "M0")["status"] == "in_progress"

    # A part that is marked in progress starts its milestone even with nothing ticked.
    logged_in.patch(f"{BASE}/demo/parts/docs", json={"status": "in_progress"})
    assert milestone(detail(logged_in), "M1")["status"] == "in_progress"

    logged_in.patch(f"{BASE}/demo/milestones/M1", json={"status": "done"})
    assert milestone(detail(logged_in), "M1")["status"] == "done"
    logged_in.patch(f"{BASE}/demo/milestones/M1", json={"status": None})
    assert milestone(detail(logged_in), "M1")["status"] == "in_progress"
    response = logged_in.patch(f"{BASE}/demo/milestones/M1", json={"status": "exit_met"})
    assert response.status_code == 422


def test_lane_and_note_are_kept(logged_in: TestClient) -> None:
    put(logged_in, sample())
    body = {"lane": "garden-robot-t1", "lane_state": "queued", "note": "needs proof"}
    api = part(logged_in.patch(f"{BASE}/demo/parts/api", json=body).json(), "api")
    assert (api["lane"], api["lane_state"], api["note"]) == (
        "garden-robot-t1",
        "queued",
        "needs proof",
    )
    cleared = logged_in.patch(f"{BASE}/demo/parts/api", json={"lane": None, "lane_state": None})
    assert part(cleared.json(), "api")["lane"] is None
    assert logged_in.patch(f"{BASE}/demo/parts/api", json={"lane_state": "x"}).status_code == 422


def test_ac15_proof_cannot_be_removed_from_something_done(logged_in: TestClient) -> None:
    put(logged_in, sample())
    done = {"status": "done", "proof": "58 tests pass"}
    assert logged_in.patch(f"{BASE}/demo/parts/docs", json=done).status_code == 200
    response = logged_in.patch(f"{BASE}/demo/parts/docs", json={"proof": None})
    assert response.status_code == 422 and "proof" in response.json()["detail"]
    assert part(detail(logged_in), "docs")["proof"]["text"] == "58 tests pass"
    # Other fields of a done part can still change.
    assert logged_in.patch(f"{BASE}/demo/parts/docs", json={"note": "shipped"}).status_code == 200

    met = {"exit_met": True, "proof": "41 tests pass"}
    assert logged_in.patch(f"{BASE}/demo/milestones/M0", json=met).status_code == 200
    assert logged_in.patch(f"{BASE}/demo/milestones/M0", json={"proof": None}).status_code == 422
    both = {"proof": None, "exit_met": False}
    assert logged_in.patch(f"{BASE}/demo/milestones/M0", json=both).status_code == 200
