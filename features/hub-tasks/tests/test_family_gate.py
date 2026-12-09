"""Tasks and Roadmaps are the owner's: closed to other people unless the owner ticks them.

The agent token keeps working without a cookie; with a cookie, the core gate decides first.
"""

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from homehub import migrate
from homehub.app import create_app
from homehub.core.db import make_engine
from homehub.testing import add_user, assert_gated, client_for, grant, route_census

from homehub_tasks import MIGRATIONS
from tests.conftest import EP, bearer, make_settings
from tests.roadmap_samples import BASE, sample

FORBIDDEN = {"detail": "module_forbidden"}
TASKS = "/api/agent/tasks"
CHATS = "/api/tasks/chats"
CHAT = f"{CHATS}/chat_abc"
QUESTION = {"question": "Go live?", "options": ["Yes", "Not yet"], "by": "planner"}
# Routes that only a Hub login opens (no token path): without a cookie they answer 401.
SESSION_ONLY = {
    ("GET", TASKS),
    ("GET", BASE),
    ("GET", f"{BASE}/{{slug}}"),
    ("GET", f"{BASE}/{{slug}}/events"),
    ("GET", f"{BASE}/proof-images/{{image_id}}"),
    ("GET", f"{BASE}/{{slug}}/decisions/{{key}}/media"),
    ("POST", f"{BASE}/{{slug}}/decisions/{{key}}/answer"),
    ("GET", CHATS),
    ("GET", f"{CHATS}/{{chat_id}}/media"),
}
PARAMS = {"slug": "demo", "key": "go-live", "code": "M0", "task_id": 1, "image_id": 1}
PARAMS_CHAT = {"chat_id": "chat_abc"}


@pytest.fixture
def app(tmp_path: Path) -> Iterator[FastAPI]:
    settings = make_settings(tmp_path)
    engine = make_engine(settings)
    migrate.upgrade(engine, {"tasks": MIGRATIONS})
    engine.dispose()
    built = create_app(settings, eps=[EP])
    add_user(built, "zoe", role="owner")
    add_user(built, "ann")
    yield built


@pytest.fixture
def agent(app: FastAPI) -> Iterator[TestClient]:
    """No cookie: an agent with the token."""
    with TestClient(app) as client:
        yield client


def seed_board(agent: TestClient) -> None:
    """One task, one chat, one roadmap with an open question, all written with the token."""
    assert agent.post(TASKS, json={"title": "Build"}, headers=bearer()).status_code == 201
    assert agent.put(CHAT, json={"title": "Chat"}, headers=bearer()).status_code == 201
    assert agent.put(f"{BASE}/demo", json=sample(), headers=bearer()).status_code == 200
    r = agent.put(f"{BASE}/demo/decisions/go-live", json=QUESTION, headers=bearer())
    assert r.status_code == 201


def path_of(template: str) -> str:
    return template.format(**PARAMS, **PARAMS_CHAT)


def test_declared_grant_none(app: FastAPI) -> None:
    (tasks,) = [m for m in app.state.modules if m.name == "tasks"]
    assert (tasks.spec.access, tasks.spec.spaces, tasks.spec.grantable) == ("grant", "none", True)


def test_every_session_route_is_closed_to_an_adult_without_the_tick(
    app: FastAPI, agent: TestClient
) -> None:
    seed_board(agent)
    assert route_census(app, "tasks") >= SESSION_ONLY
    assert_gated(app, "tasks", outsider="ann", exempt={})
    assert_gated(app, "tasks", outsider="ann", params=PARAMS | PARAMS_CHAT, exempt={})


def test_a_valid_agent_token_does_not_open_it_to_a_logged_in_adult(
    app: FastAPI, agent: TestClient
) -> None:
    seed_board(agent)
    with client_for(app, "ann") as ann:
        calls = [
            ann.post(TASKS, json={"title": "x"}, headers=bearer()),
            ann.patch(f"{TASKS}/1", json={"status": "done"}, headers=bearer()),
            ann.put(CHAT, json={"title": "x"}, headers=bearer()),
            ann.delete(CHAT, headers=bearer()),
            ann.put(f"{BASE}/demo", json=sample(), headers=bearer()),
            ann.put(f"{BASE}/demo/decisions/go-live", json=QUESTION, headers=bearer()),
            ann.get(f"{BASE}/decisions", headers=bearer()),
            ann.post(f"{BASE}/decisions:seen", json={"ids": [1]}, headers=bearer()),
            ann.post(f"{BASE}/demo/decisions/go-live/answer", json={"option": 0}, headers=bearer()),
        ]
    assert [(r.status_code, r.json()) for r in calls] == [(403, FORBIDDEN)] * len(calls)
    # Nothing she sent got through.
    assert agent.get(f"{BASE}/decisions?answered=yes", headers=bearer()).json() == []


def test_a_granted_adult_reads_everything_and_answers(app: FastAPI, agent: TestClient) -> None:
    seed_board(agent)
    grant(app, "ann", "tasks")
    with client_for(app, "ann") as ann:
        for path in (TASKS, BASE, f"{BASE}/demo", f"{BASE}/demo/events", CHATS):
            assert ann.get(path).status_code == 200, path
        assert [t["title"] for t in ann.get(TASKS).json()] == ["Build"]
        r = ann.post(f"{BASE}/demo/decisions/go-live/answer", json={"option": 0})
        assert r.status_code == 200
        assert (r.json()["answer"], r.json()["answered_by"]) == ("Yes", "ann")
    unseen = agent.get(f"{BASE}/decisions?answered=unseen", headers=bearer()).json()
    assert [(d["key"], d["answered_by"]) for d in unseen] == [("go-live", "ann")]


def test_without_a_cookie_token_routes_work_as_today(agent: TestClient) -> None:
    seed_board(agent)
    assert agent.post(TASKS, json={"title": "x"}, headers=bearer("wrong")).status_code == 403
    assert agent.post(TASKS, json={"title": "x"}).status_code == 403
    assert agent.put(CHAT, json={"title": "x"}, headers=bearer("wrong")).status_code == 403
    assert agent.put(f"{BASE}/demo", json=sample(), headers=bearer("wrong")).status_code == 403
    assert agent.put(f"{BASE}/demo", json=sample()).status_code == 401
    assert agent.get(f"{BASE}/decisions", headers=bearer()).status_code == 200
    assert agent.get(f"{BASE}/decisions", headers=bearer("wrong")).status_code == 403


def test_without_a_cookie_session_only_routes_answer_401(agent: TestClient) -> None:
    seed_board(agent)
    bad = []
    for method, template in sorted(SESSION_ONLY):
        body = {"option": 0} if method == "POST" else None
        r = agent.request(method, path_of(template), json=body, headers=bearer())
        if r.status_code != 401:
            bad.append(f"{method} {template} answered {r.status_code}")
    assert bad == []


def test_the_owner_keeps_everything(app: FastAPI, agent: TestClient) -> None:
    seed_board(agent)
    with client_for(app, "zoe") as zoe:
        for path in (TASKS, BASE, f"{BASE}/demo", f"{BASE}/demo/events", CHATS):
            assert zoe.get(path).status_code == 200, path
        assert zoe.patch(f"{BASE}/demo", json={"archived": False}).status_code == 200
        r = zoe.post(f"{BASE}/demo/decisions/go-live/answer", json={"text": "Wait"})
        assert (r.status_code, r.json()["answered_by"]) == (200, "zoe")
