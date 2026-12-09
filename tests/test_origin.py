"""Writes from another site's page are refused, on core and module routes alike.

The TestClient's ``Host`` is ``testserver`` and it sends no ``Origin``, so every other test runs as
before. Here the headers are set by hand.
"""

import logging
import re
from importlib.metadata import EntryPoint
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx import Response
from pydantic import ValidationError

from homehub.core.config import Settings
from homehub.core.origin import foreign_origin
from tests.test_family_api_support import GROUP, NEW_PASSWORD, PASSWORD, Hub

SAME = {"Origin": "http://testserver"}
EVIL = {"Origin": "https://evil.example"}
REFUSED = {"detail": "Cross-site request refused"}
LAYOUT = "/api/home/layout"
WIDGETS = {"widgets": [{"id": "budget:budget-summary"}]}

FAKE = EntryPoint("fake", "tests.fake_module:register_open", GROUP)
SPACEY = EntryPoint("spacey", "tests.fake_module:register_spaces", GROUP)


def is_refused(r: Response) -> bool:
    return r.status_code == 403 and r.json() == REFUSED


@pytest.fixture
def hub(tmp_path: Path) -> Hub:
    return Hub(tmp_path, eps=[FAKE, SPACEY])


def login_body(username: str = "kira", password: str = PASSWORD) -> dict[str, str]:
    return {"username": username, "password": password}


# --- the rule ---------------------------------------------------------------------------------

HUB = "hub.example.com"


@pytest.mark.parametrize(
    ("method", "origin", "referer", "host", "allowed", "want"),
    [
        ("POST", None, None, HUB, (), None),  # curl, agents, Playwright's request API
        ("POST", " ", "", HUB, (), None),  # a blank header counts as absent
        ("POST", f"https://{HUB}", None, HUB, (), None),
        ("POST", "https://HUB.Example.com", None, "Hub.EXAMPLE.com", (), None),
        ("POST", "https://evil.example", None, HUB, (), "https://evil.example"),
        ("POST", None, "https://evil.example/p?token=x", HUB, (), "https://evil.example"),
        ("POST", None, f"https://{HUB}/budget?q=1", HUB, (), None),
        ("POST", "null", f"https://{HUB}/", HUB, (), "null"),  # Origin wins over a good Referer
        ("POST", "https://evil.example", f"https://{HUB}/", HUB, (), "https://evil.example"),
        ("POST", f"https://{HUB}", "https://evil.example/", HUB, (), None),
        # Ports are compared as written: browsers drop the default port from both headers.
        ("POST", f"https://{HUB}:8443", None, HUB, (), f"https://{HUB}:8443"),
        ("POST", f"https://{HUB}", None, f"{HUB}:443", (), f"https://{HUB}"),
        ("POST", "http://127.0.0.1:8111", None, "127.0.0.1:8111", (), None),
        ("POST", f"https://{HUB}", None, "127.0.0.1:8110", (f"https://{HUB}",), None),
        ("POST", f"http://{HUB}", None, "127.0.0.1:8110", (f"https://{HUB}",), f"http://{HUB}"),
        ("POST", "https://u:pw@evil.example", None, HUB, (), "https://evil.example"),
        ("POST", f"https://{HUB}@evil.example", None, HUB, (), "https://evil.example"),
        ("POST", "file://", None, "", (), "file://"),  # no host on either side is no match
        ("POST", "https://evil.example", None, None, (), "https://evil.example"),
        ("POST", "garbage", None, HUB, (), "?"),
        ("POST", "http://[::1", None, HUB, (), "?"),
        ("GET", "https://evil.example", None, HUB, (), None),
        ("HEAD", "https://evil.example", None, HUB, (), None),
        ("OPTIONS", "null", None, HUB, (), None),
        ("PUT", "https://evil.example", None, HUB, (), "https://evil.example"),
        ("PATCH", "https://evil.example", None, HUB, (), "https://evil.example"),
        ("DELETE", "https://evil.example", None, HUB, (), "https://evil.example"),
        ("PROPFIND", "https://evil.example", None, HUB, (), "https://evil.example"),
    ],
)
def test_foreign_origin_rule(
    method: str,
    origin: str | None,
    referer: str | None,
    host: str | None,
    allowed: tuple[str, ...],
    want: str | None,
) -> None:
    assert foreign_origin(method, origin, referer, host, allowed) == want


