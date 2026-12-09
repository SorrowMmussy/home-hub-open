import pytest
from fastapi.testclient import TestClient

from homehub_status.service import StatusService
from tests.conftest import TOKEN, bearer, report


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
def test_missing_or_wrong_token_is_401(
    client: TestClient, service: StatusService, headers: dict[str, str]
) -> None:
    r = client.post("/api/status/report", json=report(), headers=headers)
    assert r.status_code == 401
    assert r.headers["www-authenticate"] == "Bearer"
    assert service.get().reported_at is None


def test_valid_token_stores_and_returns_204(client: TestClient, service: StatusService) -> None:
    r = client.post("/api/status/report", json=report(), headers=bearer())
    assert r.status_code == 204
    assert r.content == b""
    assert [c.id for c in service.get().components] == ["nas", "hub"]


def test_token_is_checked_before_the_body(client: TestClient) -> None:
    assert client.post("/api/status/report", json={"bad": 1}).status_code == 401
    big = "x" * 100_000
    assert client.post("/api/status/report", content=big).status_code == 401


def test_session_cookie_is_not_enough(logged_in: TestClient) -> None:
    assert logged_in.post("/api/status/report", json=report()).status_code == 401


@pytest.mark.parametrize("value", [None, "", "   "])
def test_unset_token_is_503(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, value: str | None
) -> None:
    if value is None:
        monkeypatch.delenv("HUB_AGENT_TOKEN")
    else:
        monkeypatch.setenv("HUB_AGENT_TOKEN", value)
    for headers in ({}, bearer(""), bearer(TOKEN)):
        r = client.post("/api/status/report", json=report(), headers=headers)
        assert r.status_code == 503


def test_token_is_compared_with_compare_digest(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple[bytes, bytes]] = []

    def deny(a: bytes, b: bytes) -> bool:
        calls.append((a, b))
        return False

    monkeypatch.setattr("homehub_status.auth.hmac.compare_digest", deny)
    r = client.post("/api/status/report", json=report(), headers=bearer())
    assert r.status_code == 401
    assert calls == [(TOKEN.encode(), TOKEN.encode())]


def test_token_is_not_logged_or_echoed(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level("DEBUG"):
        bad = client.post("/api/status/report", json=report(), headers=bearer("guess-123"))
        good = client.post("/api/status/report", json=report(), headers=bearer())
    assert (bad.status_code, good.status_code) == (401, 204)
    seen = bad.text + good.text + caplog.text
    assert "guess-123" not in seen
    assert TOKEN not in seen


def test_get_needs_the_hub_login(client: TestClient) -> None:
    assert client.get("/api/status").status_code == 401
    assert client.get("/api/status", headers=bearer()).status_code == 401
    client.cookies.set("hub_session", "forged")
    assert client.get("/api/status").status_code == 401
