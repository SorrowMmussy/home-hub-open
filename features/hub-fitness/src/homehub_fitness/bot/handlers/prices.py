"""Maxima prices from Barbora, by the bot itself (a
weekly job). Only with ``HUB_FITNESS_PRICE_IMPORT=on`` (off by default:
it returns at once and nothing is fetched).

A cycle job, once an ISO week from Monday 08:00 module time (a bot that was down then catches up
later that week). It fetches the pinned product pages (``importers.barbora.pinned``, about 130)
a few a cycle at one request a second, so the bot never stops answering for long, through one
:class:`~homehub_fitness.outbound.barbora.BarboraSource` kept between cycles (the gap holds
across batches too). After each batch one short transaction saves the good prices
(``services/prices_import.save``) and the state; nothing is open while Barbora answers. A block
(403, 429, a bot check page, 3 failed pages in a row) ends the week's run: what was saved stays,
and an ingredient without a new price keeps the last one for 14 days, then the estimate.

A week is bad when it stopped early or fewer than half the pages gave a price. The second bad
week in a row sends one line to the fitness owner's private chat; a good week resets
the count, so it is said again only after two more bad ones.

State: ``fitness_bot_state["prices"]`` (the week, how far it got, counts, ``bad_weeks``) and the
``prices`` part of ``fitness_bot_state["outbound"]`` (``{mode, state, last_run_on, priced,
pages}`` for ``GET /agent/outbound``). Log lines hold counts and status numbers only.
"""

import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Protocol
from zoneinfo import ZoneInfo

from homehub_fitness.bot import texts
from homehub_fitness.catalog.model import Catalog
from homehub_fitness.engine.units import iso_week
from homehub_fitness.importers import barbora
from homehub_fitness.importers.base import ImportRun, PriceSource
from homehub_fitness.services import group, members, prices_import

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from homehub_fitness.bot.runner import Runner

WEEKDAY, HOUR = 1, 8  # from Monday 08:00, module time
BATCH = 5  # pages a cycle (about 5 s at one request a second)
TELL_AFTER = 2  # bad weeks in a row before the owner hears of it
STATE = "prices"
SOURCE, PUBLISHED = "prices_source", "prices_pub"  # runner.memory keys
log = logging.getLogger("homehub_fitness.prices")


class Factory(Protocol):
    def __call__(
        self,
        catalog: Catalog,
        *,
        sleep: Callable[[float], None],
        monotonic: Callable[[], float],
    ) -> PriceSource: ...


def load_state(db: "Session") -> dict[str, Any]:
    row = group.get_state(db, STATE)
    return dict(row.value) if row is not None and isinstance(row.value, dict) else {}


def weekly(runner: "Runner") -> None:
    """A cycle job (see the module text)."""
    config = runner.runtime.config
    if config.price_import != "on":
        return
    now = runner.clock.now()
    local = now.replace(tzinfo=UTC).astimezone(ZoneInfo(config.tz))
    if local.isoweekday() == WEEKDAY and local.hour < HOUR:
        return
    week = iso_week(local.date())
    if runner.memory.get(STATE) == week:
        return
    with runner.session() as db:
        before = load_state(db)
        db.rollback()  # reads only: nothing is open while Barbora answers
    if before.get("week") == week and before.get("done"):
        runner.memory[STATE] = week
        _publish(runner, before)
        return
    value = dict(before) if before.get("week") == week else _fresh(before, week)
    pages, _ = barbora.pinned(runner.runtime.catalog)
    start = int(value.get("next") or 0)
    batch = pages[start : start + BATCH]
    source = _source(runner)
    if batch:
        run = source.fetch(batch, local.date(), failures=int(value.get("failures") or 0))
    else:
        run = ImportRun(source.name, ())
    _count(value, run, start, len(pages))
    tell = _close_week(value, local.date().isoformat()) if value["done"] else False
    with runner.session() as db:
        if run.observations:
            prices_import.save(db, source.name, run.observations, now)
        group.put_state(db, STATE, value, now)
        if tell:
            _tell_owner(db, value, now)
        db.commit()
    if value["done"]:
        runner.memory[STATE] = week
        log.info(
            "prices: week %s: %s of %s pages priced, stopped: %s",
            week, value["priced"], value["pages"], value.get("stopped") or "no",
        )  # fmt: skip
    _publish(runner, value)


def _fresh(before: dict[str, Any], week: str) -> dict[str, Any]:
    """A new week: the counts start again; the bad-week count and the last result stay."""
    kept = {k: before[k] for k in ("bad_weeks", "told", "last_run_on") if k in before}
    return kept | {
        "week": week, "next": 0, "failures": 0, "priced": 0, "missed": 0, "pages": 0,
        "stopped": None, "done": False, "state": "running",
    }  # fmt: skip


def _count(value: dict[str, Any], run: ImportRun, start: int, pages: int) -> None:
    value["next"] = start + len(run.outcomes)
    value["priced"] = int(value.get("priced") or 0) + len(run.observations)
    value["missed"] = int(value.get("missed") or 0) + len(run.outcomes) - len(run.observations)
    value["failures"] = run.failures
    value["pages"] = pages
    if run.stopped is not None:
        value["stopped"] = run.stopped
    value["done"] = run.stopped is not None or value["next"] >= pages


def _close_week(value: dict[str, Any], day: str) -> bool:
    """The week's verdict; True when the owner should hear of it now."""
    good = value.get("stopped") is None and 2 * int(value["priced"]) >= int(value["pages"])
    value["state"] = "ok" if good else "blocked" if value.get("stopped") else "few"
    value["last_run_on"] = day
    if good:
        value["bad_weeks"], value["told"] = 0, False
        return False
    value["bad_weeks"] = int(value.get("bad_weeks") or 0) + 1
    if value["bad_weeks"] >= TELL_AFTER and not value.get("told"):
        value["told"] = True
        return True
    return False


def _tell_owner(db: "Session", value: dict[str, Any], now: datetime) -> None:
    owner = members.owner(db)
    if owner is None or owner.tg_user_id is None:
        return
    text = texts.prices_failing(blocked=value.get("state") == "blocked")
    group.enqueue(db, owner.tg_user_id, "sendMessage", {"text": text}, now)


def _source(runner: "Runner") -> PriceSource:
    held = runner.memory.get(SOURCE)
    if held is None:
        clock = runner.clock
        held = runner.prices_factory(
            runner.runtime.catalog, sleep=clock.sleep, monotonic=clock.monotonic
        )
        runner.memory[SOURCE] = held
    return held


def _publish(runner: "Runner", value: dict[str, Any]) -> None:
    facts = {
        "mode": runner.runtime.config.price_import,
        "state": value.get("state"),
        "last_run_on": value.get("last_run_on"),
        "priced": value.get("priced"),
        "pages": value.get("pages"),
    }
    if runner.memory.get(PUBLISHED) != facts:
        runner.publish_outbound(prices=facts)
        runner.memory[PUBLISHED] = facts