def test_allowed_origins_setting_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    assert Settings(_env_file=None).allowed_origins == []
    monkeypatch.setenv("HUB_ALLOWED_ORIGINS", " https://Hub.Example.com/ ,http://10.0.0.5:8110,")
    assert Settings(_env_file=None).allowed_origins == [
        "https://hub.example.com",
        "http://10.0.0.5:8110",
    ]


@pytest.mark.parametrize(
    "bad",
    [
        "hub.example.com",
        "hub.example.com:8443",
        "https://hub.example.com/app",
        "https://hub.example.com?x=1",
        "https://user@hub.example.com",
        "ftp://hub.example.com",
        "https://",
        "null",
    ],
)
def test_a_bad_allowed_origin_stops_the_start(bad: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HUB_ALLOWED_ORIGINS", bad)
    with pytest.raises(ValidationError, match="not an origin like"):
        Settings(_env_file=None)


# --- core and module routes -------------------------------------------------------------------


def test_same_site_writes_pass(hub: Hub) -> None:
    c = hub.anon()
    assert c.post("/api/auth/login", json=login_body(), headers=SAME).status_code == 200
    assert c.put(LAYOUT, json=WIDGETS, headers=SAME).status_code == 200
    r = c.post("/api/fake/amount", json={"amount": 3.5}, headers=SAME)
    assert (r.status_code, r.json()) == (200, {"amount": 3.5})
    referer = {"Referer": "http://testserver/home?x=1"}
    assert c.put(LAYOUT, json={"widgets": []}, headers=referer).status_code == 200


def test_foreign_origin_is_refused_on_login_layout_and_module(hub: Hub) -> None:
    anon = hub.anon()
    r = anon.post("/api/auth/login", json=login_body(), headers=EVIL)
    assert is_refused(r)
    assert "set-cookie" not in r.headers
    assert anon.get("/api/auth/me").status_code == 401

    kira = hub.login("kira")
    assert kira.put(LAYOUT, json=WIDGETS).status_code == 200
    assert is_refused(kira.put(LAYOUT, json={"widgets": []}, headers=EVIL))
    assert kira.get(LAYOUT).json() == WIDGETS
    assert is_refused(kira.post("/api/fake/amount", json={"amount": 1}, headers=EVIL))
    assert is_refused(kira.post("/api/fake/echo", json={"a": "b"}, headers=EVIL))


def test_no_origin_and_no_referer_works_as_before(hub: Hub) -> None:
    kira = hub.login("kira")  # the helper logs in without either header
    assert kira.put(LAYOUT, json=WIDGETS).status_code == 200
    assert kira.post("/api/fake/amount", json={"amount": 0}).status_code == 200


def test_foreign_referer_alone_is_refused(hub: Hub) -> None:
    kira = hub.login("kira")
    referer = {"Referer": "https://evil.example/page?token=abc"}
    assert is_refused(kira.put(LAYOUT, json=WIDGETS, headers=referer))
    assert is_refused(hub.anon().post("/api/auth/login", json=login_body(), headers=referer))


def test_origin_null_is_refused(hub: Hub) -> None:
    null = {"Origin": "null"}
    assert is_refused(hub.anon().post("/api/auth/login", json=login_body(), headers=null))
    assert is_refused(hub.login("kira").put(LAYOUT, json=WIDGETS, headers=null))


def test_another_port_is_another_site(hub: Hub) -> None:
    kira = hub.login("kira")
    assert is_refused(kira.put(LAYOUT, json=WIDGETS, headers={"Origin": "http://testserver:8080"}))
    e2e = {"Host": "127.0.0.1:8111", "Origin": "http://127.0.0.1:8111"}
    assert kira.put(LAYOUT, json=WIDGETS, headers=e2e).status_code == 200


def test_an_allowed_origin_may_write(tmp_path: Path) -> None:
    hub = Hub(tmp_path, eps=[FAKE], allowed_origins=["https://Hub.Example.com/"])
    proxied = {"Origin": "https://hub.example.com", "Host": "127.0.0.1:8110"}
    c = hub.anon()
    assert c.post("/api/auth/login", json=login_body(), headers=proxied).status_code == 200
    assert c.put(LAYOUT, json=WIDGETS, headers=proxied).status_code == 200
    assert c.post("/api/fake/amount", json={"amount": 2}, headers=proxied).status_code == 200
    assert is_refused(c.put(LAYOUT, json=WIDGETS, headers=EVIL))
    other_scheme = {"Origin": "http://hub.example.com", "Host": "127.0.0.1:8110"}
    assert is_refused(c.put(LAYOUT, json=WIDGETS, headers=other_scheme))


def test_reads_pass_with_a_foreign_origin(hub: Hub) -> None:
    kira = hub.login("kira")
    for path in ("/api/auth/me", LAYOUT, "/api/fake/ping", "/api/spaces", "/api/health"):
        assert kira.get(path, headers=EVIL).status_code == 200, path
    assert kira.head("/api/health", headers=EVIL).status_code != 403
    assert not is_refused(kira.options(LAYOUT, headers=EVIL))


def test_the_check_runs_before_the_module_gate(tmp_path: Path) -> None:
    """A foreign write is refused before the gate looks the cookie up."""
    hub = Hub(tmp_path, eps=[EntryPoint("fake", "tests.fake_module:register_grant", GROUP)])
    hub.add_user("ana")
    ana = hub.login("ana")
    r = ana.post("/api/fake/echo", json={"a": "b"}, headers=SAME)
    assert (r.status_code, r.json()) == (403, {"detail": "module_forbidden"})
    assert is_refused(ana.post("/api/fake/echo", json={"a": "b"}, headers=EVIL))


def test_one_warning_line_without_cookie_query_body_or_link_token(
    hub: Hub, caplog: pytest.LogCaptureFixture
) -> None:
    kira = hub.login("kira")
    cookie = kira.cookies.get("hh_session")
    assert cookie
    token = kira.post("/api/household/invites").json()["token"]
    caplog.clear()
    with caplog.at_level(logging.INFO, logger="homehub.core.origin"):
        r = kira.put(f"{LAYOUT}?secret=query-value", json=WIDGETS, headers=EVIL)
        assert is_refused(r)
        body = {"username": "mallory", "password": "body-secret-password"}
        r = hub.anon().post(f"/api/auth/invites/{token}/accept", json=body, headers=EVIL)
        assert is_refused(r)
    lines = [rec for rec in caplog.records if rec.name == "homehub.core.origin"]
    assert [rec.levelno for rec in lines] == [logging.WARNING, logging.WARNING]
    first, second = (rec.getMessage() for rec in lines)
    assert first == (
        "cross-site request refused: origin 'https://evil.example', host 'testserver', "
        "PUT '/api/home/layout'"
    )
    assert second.endswith("POST '/api/auth/invites/***/accept'")
    for text in (first, second):
        for secret in (cookie, token, "query-value", "body-secret", "mallory", "budget-summary"):
            assert secret not in text


# --- the family routes (people, spaces, links, passwords) -------------------------------------


def core_writes(app: FastAPI) -> list[tuple[str, str]]:
    """Every non-read ``(METHOD, path template)`` the app serves, minus the two fake modules."""
    return [
        (method.upper(), path)
        for path, item in app.openapi()["paths"].items()
        if not path.startswith(("/api/fake/", "/api/spacey/"))
        for method in item
        if method in {"post", "put", "patch", "delete"}
    ]


def fills(template: str, path: str) -> bool:
    """True when ``path`` is ``template`` with every ``{name}`` filled by one path segment."""
    pattern = re.sub(r"\\\{[^}]+\\\}", "[^/]+", re.escape(template))
    return re.fullmatch(pattern, path) is not None


def test_every_family_write_refuses_a_foreign_origin(
    hub: Hub, caplog: pytest.LogCaptureFixture
) -> None:
    """Each write is sent first from a foreign page (refused, nothing changes), then from the
    Hub's own page, in an order where every one of them must succeed: had a refused request done
    anything (accepted, used a link, changed a password), the second pass would fail."""
    ana_id = hub.add_user("ana")
    bob_id = hub.add_user("bob")
    kira, ana, bob, anon = hub.login("kira"), hub.login("ana"), hub.login("bob"), hub.anon()
    home = kira.post("/api/spaces", json={"name": "Home", "member_ids": [ana_id]}).json()["id"]
    trip = kira.post("/api/spaces", json={"name": "Trip", "member_ids": [bob_id]}).json()["id"]
    join = kira.post("/api/household/invites").json()["token"]
    spare = kira.post("/api/household/invites").json()["id"]
    reset = kira.post(f"/api/household/people/{bob_id}/reset-link").json()["token"]

    writes: list[tuple[TestClient, str, str, object, int]] = [
        (ana, "POST", f"/api/spaces/{home}/accept", None, 200),
        (bob, "POST", f"/api/spaces/{trip}/decline", None, 204),
        (kira, "PATCH", f"/api/spaces/{home}", {"name": "Casa"}, 200),
        (kira, "POST", f"/api/spaces/{home}/members", {"user_id": bob_id}, 201),
        (kira, "PATCH", f"/api/spaces/{home}/members/{ana_id}", {"role": "viewer"}, 200),
        (kira, "DELETE", f"/api/spaces/{home}/members/{bob_id}", None, 204),
        (kira, "POST", "/api/spaces", {"name": "Trip 2"}, 201),
        (kira, "DELETE", f"/api/spaces/{home}", None, 204),
        (kira, "POST", "/api/household/invites", None, 201),
        (kira, "DELETE", f"/api/household/invites/{spare}", None, 204),
        (kira, "PATCH", f"/api/household/people/{ana_id}", {"display_name": "Ana"}, 200),
        (kira, "PUT", f"/api/household/people/{ana_id}/modules", {"modules": []}, 200),
        (kira, "POST", f"/api/household/people/{ana_id}/reset-link", None, 201),
        (kira, "PUT", LAYOUT, WIDGETS, 200),
        (ana, "PATCH", "/api/auth/profile", {"display_name": "Ana B"}, 200),
        (
            ana,
            "POST",
            "/api/auth/password",
            {"current_password": PASSWORD, "new_password": NEW_PASSWORD},
            204,
        ),
        (
            anon,
            "POST",
            f"/api/auth/invites/{join}/accept",
            {"username": "cleo", "password": NEW_PASSWORD},
            201,
        ),
        (anon, "POST", f"/api/auth/invites/{reset}/accept", {"password": NEW_PASSWORD}, 200),
        (ana, "POST", "/api/auth/logout", None, 204),
    ]

    # A new core write route must join the list (login has its own test above).
    sent = [(method, path) for _, method, path, _, _ in writes] + [("POST", "/api/auth/login")]
    core = core_writes(hub.app)
    assert ("PUT", LAYOUT) in core  # the schema was read
    missing = [f"{m} {t}" for m, t in core if not any(m == sm and fills(t, sp) for sm, sp in sent)]
    assert missing == []

    mark = hub.last_audit_id()
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="homehub.core.origin"):
        for client, method, path, body, _ in writes:
            r = client.request(method, path, json=body, headers=EVIL)
            assert is_refused(r), (method, path, r.status_code, r.text)
    assert hub.actions_since(mark) == []
    assert len([rec for rec in caplog.records if rec.name == "homehub.core.origin"]) == len(writes)
    assert ana.get("/api/auth/me").status_code == 200  # the refused logout ended nothing

    for client, method, path, body, status in writes:
        r = client.request(method, path, json=body, headers=SAME)
        assert r.status_code == status, (method, path, r.status_code, r.text)
    assert "person_joined" in hub.actions_since(mark)
    assert ana.get("/api/auth/me").status_code == 401  # this time the logout counted


