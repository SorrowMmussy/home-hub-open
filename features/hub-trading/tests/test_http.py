"""The polite client: User-Agent, robots.txt, per-host rate limit (fake clock), retries,
backoff, ETag / If-Modified-Since and body caps. No network: httpx.MockTransport."""

from datetime import datetime, timedelta

import httpx
import pytest

from homehub_trading import http
from homehub_trading.http import USER_AGENT, CacheEntry, FetchError, RobotsDenied
from tests.helpers import FakeClock, Web

A = "https://a.example"
B = "https://b.example"


def test_user_agent_is_honest_and_has_no_personal_data() -> None:
    web = Web()
    web.add(f"{A}/feed", "ok")
    web.client().get(f"{A}/feed")
    assert {r.headers["User-Agent"] for r in web.requests} == {"HomeHub-Spider/0.1"}
    assert USER_AGENT == "HomeHub-Spider/0.1"


def test_robots_disallow_is_honoured_and_cached() -> None:
    web = Web()
    web.add(f"{A}/robots.txt", "User-agent: *\nDisallow: /private\n")
    web.add(f"{A}/public", "ok")
    client = web.client()
    assert client.get(f"{A}/public").body == b"ok"
    with pytest.raises(RobotsDenied):
        client.get(f"{A}/private/x")
    client.get(f"{A}/public")
    assert web.urls().count(f"{A}/robots.txt") == 1
    assert f"{A}/private/x" not in web.urls()


def test_robots_rules_for_other_bots_do_not_apply_but_star_does() -> None:
    web = Web()
    web.add(f"{A}/robots.txt", "User-agent: usasearch\nAllow: /\n\nUser-agent: *\nDisallow: /\n")
    with pytest.raises(RobotsDenied):
        web.client().get(f"{A}/TA_WS/securities/upcoming")
    web2 = Web()
    web2.add(f"{B}/robots.txt", "User-agent: HomeHub-Spider\nDisallow: /\n\nUser-agent: *\n")
    with pytest.raises(RobotsDenied):
        web2.client().get(f"{B}/feed")


def test_robots_ignore_hosts_is_an_explicit_owner_override() -> None:
    web = Web()
    web.add(f"{A}/robots.txt", "User-agent: *\nDisallow: /\n")
    web.add(f"{A}/feed", "ok")
    assert web.client(robots_ignore_hosts=["A.example"]).get(f"{A}/feed").body == b"ok"
    assert f"{A}/robots.txt" not in web.urls()


@pytest.mark.parametrize(("status", "allowed"), [(404, True), (403, True), (500, False)])
def test_robots_status_rules_rfc9309(status: int, allowed: bool) -> None:
    web = Web()
    web.add(f"{A}/robots.txt", "", status=status)
    web.add(f"{A}/feed", "ok")
    client = web.client()
    if allowed:
        assert client.get(f"{A}/feed").body == b"ok"
    else:
        with pytest.raises(RobotsDenied):
            client.get(f"{A}/feed")


def test_robots_unreachable_means_stay_away() -> None:
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    web = Web()
    web.routes[f"{A}/robots.txt"] = boom
    with pytest.raises(RobotsDenied):
        web.client().get(f"{A}/feed")


def test_robots_cache_expires_after_a_day() -> None:
    web = Web()
    web.add(f"{A}/robots.txt", "User-agent: *\nDisallow:\n")
    web.add(f"{A}/feed", "ok")
    now = datetime(2026, 11, 24, 12)
    first = web.client(now=now)
    first.get(f"{A}/feed")
    cache = first.cache
    fresh = web.client(now=now + timedelta(hours=23))
    fresh.cache = cache
    fresh.get(f"{A}/feed")
    assert web.urls().count(f"{A}/robots.txt") == 1
    stale = web.client(now=now + timedelta(hours=25))
    stale.cache = cache
    stale.get(f"{A}/feed")
    assert web.urls().count(f"{A}/robots.txt") == 2


