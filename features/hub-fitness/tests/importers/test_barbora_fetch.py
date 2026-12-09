"""The polite fetcher: ``httpx.MockTransport`` and a fake clock; the socket guard
stays on (``tests/conftest.py: no_network``), so a real request would fail the test.

Pages are built here in the made-up fixture shape from the test catalog's made-up
links (``tests/helpers.py: linked_catalog``).
"""

import json
from collections.abc import Callable
from datetime import date

import httpx
import pytest

from homehub_fitness.catalog.model import Catalog
from homehub_fitness.importers import barbora
from homehub_fitness.importers.base import (
    FAILED,
    FEW,
    NO_PRICE,
    OK,
    STOPPED,
    IngredientLinks,
    result_code,
)
from homehub_fitness.outbound.barbora import MAX_BYTES, USER_AGENT, BarboraSource
from tests.conftest import NETWORK_CALLS
from tests.helpers import linked_catalog

TODAY = date(2026, 11, 30)
Handler = Callable[[httpx.Request], httpx.Response]


def product(price: float, unit_price: float, unit: str = "kg", promotion: object = None) -> str:
    blob = {
        "product": {
            "id": "t-1",
            "price": price,
            "promotion": promotion,
            "comparativeUnit": {"type": unit, "price": unit_price},
        }
    }
    return f"<html><body><script>window.__S__ = {json.dumps(blob)};</script></body></html>"


def link_page(c: Catalog, url: str) -> str:
    """The page of a pinned link, priced as the test catalog's link says."""
    for ing in c.ingredients.values():
        for link in ing.links:
            if link.url == url:
                assert link.price is not None and link.unit_price is not None
                unit = {"pc": "vnt"}.get(link.unit or "", link.unit or "")
                return product(link.price, link.unit_price, unit)
    raise AssertionError("not a catalog link")


class Clock:
    def __init__(self) -> None:
        self.mono = 100.0
        self.slept: list[float] = []

    def monotonic(self) -> float:
        return self.mono

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.mono += seconds


class Recorder:
    """The transport: records each request (and when, on the fake clock), answers by a rule."""

    def __init__(self, clock: Clock, answer: Handler, takes: float = 0.25) -> None:
        self.clock = clock
        self.answer = answer
        self.takes = takes
        self.requests: list[httpx.Request] = []
        self.at: list[float] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        self.at.append(self.clock.mono)
        self.clock.mono += self.takes  # the page takes a while to answer
        return self.answer(request)


def source(answer: Handler, takes: float = 0.25) -> tuple[BarboraSource, Recorder, Clock]:
    clock = Clock()
    rec = Recorder(clock, answer, takes)
    src = BarboraSource(
        linked_catalog(), httpx.MockTransport(rec), sleep=clock.sleep, monotonic=clock.monotonic
    )
    return src, rec, clock


def pages(n: int | None = None) -> list[IngredientLinks]:
    return barbora.pinned(linked_catalog())[0][:n]


def ok_page(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, text=link_page(linked_catalog(), str(request.url)))


@pytest.fixture(autouse=True)
def _offline() -> None:
    assert NETWORK_CALLS == []


def test_every_pinned_page_once_one_a_second_and_the_link_prices_pass() -> None:
    src, rec, clock = source(ok_page)
    items = pages()
    run = src.fetch(items, TODAY)
    assert len(items) == 127 and src.requests == 127
    assert [str(r.url) for r in rec.requests] == [p.urls[0] for p in items]
    gaps = [b - a for a, b in zip(rec.at, rec.at[1:], strict=False)]
    assert min(gaps) >= 1.0 - 1e-9  # never two requests within a second
    assert clock.slept and max(clock.slept) <= 0.75 + 1e-9  # the answer's time counts
    assert run.stopped is None and len(run.observations) == 127
    assert {o.verdict for o in run.outcomes} == {OK}
    assert result_code(run, len(items)) == 0
    assert NETWORK_CALLS == []


def test_one_honest_name_no_cookies_no_login_no_redirects() -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        if len(rec.requests) == 2:  # the second page moved
            return httpx.Response(301, headers={"Location": "https://barbora.lt/p/elsewhere"})
        page = link_page(linked_catalog(), str(request.url))
        return httpx.Response(200, text=page, headers={"Set-Cookie": "session=abc; Path=/"})

    src, rec, _ = source(answer)
    run = src.fetch(pages(4), TODAY)
    assert len(rec.requests) == 4  # the moved page's Location is never asked for
    for r in rec.requests:
        assert r.method == "GET" and r.url.query == b""
        assert r.headers["user-agent"] == USER_AGENT
        assert "cookie" not in r.headers and "authorization" not in r.headers
    assert "@" not in USER_AGENT and "http" not in USER_AGENT  # no address of a person
    assert [o.verdict for o in run.outcomes] == [OK, FAILED, OK, OK]
    assert run.outcomes[1].detail == "301"