def test_x_hub_space_writes_are_checked_before_the_space(hub: Hub) -> None:
    """``X-Hub-Space`` picks the space of a ``shared`` module; a foreign page gets the same
    refusal whatever space it names, so it cannot even probe which spaces exist."""
    ana_id = hub.add_user("ana")
    kira, ana = hub.login("kira"), hub.login("ana")
    home = kira.post("/api/spaces", json={"name": "Home", "member_ids": [ana_id]}).json()["id"]
    assert ana.post(f"/api/spaces/{home}/accept").status_code == 200
    solo = kira.post("/api/spaces", json={"name": "Kira only"}).json()["id"]

    def write(space: int, origin: dict[str, str]) -> Response:
        r: Response = ana.post("/api/spacey/where", headers={"X-Hub-Space": str(space)} | origin)
        return r

    r = write(home, SAME)
    assert (r.status_code, r.json()["space_id"], r.json()["can_write"]) == (200, home, True)
    assert write(home, {}).status_code == 200
    assert is_refused(write(home, EVIL))
    assert is_refused(write(home, {"Origin": "null"}))
    assert is_refused(write(home, {"Referer": "https://evil.example/x"}))
    # A space Ana is not in: her own page gets the scope's answer, a foreign page the refusal.
    own = write(solo, SAME)
    assert own.status_code == 404 and not is_refused(own)
    assert is_refused(write(solo, EVIL))
    assert is_refused(write(999_999, EVIL))
    # Reading with the header from a foreign page is a GET: allowed, as every read.
    r = ana.get("/api/spacey/where", headers={"X-Hub-Space": str(home)} | EVIL)
    assert (r.status_code, r.json()["space_id"]) == (200, home)
