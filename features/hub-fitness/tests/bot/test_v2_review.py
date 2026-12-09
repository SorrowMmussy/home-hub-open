"""Regressions and attacks across the bot's jobs.

One test per finding (each fails without its fix) and the attacks that found nothing, so they
stay proven. Synthetic people only; Telegram, the mailer, Garmin and YouTube are fakes and the
socket guard stays on.
"""

from dataclasses import replace
from datetime import date, datetime
from typing import Any

import httpx
import pytest
from sqlalchemy import select

from homehub_fitness.bot import texts
from homehub_fitness.bot.handlers import media
from homehub_fitness.catalog.loader import default_catalog
from homehub_fitness.demo import seed_demo
from homehub_fitness.models import DeviceDay, Workout
from homehub_fitness.outbound import linkcheck
from homehub_fitness.schemas import NotifyIn
from homehub_fitness.services import devices, notify
from tests.bot.fake import (
    ANN_TG,
    OWNER_TG,
    FakeClock,
    Harness,
    add_member,
    make_harness,
    setup_owner,
    user,
)
from tests.bot.test_review import OWNER, _db_path, _write_lock_free

ANN = user(ANN_TG, "Ann")
NIGHT = {
    "sleep": {"sleepTimeSeconds": 402 * 60},
    "hrv": {"lastNightAvg": 48},
    "summary": {"restingHeartRate": 52, "bodyBatteryHighestValue": 80},
}


def _say(h: Harness, who: dict[str, Any], text: str) -> str:
    h.clock.advance(4)
    h.tg.text(who, text)
    h.step()
    return h.tg.texts(int(who["id"]))[-1]


def _press(h: Harness, who: dict[str, Any], data: str) -> None:
    h.clock.advance(4)
    h.tg.press(who, data)
    h.step()


def _ctx(h: Harness, db: Any, member_id: int) -> Any:
    return h.runner.runtime.ctx_for(db, member_id, today=h.runner.bot.today(), now=h.clock.now)


# --- R1: the owner's Garmin nights are watch data the bot must name ----------------------------


def test_privacy_and_watch_count_the_garmin_nights(h: Harness) -> None:
    """The owner's key keeps nights (sleep, HRV, resting heart rate, Body Battery, stress).
    ``/privacy`` and ``/watch`` count them next to the activities, and the delete names them."""
    owner = setup_owner(h)
    with h.factory() as db:
        ctx = _ctx(h, db, owner)
        devices.set_watch(ctx, True)
        for day in (date(2026, 11, 28), date(2026, 11, 29)):
            assert devices.store_day(ctx, day, NIGHT)
    shown = _say(h, OWNER, "/privacy")
    assert "Watch data: on · 2 nights kept" in shown and texts.WATCH_NIGHTS in shown
    assert "wt:da" in h.tg.buttons(OWNER_TG)
    shown = _say(h, OWNER, "/watch")
    assert "2 nights kept" in shown and texts.WATCH_NIGHTS in shown
    _press(h, OWNER, "wt:da")
    assert h.tg.texts(OWNER_TG)[-1] == texts.watch_deleted_all(0, 2)
    assert "2 nights" in h.tg.texts(OWNER_TG)[-1] and h.count(DeviceDay) == 0
    shown = _say(h, OWNER, "/privacy")
    assert "nothing kept" in shown and texts.WATCH_NIGHTS not in shown
    assert texts.watch_kept(2, 1) == "2 activities and 1 night kept"


# --- held: no write is open while the recap, the effort question or the link check wait -------


def test_no_write_is_open_while_the_recap_effort_and_link_check_wait(
    factory: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Three more jobs (the preview's, the mail's and Garmin's have their own
    probe tests): whenever they wait for Telegram or YouTube, the Hub could write at once."""
    monkeypatch.setenv("HUB_FITNESS_PLAN_ITERATIONS", "30")
    h = make_harness(factory, FakeClock(datetime(2026, 11, 30, 7, 30)))  # Monday 09:30 Vilnius
    rt = h.runner.runtime
    h.runner.bot.runtime = replace(rt, config=replace(rt.config, linkcheck="on"))
    setup_owner(h)
    ann = add_member(h, ANN_TG, "Ann", "active")
    with h.factory() as db:
        seed_demo(db, ann, default_catalog(), h.runner.bot.today(), log=lambda _l: None)
        notify.put(_ctx(h, db, ann), NotifyIn(recap=True, ask_effort=True))
    path = _db_path(h)
    held: list[str] = []
    probed: list[str] = []

    def probe(what: str) -> None:
        probed.append(what)
        if not _write_lock_free(path):
            held.append(what)

    h.tg.probe = probe
    real = linkcheck.check

    def youtube(request: httpx.Request) -> httpx.Response:
        probe("youtube")
        return httpx.Response(200, json={"title": "t"})

    def check(items: Any, *_a: Any, **_k: Any) -> Any:
        return real(items, httpx.MockTransport(youtube), sleep=lambda _s: None)

    monkeypatch.setattr(linkcheck, "check", check)
    h.step()  # Monday from 04:00: the link check's first batch; from 08:00: Ann's recap
    recap = [t for t in h.tg.texts(ANN_TG) if t.startswith("<b>Last week</b>")]
    assert len(recap) == 1 and h.runner.memory.get(media.STATE) is None
    h.clock.advance(15 * 3600 - 7.5 * 3600 - 4)  # 15:00 UTC = 17:00 in Vilnius
    h.tg.text(ANN, "bench 60x8")
    h.step()
    h.clock.advance(46 * 60)  # 45 minutes after the last log: the effort question
    h.step()
    asked = [t for t in h.tg.texts(ANN_TG) if t.startswith("How hard")]
    assert len(asked) == 1
    with h.factory() as db:
        w = db.scalar(
            select(Workout).where(Workout.user_id == ann, Workout.date == h.runner.bot.today())
        )
        assert w is not None and w.rpe is None
    assert held == [] and probed.count("youtube") >= media.BATCH
    assert probed.count("sendMessage") >= 2


# --- nothing is public ------------------------------------------------------------------------


def test_there_is_no_public_route() -> None:
    """No ``edge`` app, no token key, no unsubscribe
    link to a public address (``test_no_unsubscribe_header_without_a_public_url`` checks the
    mail). The Hub's routes all sit behind the core's login (``test_family_isolation``)."""
    import importlib.util

    from homehub_fitness.config import FitnessConfig

    assert importlib.util.find_spec("homehub_fitness.edge") is None
    fields = set(vars(FitnessConfig()))
    assert not {f for f in fields if "public" in f or "link_key" in f}