@pytest.mark.parametrize("status", [403, 429])
def test_a_403_or_429_stops_the_whole_run_without_a_retry(status: int) -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        if len(rec.requests) == 3:
            return httpx.Response(status, headers={"Retry-After": "1"})
        return ok_page(request)

    src, rec, _ = source(answer)
    run = src.fetch(pages(20), TODAY)
    assert len(rec.requests) == 3
    assert run.stopped == str(status) and len(run.outcomes) == 3
    assert (run.outcomes[-1].verdict, run.outcomes[-1].detail) == (FAILED, str(status))
    assert len(run.observations) == 2  # what came before the block stays good
    assert result_code(run, 20) == STOPPED


@pytest.mark.parametrize(
    ("status", "headers", "body"),
    [
        (200, {}, "<html><head><title>Just a moment...</title></head></html>"),
        (503, {"cf-mitigated": "challenge"}, ""),
        (200, {}, "<script>window._cf_chl_opt={};</script><b>cf-chl-widget</b>"),
    ],
)
def test_a_bot_check_page_stops_the_run(status: int, headers: dict[str, str], body: str) -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        if len(rec.requests) == 1:
            return httpx.Response(status, headers=headers, text=body)
        return ok_page(request)

    src, rec, _ = source(answer)
    run = src.fetch(pages(10), TODAY)
    assert len(rec.requests) == 1 and run.stopped == "challenge"
    assert run.observations == []


def test_three_failed_pages_in_a_row_stop_it_and_a_good_one_resets_the_count() -> None:
    script = ["500", "ok", "timeout", "empty", "ok", "502", "timeout", "empty", "ok", "ok"]

    def answer(request: httpx.Request) -> httpx.Response:
        what = script[len(rec.requests) - 1]
        if what == "timeout":
            raise httpx.ReadTimeout("slow", request=request)
        if what == "empty":
            return httpx.Response(200, text="<html><body>no product here</body></html>")
        return ok_page(request) if what == "ok" else httpx.Response(int(what))

    src, rec, _ = source(answer)
    run = src.fetch(pages(10), TODAY)
    assert len(rec.requests) == 8 and run.stopped == "failures" and run.failures == 3
    verdicts = [(o.verdict, o.detail) for o in run.outcomes]
    assert verdicts == [
        (FAILED, "500"), (OK, ""), (FAILED, "no answer"), (NO_PRICE, ""), (OK, ""),
        (FAILED, "502"), (FAILED, "no answer"), (NO_PRICE, ""),
    ]  # fmt: skip


def test_batches_carry_the_failure_count_and_the_gap() -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500)

    src, rec, _ = source(answer, takes=0.0)
    first = src.fetch(pages(2), TODAY)
    assert (first.stopped, first.failures) == (None, 2)
    second = src.fetch(pages(5)[2:], TODAY, failures=first.failures)
    assert (second.stopped, len(second.outcomes)) == ("failures", 1)
    assert rec.at[2] - rec.at[1] >= 1.0 - 1e-9  # a new batch waits for the gap too


def test_a_page_over_the_size_limit_is_not_read_to_its_end() -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"x" * (MAX_BYTES + 1))

    src, _, _ = source(answer)
    run = src.fetch(pages(1), TODAY)
    assert (run.outcomes[0].verdict, run.outcomes[0].detail) == (FAILED, "no answer")


def test_an_address_that_is_not_a_pinned_product_page_is_never_asked_for() -> None:
    src, rec, _ = source(ok_page)
    odd = [
        IngredientLinks("eggs", ("https://evil.example/p/eggs",)),
        IngredientLinks("eggs", ("http://barbora.lt/p/eggs",)),
        IngredientLinks("eggs", ("https://barbora.lt/p/eggs?x=1",)),
        IngredientLinks("eggs", ()),
    ]
    run = src.fetch(odd, TODAY)
    assert rec.requests == [] and run.stopped is None and run.failures == 0
    assert {(o.verdict, o.detail) for o in run.outcomes} == {(FAILED, "address")}


def test_fewer_than_half_priced_is_code_20() -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        n = len(rec.requests)
        if n % 3 == 0:
            return ok_page(request)
        return httpx.Response(200, text=product(1.0, 999.0))  # every catalog range: too far

    src, rec, _ = source(answer)
    run = src.fetch(pages(12), TODAY)
    assert run.stopped is None and len(run.observations) == 4
    assert result_code(run, 12) == FEW
