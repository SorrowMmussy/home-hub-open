from datetime import datetime, timedelta

from fastapi.testclient import TestClient
from homehub.core.security import utcnow
from sqlalchemy.orm import Session

from homehub_tasks.models import Task
from tests.conftest import bearer

BASE = datetime(2026, 1, 1)


def add(db: Session, title: str, status: str, minutes: int) -> None:
    stamp = BASE + timedelta(minutes=minutes)
    db.add(Task(title=title, status=status, created_at=stamp, updated_at=stamp))
    db.commit()


def test_list_requires_a_session(client: TestClient) -> None:
    assert client.get("/api/agent/tasks").status_code == 401
    # The agent token is not a session.
    assert client.get("/api/agent/tasks", headers=bearer()).status_code == 401
    assert client.get("/api/agent/tasks", cookies={"hh_session": "forged"}).status_code == 401


def test_list_with_session(logged_in: TestClient) -> None:
    assert logged_in.get("/api/agent/tasks").json() == []


def test_list_order_doing_first_then_finished_newest_first(
    logged_in: TestClient, db: Session
) -> None:
    add(db, "old-doing", "doing", 1)
    add(db, "done-a", "done", 2)
    add(db, "queued", "queued", 3)  # never listed
    add(db, "new-doing", "doing", 4)
    add(db, "failed-b", "failed", 5)
    titles = [t["title"] for t in logged_in.get("/api/agent/tasks").json()]
    assert titles == ["new-doing", "old-doing", "failed-b", "done-a"]


def test_list_caps_finished_tasks_at_ten_but_not_doing(logged_in: TestClient, db: Session) -> None:
    for i in range(15):
        add(db, f"job{i}", "failed" if i % 2 else "done", i)
    for i in range(12):
        add(db, f"run{i}", "doing", 100 + i)
    tasks = logged_in.get("/api/agent/tasks").json()
    assert [t["status"] for t in tasks[:12]] == ["doing"] * 12
    finished = [t["title"] for t in tasks[12:]]
    assert finished == [f"job{i}" for i in range(14, 4, -1)]  # last 10, newest first
    assert len(tasks) == 22


def test_response_columns(logged_in: TestClient, db: Session) -> None:
    add(db, "x", "doing", 0)
    task = logged_in.get("/api/agent/tasks").json()[0]
    assert set(task) == {
        "id",
        "title",
        "status",
        "source",
        "detail",
        "created_at",
        "updated_at",
    }


def test_patch_updates_status_detail_and_updated_at(client: TestClient) -> None:
    created = client.post("/api/agent/tasks", json={"title": "a"}, headers=bearer()).json()
    response = client.patch(
        f"/api/agent/tasks/{created['id']}",
        json={"status": "done", "detail": "all green"},
        headers=bearer(),
    )
    assert response.status_code == 200
    task = response.json()
    assert (task["status"], task["detail"]) == ("done", "all green")
    assert task["created_at"] == created["created_at"]
    assert datetime.fromisoformat(task["updated_at"]) > datetime.fromisoformat(
        created["updated_at"]
    )
    assert datetime.fromisoformat(task["updated_at"]) <= utcnow()


def test_patch_detail_only_keeps_status_and_null_clears_detail(client: TestClient) -> None:
    created = client.post(
        "/api/agent/tasks", json={"title": "a", "detail": "one"}, headers=bearer()
    ).json()
    url = f"/api/agent/tasks/{created['id']}"
    task = client.patch(url, json={"detail": "two"}, headers=bearer()).json()
    assert (task["status"], task["detail"]) == ("doing", "two")
    assert task["updated_at"] > created["updated_at"]
    task = client.patch(url, json={"detail": None}, headers=bearer()).json()
    assert task["detail"] is None


def test_validation_and_not_found(client: TestClient) -> None:
    post = client.post
    assert post("/api/agent/tasks", json={"title": ""}, headers=bearer()).status_code == 422
    assert (
        post(
            "/api/agent/tasks", json={"title": "a", "status": "todo"}, headers=bearer()
        ).status_code
        == 422
    )
    assert (
        post(
            "/api/agent/tasks", json={"title": "a", "source": "bad source!"}, headers=bearer()
        ).status_code
        == 422
    )
    assert (
        post(
            "/api/agent/tasks", json={"title": "a", "detail": "x" * 301}, headers=bearer()
        ).status_code
        == 422
    )
    created = post("/api/agent/tasks", json={"title": "a"}, headers=bearer()).json()
    url = f"/api/agent/tasks/{created['id']}"
    assert client.patch(url, json={}, headers=bearer()).status_code == 422
    assert client.patch(url, json={"status": "nope"}, headers=bearer()).status_code == 422
    assert client.patch(url, json={"status": None}, headers=bearer()).status_code == 422
    assert (
        client.patch("/api/agent/tasks/999", json={"status": "done"}, headers=bearer()).status_code
        == 404
    )