def test_rate_limit_per_host_with_fake_clock() -> None:
    web = Web()
    for path in ("1", "2", "3"):
        web.add(f"{A}/{path}", "ok")
        web.add(f"{B}/{path}", "ok")
    clock = FakeClock()
    client = web.client(clock=clock)
    client.get(f"{A}/1")  # robots + page: one 2 s wait between them
    client.get(f"{B}/1")  # another host: robots right away, then 2 s
    client.get(f"{A}/2")  # A was last used 2 s ago -> no wait
    client.get(f"{A}/3")
    assert clock.sleeps == [2.0, 2.0, 2.0]
    assert client.requests == 6


def test_per_host_interval_override_and_crawl_delay() -> None:
    web = Web()
    web.add(f"{A}/robots.txt", "User-agent: *\nCrawl-delay: 5\n")
    web.add(f"{A}/x", "ok")
    web.add(f"{B}/x", "ok")
    clock = FakeClock()
    client = web.client(clock=clock, host_intervals={"b.example": 6.0})
    client.get(f"{A}/x")
    client.get(f"{B}/x")
    assert clock.sleeps == [5.0, 6.0]


def test_retries_with_backoff_then_success() -> None:
    answers = iter([httpx.Response(503), httpx.Response(429, headers={"Retry-After": "7"})])

    def flaky(request: httpx.Request) -> httpx.Response:
        return next(answers, httpx.Response(200, content=b"finally"))

    web = Web()
    web.routes[f"{A}/feed"] = flaky
    clock = FakeClock()
    client = web.client(clock=clock)
    assert client.get(f"{A}/feed").body == b"finally"
    # robots->page wait 2, backoff 2, (then host wait already satisfied), Retry-After 7
    assert clock.sleeps == [2.0, 2.0, 7.0]


def test_gives_up_after_retries() -> None:
    web = Web()
    web.add(f"{A}/feed", status=502)
    clock = FakeClock()
    with pytest.raises(FetchError, match="HTTP 502"):
        web.client(clock=clock, retries=2).get(f"{A}/feed")
    assert web.urls().count(f"{A}/feed") == 3


def test_timeouts_and_network_errors_are_fetch_errors() -> None:
    def slow(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    web = Web()
    web.routes[f"{A}/feed"] = slow
    with pytest.raises(FetchError, match=r"timeout talking to a\.example"):
        web.client(retries=1).get(f"{A}/feed")
    assert web.urls().count(f"{A}/feed") == 2


def test_client_errors_are_not_retried() -> None:
    web = Web()
    web.add(f"{A}/feed", status=403)
    with pytest.raises(FetchError, match=r"HTTP 403 from a\.example"):
        web.client().get(f"{A}/feed")
    assert web.urls().count(f"{A}/feed") == 1


def test_etag_and_last_modified_round_trip() -> None:
    def server(request: httpx.Request) -> httpx.Response:
        if request.headers.get("If-None-Match") == '"v1"':
            return httpx.Response(304)
        return httpx.Response(
            200, content=b"<rss/>", headers={"ETag": '"v1"', "Last-Modified": "Tue, 24 Nov"}
        )

    web = Web()
    web.routes[f"{A}/feed"] = server
    client = web.client()
    first = client.get(f"{A}/feed")
    assert first.body == b"<rss/>" and not first.not_modified
    entry = client.cache.get(f"{A}/feed")
    assert entry is not None and entry.etag == '"v1"' and entry.last_modified == "Tue, 24 Nov"
    second = client.get(f"{A}/feed")
    assert second.not_modified and second.body == b""
    sent = web.requests[-1].headers
    assert sent["If-None-Match"] == '"v1"'
    assert sent["If-Modified-Since"] == "Tue, 24 Nov"


def test_unconditional_get_sends_no_validators() -> None:
    web = Web()
    web.add(f"{A}/api", "{}")
    client = web.client()
    client.cache.put(CacheEntry(f"{A}/api", etag='"old"'))
    client.get(f"{A}/api", conditional=False)
    assert "If-None-Match" not in web.requests[-1].headers


def test_body_is_capped(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(http, "MAX_BODY", 10)
    web = Web()
    web.add(f"{A}/big", b"x" * 11)
    with pytest.raises(FetchError, match="larger than"):
        web.client().get(f"{A}/big")
