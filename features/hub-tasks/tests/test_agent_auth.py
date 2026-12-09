import pytest
from fastapi.testclient import TestClient

from tests.conftest import TOKEN, bearer

BODY = {"title": "build"}


@pytest.mark.parametrize(
    "headers",
    [
        {},
        bearer("wrong"),
        bearer(TOKEN + "x"),
        bearer(TOKEN[:-1]),
        {"Authorization": TOKEN},  # no scheme
        {"Authorization": f"Basic {TOKEN}"},
        {"Authorization": "Bearer "},
    ],
)
def test_post_without_valid_token_is_403(client: TestClient, headers: dict[str, str]) -> None:
    assert client.post("/api/agent/tasks", json=BODY, headers=headers).status_code == 403
    assert (
        client.patch("/api/agent/tasks/1", json={"status": "done"}, headers=headers).status_code
        == 403
    )


def test_token_is_checked_before_the_body(client: TestClient) -> None:
    assert client.post("/api/agent/tasks", json={"title": ""}).status_code == 403


def test_valid_token_creates_a_task(client: TestClient) -> None:
    response = client.post(
        "/api/agent/tasks",
        json={"title": " build ", "source": "claude", "detail": "step 1"},
        headers=bearer(),
    )
    assert response.status_code == 201
    task = response.json()
    assert (task["title"], task["status"], task["source"], task["detail"]) == (
        "build",
        "doing",
        "claude",
        "step 1",
    )
    assert task["created_at"] == task["updated_at"]


def test_session_cookie_is_not_enough_for_writes(logged_in: TestClient) -> None:
    assert logged_in.post("/api/agent/tasks", json=BODY).status_code == 403
    assert logged_in.patch("/api/agent/tasks/1", json={"status": "done"}).status_code == 403


@pytest.mark.parametrize("value", [None, ""])
def test_unset_or_empty_token_disables_writes(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, value: str | None
) -> None:
    if value is None:
        monkeypatch.delenv("HUB_AGENT_TOKEN")
    else:
        monkeypatch.setenv("HUB_AGENT_TOKEN", value)
    for headers in ({}, bearer(""), bearer("anything")):
        assert client.post("/api/agent/tasks", json=BODY, headers=headers).status_code == 403
        assert (
            client.patch("/api/agent/tasks/1", json={"status": "done"}, headers=headers).status_code
            == 403
        )


def test_token_is_compared_with_compare_digest(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple[bytes, bytes]] = []

    def deny(a: bytes, b: bytes) -> bool:
        calls.append((a, b))
        return False

    monkeypatch.setattr("homehub_tasks.auth.hmac.compare_digest", deny)
    assert client.post("/api/agent/tasks", json=BODY, headers=bearer()).status_code == 403
    assert calls == [(TOKEN.encode(), TOKEN.encode())]


def test_token_is_not_logged_or_echoed(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level("DEBUG"):
        response = client.post("/api/agent/tasks", json=BODY, headers=bearer("guess-123"))
    assert response.status_code == 403
    assert "guess-123" not in response.text + caplog.text
    assert TOKEN not in response.text + caplog.text
