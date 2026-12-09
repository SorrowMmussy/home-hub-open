"""Synthetic roadmap bodies shared by the roadmap tests."""

from typing import Any

from fastapi.testclient import TestClient

from tests.conftest import bearer

BASE = "/api/agent/tasks/roadmaps"
# The smallest valid PNG header plus padding: enough for the signature check.
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


def sample() -> dict[str, Any]:
    """Two milestones, three parts, five items; nothing done."""
    return {
        "name": "Demo project",
        "description": "Synthetic roadmap",
        "repo": "https://example.com/demo",
        "milestones": [
            {
                "code": "M0",
                "name": "Platform",
                "exit": "Deploys on push",
                "parts": [
                    {
                        "key": "api",
                        "name": "API",
                        "items": [
                            {"key": "AC-01", "title": "Health check"},
                            {"key": "AC-02", "title": "Login"},
                            {"key": "AC-03", "title": "Logout"},
                        ],
                    },
                    {
                        "key": "web",
                        "name": "Web",
                        "items": [
                            {"key": "AC-04", "title": "Home page"},
                            {"key": "AC-05", "title": "Settings page"},
                        ],
                    },
                ],
            },
            {
                "code": "M1",
                "name": "Launch",
                "exit": "First user signs up",
                "parts": [{"key": "docs", "name": "Docs"}],
            },
        ],
    }


def put(client: TestClient, body: dict[str, Any], slug: str = "demo") -> dict[str, Any]:
    response = client.put(f"{BASE}/{slug}", json=body, headers=bearer())
    assert response.status_code == 200, response.text
    result: dict[str, Any] = response.json()
    return result


def detail(client: TestClient, slug: str = "demo") -> dict[str, Any]:
    response = client.get(f"{BASE}/{slug}")
    assert response.status_code == 200, response.text
    result: dict[str, Any] = response.json()
    return result


def part(roadmap: dict[str, Any], key: str) -> dict[str, Any]:
    for milestone in roadmap["milestones"]:
        for candidate in milestone["parts"]:
            if candidate["key"] == key:
                found: dict[str, Any] = candidate
                return found
    raise AssertionError(f"no part {key}")


def item(roadmap: dict[str, Any], key: str) -> dict[str, Any]:
    for milestone in roadmap["milestones"]:
        for candidate in milestone["parts"]:
            for entry in candidate["items"]:
                if entry["key"] == key:
                    found: dict[str, Any] = entry
                    return found
    raise AssertionError(f"no item {key}")


def milestone(roadmap: dict[str, Any], code: str) -> dict[str, Any]:
    found: dict[str, Any] = next(m for m in roadmap["milestones"] if m["code"] == code)
    return found


def kinds(roadmap: dict[str, Any]) -> list[str]:
    return [event["kind"] for event in roadmap["events"]]
