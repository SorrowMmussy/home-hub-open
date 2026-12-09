"""``GET /api/morning/agent/status``: the one token route. Per person, read-only, counts only."""

from typing import Any

import pytest
import sqlalchemy as sa
from fastapi import FastAPI
from fastapi.testclient import TestClient
from homehub.core.models import User
from homehub.testing import add_user, client_for

from homehub_morning.schemas import AgentStatus
from tests.conftest import API, TOKEN, USERNAME, bearer

STATUS = f"{API}/agent/status"
D = "2026-11-25"
SECRET = "SEEDED-c41f"  # put into every free-text field; must never come back


def _app(client: TestClient) -> FastAPI:
    app = client.app
    assert isinstance(app, FastAPI)
    return app


def _counts(app: FastAPI) -> dict[str, int]:
    engine = app.state.session_factory.kw["bind"]
    tables = ["morning_settings", "morning_day", "morning_item", "morning_mit", "core_spaces"]
    with engine.connect() as conn:
        return {t: conn.execute(sa.text(f"SELECT COUNT(*) FROM {t}")).scalar_one() for t in tables}  # noqa: S608


def _seed(client: TestClient) -> None:
    """A planned, closed day with every text field filled with SECRET, and a nudge time set."""
    assert client.patch(f"{API}/settings", json={"nudge_morning": "07:45"}).status_code == 200
    plan = {
        "highlight": {"title": f"Call {SECRET}"},
        "extras": [{"title": f"Extra {SECRET}"}],
        "when": SECRET,
    }
    saved = client.put(f"{API}/days/{D}/plan", json=plan)
    assert saved.status_code == 200
    one_thing = saved.json()["mits"][0]["id"]
    assert client.patch(f"{API}/mits/{one_thing}", json={"done": True}).status_code == 200
    assert client.post(f"{API}/items", json={"title": f"Inbox {SECRET}"}).status_code == 201


def _close(client: TestClient) -> None:
    closed = client.post(f"{API}/days/{D}/evening", json={"did_it": "yes", "win": SECRET})
    assert closed.status_code == 200


# ------------------------------------------------------------------------------ the token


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
def test_status_without_a_valid_token_is_401(client: TestClient, headers: dict[str, str]) -> None:
    assert client.get(STATUS, headers=headers).status_code == 401
    assert client.get(STATUS, params={"date": D}, headers=headers).status_code == 401


def test_token_is_checked_before_the_query(client: TestClient) -> None:
    assert client.get(STATUS, params={"date": "not-a-date"}).status_code == 401
    assert client.get(STATUS, params={"user": "nobody"}).status_code == 401


def test_session_cookie_is_not_enough(logged_in: TestClient) -> None:
    assert logged_in.get(STATUS).status_code == 401


@pytest.mark.parametrize("value", [None, ""])
def test_unset_or_empty_token_is_503(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, value: str | None
) -> None:
    if value is None:
        monkeypatch.delenv("HUB_AGENT_TOKEN")
    else:
        monkeypatch.setenv("HUB_AGENT_TOKEN", value)
    for headers in ({}, bearer(""), bearer("anything")):
        r = client.get(STATUS, headers=headers)
        assert (r.status_code, r.json()) == (503, {"detail": "agent_not_configured"})


