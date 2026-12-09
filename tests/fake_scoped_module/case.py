"""The fake module's ``IsolationCase``: what a real module's suite writes once."""

from collections.abc import Callable
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx import Response

from homehub import migrate
from homehub.app import create_app
from homehub.core.db import make_engine
from homehub.testing.isolation import IsolationCase
from tests.conftest import make_settings
from tests.fake_scoped_module import MIGRATIONS, NAME, PREFIX, entry_point

NOTE = ("PATCH", f"{PREFIX}/notes/{{note_id}}")
DELETE_NOTE = ("DELETE", f"{PREFIX}/notes/{{note_id}}")
LINES = ("POST", f"{PREFIX}/lines")
AGENT = ("GET", f"{PREFIX}/agent/summary")


def make_app(planted: str = "") -> Callable[[Path], FastAPI]:
    def build(folder: Path) -> FastAPI:
        settings = make_settings(folder)
        engine = make_engine(settings)
        migrate.upgrade(engine, {NAME: MIGRATIONS})
        engine.dispose()
        return create_app(settings, eps=[entry_point(planted)])

    return build


def ok(response: Response, status: int = 200) -> Any:
    assert response.status_code == status, (response.request.url.path, response.status_code)
    return response.json() if response.content else None


def seed(client: TestClient, tag: str) -> dict[str, Any]:
    shopping = ok(client.post(f"{PREFIX}/notes", json={"title": f"shopping {tag}"}), 201)
    chores = ok(client.post(f"{PREFIX}/notes", json={"title": f"chores {tag}"}), 201)
    ok(client.patch(f"{PREFIX}/notes/{chores['id']}", json={"done": True}))
    line = ok(client.post(f"{PREFIX}/lines", json={"note_id": shopping["id"], "text": tag}), 201)
    return {"note_id": shopping["id"], "done_id": chores["id"], "line_id": line["id"]}


def mutate(client: TestClient, ids: dict[str, Any]) -> None:
    ok(client.post(f"{PREFIX}/notes", json={"title": "new"}), 201)
    ok(client.patch(f"{PREFIX}/notes/{ids['note_id']}", json={"title": "renamed"}))
    ok(client.post(f"{PREFIX}/lines", json={"note_id": ids["note_id"], "text": "eggs"}), 201)
    ok(client.delete(f"{PREFIX}/lines/{ids['line_id']}"), 204)
    ok(client.delete(f"{PREFIX}/notes/{ids['done_id']}"), 204)
    ok(client.patch(f"{PREFIX}/notes/{ids['note_id']}", json={"done": True}))
    ok(client.post(f"{PREFIX}/notes/delete-done"))  # "apply to all"


def make_case(planted: str = "", **overrides: Any) -> IsolationCase:
    values: dict[str, Any] = {
        "module": NAME,
        "make_app": make_app(planted),
        "seed": seed,
        "mutate": mutate,
        "bodies": {
            ("POST", f"{PREFIX}/notes"): {"title": "x"},
            NOTE: {"title": "x"},
            DELETE_NOTE: None,
            ("POST", f"{PREFIX}/notes/delete-done"): None,
            LINES: {"note_id": 1, "text": "x"},
            ("DELETE", f"{PREFIX}/lines/{{line_id}}"): None,
        },
        "foreign_bodies": [
            (
                "POST",
                f"{PREFIX}/lines",
                lambda own, foreign: {"note_id": foreign["note_id"], "text": "x"},
            ),
        ],
        "exempt": {AGENT: "agent token (tests/test_testing_isolation.py::test_agent_route)"},
        "query": {("GET", f"{PREFIX}/search"): {"q": "shopping"}},
        "param_keys": {DELETE_NOTE: {"note_id": "done_id"}},
    }
    return IsolationCase(**(values | overrides))
