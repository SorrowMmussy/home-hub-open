"""The menu badge reads two lists on every Hub page: a fixed number of queries, same numbers."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from homehub.core.security import utcnow
from sqlalchemy import Engine, event, update
from sqlalchemy.orm import Session

from homehub_tasks.roadmaps.models import ProofImage
from tests.conftest import bearer
from tests.roadmap_samples import BASE, PNG, detail, put

LISTS = [BASE, f"{BASE}/decisions?answered=no"]


def _items(part: str, done: int, total: int) -> list[dict[str, Any]]:
    return [
        {"key": f"{part}-{i}", "title": f"{part} {i}", **({"done": True} if i < done else {})}
        for i in range(total)
    ]


def _body() -> dict[str, Any]:
    """Every way a part gets its status, plus needs on parts and milestones."""
    return {
        "name": "Synthetic",
        "milestones": [
            {
                "code": "M0",
                "name": "First",
                "parts": [
                    {"key": "proved", "name": "A", "items": _items("a", 2, 2), "proof": "ok"},
                    {"key": "pictured", "name": "B", "items": _items("b", 2, 2)},
                    {"key": "unproved", "name": "C", "items": _items("c", 2, 2)},
                    {"key": "ask", "name": "D", "items": _items("d", 1, 3)},
                    {
                        "key": "stuck",
                        "name": "E",
                        "items": _items("e", 0, 2),
                        "status": "stuck",
                        "waiting_on": "a key",
                    },
                    {"key": "after", "name": "F", "items": _items("f", 0, 4), "needs": ["ask"]},
                    {"key": "reopened", "name": "G", "status": "done", "proof": "ok"},
                ],
            },
            {
                "code": "M1",
                "name": "Second",
                "needs": ["M0"],
                "parts": [
                    {"key": "empty", "name": "H"},
                    {"key": "gone", "name": "I", "items": _items("i", 1, 5)},
                ],
            },
            {
                "code": "M2",
                "name": "Dropped",
                "parts": [{"key": "old", "name": "J", "items": _items("j", 1, 5)}],
            },
        ],
    }


def _ask(client: TestClient, slug: str, key: str, part: str | None) -> None:
    body = {"question": "Which one?", "options": ["a", "b"], "part": part}
    url = f"{BASE}/{slug}/decisions/{key}"
    response = client.put(url, json=body, headers=bearer())
    assert response.status_code in (200, 201), response.text


def _roadmap(client: TestClient, slug: str) -> None:
    body = _body()
    put(client, body, slug)
    response = client.post(
        f"{BASE}/{slug}/parts/pictured/proof-images",
        content=PNG,
        headers=bearer() | {"Content-Type": "image/png"},
    )
    assert response.status_code in (200, 201), response.text
    _ask(client, slug, "about-part", "ask")
    _ask(client, slug, "about-done", "proved")
    _ask(client, slug, "general", None)
    # Second sync: a closed part gets a new item; an item, a part and a milestone disappear.
    body["milestones"][0]["parts"][6] = {"key": "reopened", "name": "G", "items": _items("g", 0, 1)}
    body["milestones"][0]["parts"][3]["items"].pop()
    body["milestones"][1]["parts"].pop()
    body["milestones"].pop()
    put(client, body, slug)


@contextmanager
def _count_queries() -> Iterator[list[str]]:
    seen: list[str] = []

    def note(_conn: Any, _cursor: Any, statement: str, *_: Any) -> None:
        seen.append(statement)

    event.listen(Engine, "before_cursor_execute", note)
    try:
        yield seen
    finally:
        event.remove(Engine, "before_cursor_execute", note)


@pytest.mark.parametrize("url", LISTS)
def test_more_roadmaps_do_not_mean_more_queries(logged_in: TestClient, url: str) -> None:
    def run() -> list[str]:
        with _count_queries() as seen:
            assert logged_in.get(url).status_code == 200
        return [s for s in seen if "tasks_" in s]

    _roadmap(logged_in, "one")
    first = run()
    for slug in ("two", "three", "four"):
        _roadmap(logged_in, slug)
    assert len(run()) == len(first) <= 6
    assert not [s for s in first if "tasks_rm_item.title" in s]  # items are counted, not loaded


def test_lists_agree_with_the_full_roadmap(logged_in: TestClient, db: Session) -> None:
    _roadmap(logged_in, "one")
    put(logged_in, {"name": "Bare", "milestones": []}, "bare")
    parts_only = [{"key": "p", "name": "P"}, {"key": "q", "name": "Q"}]
    put(
        logged_in,
        {"name": "Parts", "milestones": [{"code": "M0", "name": "M", "parts": parts_only}]},
        "parts",
    )
    _ask(logged_in, "parts", "later", "p")
    assert logged_in.post(f"{BASE}/parts/decisions/later/snooze").status_code == 200
    # An expired picture still counts as proof.
    db.execute(update(ProofImage).values(expires_at=utcnow() - timedelta(days=1)))
    db.commit()

    rows = logged_in.get(BASE).json()
    assert {r["slug"] for r in rows} == {"one", "bare", "parts"}
    for row in rows:
        full = detail(logged_in, row["slug"])
        assert row == {key: full[key] for key in row}
    one = next(r for r in rows if r["slug"] == "one")
    # 6 done + 1 of 2 + 0 of 2, 4 and 1 + the part without items; the open ask and the stuck part.
    assert one["progress"] == {"done": 7, "total": 16, "unit": "items", "percent": 44}
    assert (one["needs_you"], one["blocked"]) == (3, 2)
    parts = next(r for r in rows if r["slug"] == "parts")
    assert (parts["progress"]["unit"], parts["needs_you"], parts["blocked"]) == ("parts", 0, 1)

    asks = logged_in.get(f"{BASE}/decisions?answered=no").json()
    full_asks = [d for s in ("one", "parts") for d in detail(logged_in, s)["decisions"]["open"]]
    assert sorted(asks, key=lambda d: d["id"]) == sorted(full_asks, key=lambda d: d["id"])
    held = {d["key"]: d["held_percent"] for d in asks}
    assert held["about-part"] > 0
    assert held["about-done"] is held["general"] is None
