"""The bot's weekly Maxima prices: off by default; on, a few pages a
cycle, one request a second, nothing open while Barbora answers; a block ends the week; two bad
weeks in a row are told to the owner once. Made-up pages on ``httpx.MockTransport``, a fake clock,
the socket guard on.
"""

import json
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from homehub_fitness.bot.handlers import prices
from homehub_fitness.catalog.loader import default_catalog
from homehub_fitness.catalog.model import Catalog
from homehub_fitness.importers.barbora import pinned
from homehub_fitness.models import PriceRow
from homehub_fitness.outbound.barbora import BarboraSource
from homehub_fitness.services import group
from tests.bot.fake import OWNER_TG, FakeClock, Harness, make_harness, setup_owner
from tests.bot.test_review import _db_path, _write_lock_free
from tests.conftest import NETWORK_CALLS
from tests.helpers import linked_catalog

MONDAY = datetime(2026, 11, 30, 7, 30)  # naive UTC: 09:30 in Vilnius, ISO week 2026-W49
PAGES = 127
CYCLES = -(-PAGES // prices.BATCH)
Rule = Callable[[int, httpx.Request], httpx.Response | None]


def page(price: float, unit_price: float, unit: str) -> str:
    blob = {"product": {"price": price, "promotion": None,
                        "comparativeUnit": {"type": unit, "price": unit_price}}}  # fmt: skip
    return f"<script>window.S = {json.dumps(blob)};</script>"


class Barbora:
    """The made-up shop: each pinned page priced as the test catalog's link, unless ``rule``
    answers first. Records each request's time on the fake clock and whether the Hub could
    write at that moment."""

    def __init__(self, h: Harness, rule: Rule | None = None) -> None:
        self.h = h
        self.rule = rule
        self.at: list[float] = []
        self.requests: list[httpx.URL] = []
        self.write_free: list[bool] = []
        catalog = h.runner.runtime.catalog
        self.links = {x.url: x for i in catalog.ingredients.values() for x in i.links}
        self.path = _db_path(h)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.at.append(self.h.clock.monotonic())
        self.requests.append(request.url)
        self.write_free.append(_write_lock_free(self.path))
        self.h.clock.advance(0.2)
        answer = self.rule(len(self.at), request) if self.rule else None
        if answer is not None:
            return answer
        link = self.links[str(request.url)]
        assert link.price is not None and link.unit_price is not None
        unit = {"pc": "vnt"}.get(link.unit or "", link.unit or "")
        return httpx.Response(200, text=page(link.price, link.unit_price, unit))


def harness(
    factory: sessionmaker[Session], rule: Rule | None = None, mode: str = "on",
    at: datetime = MONDAY, catalog: Catalog | None = None,
) -> tuple[Harness, Barbora]:  # fmt: skip
    h = make_harness(factory, FakeClock(at))
    rt = h.runner.runtime
    h.runner.bot.runtime = replace(
        rt, catalog=catalog or linked_catalog(), config=replace(rt.config, price_import=mode)
    )
    shop = Barbora(h, rule)

    def make(
        catalog: Catalog, *, sleep: Callable[[float], None], monotonic: Callable[[], float]
    ) -> BarboraSource:
        return BarboraSource(catalog, httpx.MockTransport(shop), sleep=sleep, monotonic=monotonic)

    h.runner.prices_factory = make
    return h, shop


def saved(h: Harness) -> int:
    with h.factory() as db:
        return int(db.scalar(select(func.count()).select_from(PriceRow)) or 0)


def state(h: Harness) -> dict[str, object]:
    with h.factory() as db:
        return prices.load_state(db)


def outbound(h: Harness) -> dict[str, object]:
    with h.factory() as db:
        row = group.get_state(db, "outbound")
        assert row is not None and isinstance(row.value, dict)
        return dict(row.value["prices"])


def run_week(h: Harness, cycles: int = CYCLES + 2) -> None:
    for _ in range(cycles):
        h.step()
        h.clock.advance(0.05)


@pytest.fixture(autouse=True)
def _offline() -> None:
    assert NETWORK_CALLS == []


def test_off_by_default_nothing_is_fetched(factory: sessionmaker[Session]) -> None:
    h, shop = harness(factory, mode="off")
    assert h.runner.runtime.config.price_import == "off"
    h.runner.prices_factory = lambda *a, **k: pytest.fail("made a fetcher while off")
    run_week(h, 3)
    assert shop.at == [] and saved(h) == 0 and state(h) == {}
    assert outbound(h) == {"mode": "off"}


def test_a_catalog_without_pages_closes_the_week_and_asks_for_nothing(
    factory: sessionmaker[Session],
) -> None:
    h, shop = harness(factory, catalog=default_catalog())  # the shipped one has no shop links
    run_week(h, 3)
    assert shop.at == [] and saved(h) == 0
    s = state(h)
    assert (s["done"], s["state"], s["pages"], s["bad_weeks"]) == (True, "ok", 0, 0)
    assert h.tg.texts(OWNER_TG) == []


def test_a_week_in_batches_one_request_a_second_and_nothing_open_meanwhile(
    factory: sessionmaker[Session],
) -> None:
    h, shop = harness(factory)
    h.step()
    assert len(shop.at) == prices.BATCH and saved(h) == prices.BATCH  # saved after each batch
    assert state(h)["state"] == "running" and state(h)["next"] == prices.BATCH
    run_week(h)
    assert len(shop.at) == PAGES == len(pinned(h.runner.runtime.catalog)[0])
    gaps = [b - a for a, b in zip(shop.at, shop.at[1:], strict=False)]
    assert min(gaps) >= 1.0 - 1e-9  # one a second, across batches too
    assert all(shop.write_free)  # the Hub could write whenever Barbora was asked
    assert saved(h) == PAGES
    s = state(h)
    assert (s["done"], s["state"], s["priced"], s["missed"], s["pages"]) == (
        True, "ok", PAGES, 0, PAGES
    )  # fmt: skip
    assert (s["week"], s["last_run_on"], s["bad_weeks"]) == ("2026-W49", "2026-11-30", 0)
    assert outbound(h) == {
        "mode": "on", "state": "ok", "last_run_on": "2026-11-30", "priced": PAGES, "pages": PAGES
    }  # fmt: skip
    run_week(h, 3)
    assert len(shop.at) == PAGES  # once a week
    h.clock.advance(7 * 24 * 3600)
    run_week(h)
    assert len(shop.at) == 2 * PAGES and saved(h) == 2 * PAGES  # a new day: new rows
    assert h.tg.texts(OWNER_TG) == []


def test_it_waits_for_monday_8_and_a_missed_monday_runs_later_that_week(
    factory: sessionmaker[Session],
) -> None:
    h, shop = harness(factory, at=datetime(2026, 11, 30, 5, 30))  # 07:30 in Vilnius
    run_week(h, 2)
    assert shop.at == []
    h.clock.advance(1800)  # 08:00 in Vilnius
    h.step()
    assert len(shop.at) == prices.BATCH
    late, late_shop = harness(factory, at=datetime(2026, 12, 2, 18, 0))  # down until Wednesday
    late.step()
    assert len(late_shop.at) == prices.BATCH and state(late)["week"] == "2026-W49"


def test_a_block_ends_the_week_and_keeps_what_came_before(factory: sessionmaker[Session]) -> None:
    def rule(n: int, request: httpx.Request) -> httpx.Response | None:
        return httpx.Response(429) if n == 7 else None

    h, shop = harness(factory, rule)
    run_week(h)
    assert len(shop.at) == 7 and saved(h) == 6
    s = state(h)
    assert (s["done"], s["state"], s["stopped"], s["bad_weeks"]) == (True, "blocked", "429", 1)
    assert h.tg.texts(OWNER_TG) == []  # one bad week is not told


def test_two_bad_weeks_in_a_row_are_told_to_the_owner_once(
    factory: sessionmaker[Session],
) -> None:
    bad = {"on": True}

    def rule(n: int, request: httpx.Request) -> httpx.Response | None:
        if bad["on"]:
            return httpx.Response(200, text="<html>no product</html>")  # 3 in a row: stop
        return None

    h, shop = harness(factory, rule)
    setup_owner(h)
    week = 7 * 24 * 3600
    run_week(h)
    assert (state(h)["state"], state(h)["stopped"], state(h)["bad_weeks"]) == (
        "blocked",
        "failures",
        1,
    )
    h.clock.advance(week)
    run_week(h)
    assert state(h)["bad_weeks"] == 2
    told = [t for t in h.tg.texts(OWNER_TG) if t.startswith("Maxima prices")]
    assert len(told) == 1 and "two weeks in a row" in told[0]
    assert "HUB_FITNESS_PRICE_IMPORT=off" in told[0]
    h.clock.advance(week)
    run_week(h)
    assert state(h)["bad_weeks"] == 3
    assert len([t for t in h.tg.texts(OWNER_TG) if t.startswith("Maxima prices")]) == 1
    bad["on"] = False
    h.clock.advance(week)
    run_week(h)
    assert (state(h)["state"], state(h)["bad_weeks"], state(h)["told"]) == ("ok", 0, False)
    assert len(shop.at) == 3 * 3 + PAGES


def test_few_prices_is_a_bad_week_too(factory: sessionmaker[Session]) -> None:
    def rule(n: int, request: httpx.Request) -> httpx.Response | None:
        if n % 2:  # every other page prices another unit: skipped, not a failure
            return httpx.Response(200, text=page(1.0, 1.0, "pack"))
        return None

    h, _ = harness(factory, rule)
    run_week(h)
    s = state(h)
    assert (s["state"], s["stopped"], s["priced"], s["missed"]) == ("few", None, 63, 64)
    assert s["bad_weeks"] == 1 and saved(h) == 63


def test_a_restart_goes_on_where_the_week_stopped(factory: sessionmaker[Session]) -> None:
    h, shop = harness(factory)
    h.step(2)
    assert len(shop.at) == 2 * prices.BATCH
    h.runner.memory.clear()  # a new process remembers nothing; the state row is in the database
    h.clock.advance(60)
    h.step()
    assert len(shop.at) == 3 * prices.BATCH and state(h)["next"] == 3 * prices.BATCH
    asked = [str(r) for r in shop.requests]
    assert len(set(asked)) == len(asked)  # no page asked twice