def test_token_is_not_logged_or_echoed(
    logged_in: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    _seed(logged_in)
    with caplog.at_level("DEBUG"):
        denied = logged_in.get(STATUS, headers=bearer("guess-123"))
        allowed = logged_in.get(STATUS, headers=bearer())
    assert denied.status_code == 401
    assert allowed.status_code == 200
    seen = denied.text + allowed.text + caplog.text
    assert "guess-123" not in seen
    assert TOKEN not in seen


def test_the_token_does_not_open_person_routes(client: TestClient) -> None:
    assert client.get(f"{API}/today", headers=bearer()).status_code == 401
    assert client.patch(f"{API}/settings", json={}, headers=bearer()).status_code == 401
    assert client.post(f"{API}/items", json={"title": "x"}, headers=bearer()).status_code == 401


def test_person_routes_need_a_session(client: TestClient) -> None:
    for method, path in [
        ("GET", "/today"),
        ("GET", "/settings"),
        ("GET", "/history"),
        ("PUT", f"/days/{D}/plan"),
        ("POST", f"/days/{D}/evening"),
        ("POST", f"/days/{D}/mits"),
        ("PATCH", "/mits/1"),
        ("POST", "/items"),
        ("PATCH", "/items/1"),
    ]:
        assert client.request(method, API + path, json={}).status_code == 401, path


# ------------------------------------------------------------------------------ per person


def test_without_user_it_is_the_owner(logged_in: TestClient) -> None:
    _seed(logged_in)
    body = logged_in.get(STATUS, params={"date": D}, headers=bearer()).json()
    assert body == {
        "date": D,
        "morning_done": True,
        "evening_done": False,
        "mits_total": 2,
        "mits_done": 1,
        "streak": 1,
        "nudge_morning": "07:45",
        "nudge_evening": None,
        "timezone": "Europe/Vilnius",
        "user": USERNAME,
    }
    named = logged_in.get(STATUS, params={"date": D, "user": USERNAME}, headers=bearer())
    assert named.json() == body


def test_answer_has_counts_and_times_only(logged_in: TestClient) -> None:
    _seed(logged_in)
    _close(logged_in)
    r = logged_in.get(STATUS, headers=bearer())
    assert r.status_code == 200
    assert set(r.json()) == set(AgentStatus.model_fields) | {"user"}
    assert SECRET not in r.text
    assert (r.json()["morning_done"], r.json()["evening_done"]) == (True, True)


def test_the_contract_the_nudge_timer_reads(logged_in: TestClient) -> None:
    """Nudge scripts outside the Hub read these keys; do not rename them."""
    logged_in.patch(f"{API}/settings", json={"nudge_morning": "07:45", "nudge_evening": "21:00"})
    body = logged_in.get(STATUS, params={"date": D}, headers=bearer()).json()
    assert body == {
        "date": D,
        "morning_done": False,
        "evening_done": False,
        "mits_total": 0,
        "mits_done": 0,
        "streak": 0,
        "nudge_morning": "07:45",
        "nudge_evening": "21:00",
        "timezone": "Europe/Vilnius",
        "user": USERNAME,
    }


def test_a_person_with_nudges_off_is_404(client: TestClient) -> None:
    app = _app(client)
    add_user(app, "bob")
    # Never opened Morning: no settings row at all.
    r = client.get(STATUS, params={"user": "bob"}, headers=bearer())
    assert (r.status_code, r.json()) == (404, {"detail": "nudges_off"})
    # Opened it: a new person starts with both nudges off.
    with client_for(app, "bob") as bob:
        settings = bob.get(f"{API}/settings").json()
        assert (settings["nudge_morning"], settings["nudge_evening"]) == (None, None)
        r = bob.get(STATUS, params={"user": "bob"}, headers=bearer())
        assert (r.status_code, r.json()) == (404, {"detail": "nudges_off"})
        # Switched on, then off again.
        bob.patch(f"{API}/settings", json={"nudge_evening": "22:00"})
        r = bob.get(STATUS, params={"user": "bob"}, headers=bearer())
        assert r.status_code == 200
        assert (r.json()["user"], r.json()["nudge_evening"]) == ("bob", "22:00")
        bob.patch(f"{API}/settings", json={"nudge_evening": None})
        assert bob.get(STATUS, params={"user": "bob"}, headers=bearer()).status_code == 404


def test_each_person_gets_their_own_status(logged_in: TestClient) -> None:
    app = _app(logged_in)
    _seed(logged_in)
    add_user(app, "bob")
    with client_for(app, "bob") as bob:
        bob.patch(f"{API}/settings", json={"nudge_morning": "06:00", "timezone": "UTC"})
        body: dict[str, Any] = bob.get(
            STATUS, params={"user": "bob", "date": D}, headers=bearer()
        ).json()
    assert (body["user"], body["mits_total"], body["morning_done"]) == ("bob", 0, False)
    assert (body["nudge_morning"], body["timezone"]) == ("06:00", "UTC")
    owner = logged_in.get(STATUS, params={"date": D}, headers=bearer()).json()
    assert (owner["user"], owner["mits_total"], owner["morning_done"]) == (USERNAME, 2, True)


@pytest.mark.parametrize("username", ["nobody", "x" * 64])
def test_an_unknown_user_is_404(client: TestClient, username: str) -> None:
    r = client.get(STATUS, params={"user": username}, headers=bearer())
    assert (r.status_code, r.json()) == (404, {"detail": "no_such_user"})


def test_an_inactive_user_is_404(client: TestClient) -> None:
    app = _app(client)
    add_user(app, "gone")
    with app.state.session_factory() as db:
        db.execute(sa.update(User).where(User.username == "gone").values(is_active=False))
        db.commit()
    r = client.get(STATUS, params={"user": "gone"}, headers=bearer())
    assert (r.status_code, r.json()) == (404, {"detail": "no_such_user"})


def test_the_route_leaves_no_new_row(logged_in: TestClient) -> None:
    app = _app(logged_in)
    _seed(logged_in)
    add_user(app, "bob")  # has a private space, never opened Morning
    with app.state.session_factory() as db:  # a person without a private space yet
        db.add(User(username="cat", password_hash="x", role="adult"))
        db.commit()
    before = _counts(app)
    for params in ({}, {"date": "2026-12-01"}, {"user": "bob"}, {"user": "cat"}):
        logged_in.get(STATUS, params=params, headers=bearer())
    assert _counts(app) == before


def test_status_defaults_to_today_in_the_persons_time_zone(logged_in: TestClient) -> None:
    # The clock fixture says 2026-11-25 06:30 UTC: the 25th in Vilnius, the 24th in Los Angeles.
    logged_in.patch(f"{API}/settings", json={"nudge_morning": "08:00"})
    assert logged_in.get(STATUS, headers=bearer()).json()["date"] == D
    logged_in.patch(f"{API}/settings", json={"timezone": "America/Los_Angeles"})
    assert logged_in.get(STATUS, headers=bearer()).json()["date"] == "2026-11-24"
