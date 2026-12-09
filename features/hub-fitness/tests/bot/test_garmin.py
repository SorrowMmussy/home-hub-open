"""The owner's sessions from Garmin by themselves.

Garmin is the fake of ``tests/outbound/garmin_fake.py`` (made-up key, token and numbers),
Telegram the bot's fake; the socket guard is on. Monday 30 Nov 2026, 07:30 UTC (09:30 in
Vilnius, after the 06:00 catch-up) unless a test starts earlier. The owner (Hub user 1) has a
profile, the watch switch on and the private chat with the bot.
"""

import logging
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from homehub_fitness.bot import texts
from homehub_fitness.bot.handlers import garmin as job
from homehub_fitness.bot.runner import Runner
from homehub_fitness.models import BotOutbox, DeviceActivity, DeviceDay
from homehub_fitness.outbound import garmin_personal as gp
from homehub_fitness.outbound.garmin_personal import GarminPersonal
from homehub_fitness.runtime import Runtime
from homehub_fitness.schemas import WorkoutIn
from homehub_fitness.services import devices, group, workouts
from homehub_fitness.services import preview as preview_svc
from homehub_fitness.services.common import require_profile
from tests import fit_builder as fb
from tests.bot.fake import (
    ANN_TG,
    OWNER_TG,
    FakeClock,
    FakeTelegram,
    Harness,
    add_member,
    make_runtime,
    setup_owner,
    user,
)
from tests.bot.test_logging import _setup
from tests.members_data import dump
from tests.outbound.garmin_fake import KEY, FakeGarmin, summary

MORNING = datetime(2026, 11, 30, 6, 0)  # naive UTC: 08:00 in Vilnius, the activity's start
FIT = fb.strength(MORNING)
ZIP = fb.zipped(("1001_ACTIVITY.fit", FIT))
SECONDS = float(devices.read_fit(FIT).duration_s)
OWNER = user(OWNER_TG, "Alice")


class World:
    """A bot with ``HUB_FITNESS_GARMIN=personal``, the fake Garmin and the key file."""

    def __init__(
        self, factory: sessionmaker[Session], key_dir: Path, *, start: datetime | None = None,
        mode: str = "personal", maker: Callable[..., GarminPersonal] | None = None,
    ) -> None:  # fmt: skip
        self.clock = FakeClock(start) if start is not None else FakeClock()
        self.key = key_dir / "fitness-garmin-key"
        self.key.write_text(KEY + "\n")
        base = make_runtime(factory)
        config = replace(base.config, garmin=mode, garmin_key_file=self.key)
        self.fake = FakeGarmin(now=lambda: self.clock.now().replace(tzinfo=UTC).timestamp())
        self.made: list[str] = []

        def make(key: str, **kw: Any) -> GarminPersonal:
            self.made.append("client")
            return GarminPersonal(key, self.fake.transport, **kw)

        tg = FakeTelegram(self.clock)
        runner = Runner(
            Runtime(config, base.catalog, factory), tg.client, self.clock, poll_timeout=0,
            garmin_factory=maker or make,
        )  # fmt: skip
        assert runner.start(tries=1)
        tg.clear()
        self.h = Harness(runner, tg, self.clock, factory)

    def owner(self, *, watch: bool = True) -> int:
        owner_id = setup_owner(self.h)
        _setup(self.h, owner_id)
        if watch:
            with self.h.factory() as db:
                devices.set_watch(self.ctx(db, owner_id), True)
        return owner_id

    def ctx(self, db: Any, member_id: int) -> Any:
        h = self.h
        return h.runner.runtime.ctx_for(db, member_id, today=h.runner.bot.today(), now=h.clock.now)

    def session(self, member_id: int, tag: str = "s1") -> int:
        """A strength session of today, started and finished now."""
        with self.h.factory() as db:
            ctx = self.ctx(db, member_id)
            body = WorkoutIn(date=self.h.runner.bot.today(), client_id=tag)
            w, _ = workouts.create_workout(ctx, require_profile(ctx), body)
            workouts.finish(ctx, w.id, None)
            return w.id

    def configure(self, **changes: Any) -> None:
        rt = self.h.runner.runtime
        self.h.runner.bot.runtime = Runtime(replace(rt.config, **changes), rt.catalog,
                                            rt.session_factory)  # fmt: skip

    def later(self, minutes: float, steps: int = 1) -> None:
        for _ in range(steps):
            self.clock.advance(minutes * 60)
            self.h.step()

    def until(self, at_utc: datetime, every_min: float = 5) -> None:
        while self.clock.now() < at_utc:
            self.later(min(every_min, (at_utc - self.clock.now()).total_seconds() / 60))

    def rows(self, member_id: int | None = None) -> list[DeviceActivity]:
        with self.h.factory() as db:
            q = select(DeviceActivity).order_by(DeviceActivity.id)
            if member_id is not None:
                q = q.where(DeviceActivity.user_id == member_id)
            return list(db.scalars(q))

    def state(self) -> dict[str, Any]:
        with self.h.factory() as db:
            return job.load_state(db)

    def outbound(self) -> dict[str, Any]:
        with self.h.factory() as db:
            rt = self.h.runner.runtime
            out = preview_svc.outbound(db, rt.catalog, rt.config.tz, self.clock.now())
            return dict(out["garmin"])

    def pulled(self, activity_id: int = 1001) -> None:
        self.fake.activities = [summary(activity_id, MORNING, seconds=SECONDS)]
        self.fake.files[activity_id] = ZIP


@pytest.fixture
def w(factory: sessionmaker[Session], tmp_path: Path) -> World:
    return World(factory, tmp_path)


def protected(h: Harness, chat: int) -> list[dict[str, Any]]:
    return [c.body for c in h.tg.calls if c.method == "sendMessage"
            and c.body.get("chat_id") == chat and c.body.get("protect_content")]  # fmt: skip


# --- the owner's session arrives by itself ----------------------------------------------------


def test_owner_session_is_pulled_and_matched(w: World) -> None:
    owner = w.owner()
    w.h.step()  # 09:30: the catch-up and the night are due; Garmin has nothing yet
    assert w.fake.paths() == ["POST token", "GET activities", "GET sleep"]
    session = w.session(owner)
    w.pulled()  # the watch synced
    w.later(5)
    assert len(w.fake.requests) == 3  # 5 minutes after the session: the watch may not be there
    w.later(11)  # 16 minutes: a list, and the original file of the new strength activity
    assert w.fake.paths()[3:] == ["GET activities", "GET file"]
    (row,) = w.rows(owner)
    assert (row.source, row.external_id, row.workout_id, row.match) == (
        "garmin_personal", "garmin:1001", session, "auto",
    )  # fmt: skip
    assert (row.device, row.sets_n, row.avg_rest_s, row.avg_hr) == (
        "Garmin Forerunner 265", 4, 120, 118,
    )  # fmt: skip
    (reply,) = protected(w.h, OWNER_TG)  # the reply a sent file gets, protected
    assert reply["text"].startswith(texts.GARMIN_PULLED) and "Forerunner 265" in reply["text"]
    assert "Next to:" in reply["text"] and w.h.count(BotOutbox) == 0  # never kept to wait
    w.later(16, steps=12)  # it has its activity: no more lists today (the night is tried again)
    assert w.fake.paths()[5:] == ["GET sleep"]
    assert w.state()["state"] == "ok" and w.outbound()["state"] == "ok"
    assert w.outbound()["mode"] == "personal" and w.outbound()["last_pull_at"]


def test_a_session_without_its_activity_is_tried_for_three_hours(w: World) -> None:
    owner = w.owner()
    w.h.step()
    w.session(owner)
    w.later(16, steps=13)  # 3 h 28 min: every 15 minutes while the 3 hours last, then no more
    lists = w.fake.paths().count("GET activities")
    assert lists == 1 + 11 and "GET file" not in w.fake.paths()  # the catch-up, then 11


def test_same_activity_is_never_stored_twice(w: World) -> None:
    owner = w.owner()
    w.pulled()
    w.h.step()  # the catch-up finds it before any session: kept, waiting for its session
    assert [r.match for r in w.rows(owner)] == ["none"]
    files = w.fake.paths().count("GET file")
    w.session(owner)  # logged later: it lands on it (devices.settle), no pull needed
    assert [r.workout_id is not None for r in w.rows(owner)] == [True]
    w.until(datetime(2026, 12, 1, 4, 5))  # the next morning's catch-up lists it again
    assert w.fake.paths().count("GET activities") >= 2
    assert w.fake.paths().count("GET file") == files and len(w.rows(owner)) == 1
    with w.h.factory() as db:  # forgotten ids: the stored row still stops a second copy
        group.put_state(db, job.STATE, {}, w.clock.now())
        db.commit()
    w.until(datetime(2026, 12, 2, 4, 5))
    assert w.fake.paths().count("GET file") == files and len(w.rows(owner)) == 1
    w.h.tg.document(OWNER, FIT, "1001_ACTIVITY.fit")  # and the same file sent by hand
    w.later(1)
    assert len(w.rows(owner)) == 1


def test_file_from_the_api_gives_the_same_rows_as_an_upload(w: World) -> None:
    owner = w.owner()
    ann = add_member(w.h, ANN_TG, "Ann")
    _setup(w.h, ann)
    with w.h.factory() as db:
        devices.set_watch(w.ctx(db, ann), True)
    w.pulled()
    w.h.step()
    w.h.tg.document(user(ANN_TG, "Ann"), FIT, "1001_ACTIVITY.fit")
    w.later(1)
    pulled, sent = w.rows(owner)[0], w.rows(ann)[0]
    differ = {"id", "user_id", "source", "external_id", "created_at"}
    assert sent.source == "fit_upload" and pulled.source == "garmin_personal"
    columns = [c.name for c in DeviceActivity.__table__.columns if c.name not in differ]
    assert [getattr(pulled, c) for c in columns] == [getattr(sent, c) for c in columns]


def test_only_strength_is_pulled_and_a_missing_file_gives_the_totals(w: World) -> None:
    owner = w.owner()
    w.fake.activities = [
        summary(7, MORNING, type_key="running"),
        summary(8, MORNING + timedelta(hours=2), seconds=1800.0),  # no file at Garmin: 404
    ]
    w.h.step()
    assert "GET file" in w.fake.paths()
    (row,) = w.rows(owner)  # the run is not kept: this is a lifting log
    assert (row.external_id, row.sets_n, row.zones) == ("garmin:8", 0, [240, 900, 1200, 480, 120])
    assert row.device == "Garmin device"


def test_only_the_configured_member_is_pulled(w: World) -> None:
    owner = w.owner()
    ann = add_member(w.h, ANN_TG, "Ann")
    _setup(w.h, ann)
    with w.h.factory() as db:
        devices.set_watch(w.ctx(db, ann), True)
    w.pulled()
    w.h.step()
    assert len(w.rows(owner)) == 1 and w.rows(ann) == []
    w.session(ann, "ann1")  # Ann's session never asks Garmin anything: the key is the owner's
    before = len(w.fake.requests)
    w.later(16, steps=4)
    assert len(w.fake.requests) == before
    w.configure(garmin_member=ann)  # HUB_FITNESS_GARMIN_MEMBER: Ann's own key, say
    w.pulled(2002)
    w.later(16)
    assert [r.external_id for r in w.rows(ann)] == ["garmin:2002"]
    assert [r.external_id for r in w.rows(owner)] == ["garmin:1001"]


def test_watch_off_pulls_nothing(w: World) -> None:
    owner = w.owner(watch=False)
    w.pulled()
    w.session(owner)
    w.later(16, steps=4)
    assert w.fake.requests == [] and w.made == []
    assert w.outbound()["state"] == "watch_off"


def test_garmin_off_opens_no_socket(factory: sessionmaker[Session], tmp_path: Path) -> None:
    def refuse(*_a: Any, **_k: Any) -> GarminPersonal:
        raise AssertionError("no client with HUB_FITNESS_GARMIN=off")

    w = World(factory, tmp_path, mode="off", maker=refuse)
    owner = w.owner()
    w.pulled()
    w.key.unlink()  # not even looked for
    w.session(owner)
    w.later(16, steps=20)
    assert w.fake.requests == [] and w.rows() == []
    assert w.outbound() == {"mode": "off", "state": None, "last_pull_at": None}


def test_no_key_file_waits_and_says_so(w: World) -> None:
    w.owner()
    w.key.write_text("  \n")
    w.h.step()
    assert w.fake.requests == [] and w.outbound()["state"] == "no_key"
    w.key.write_text(KEY)
    w.later(30)
    assert w.fake.requests == []  # looked for again after an hour
    w.later(31)
    assert w.fake.paths()[:1] == ["POST token"] and w.outbound()["state"] == "ok"


# --- the key; Garmin's limits -----------------------------------------------------------------


def test_expired_key_stops_the_job_and_tells_the_owner_once(w: World) -> None:
    owner = w.owner()
    w.fake.key = "a-new-key-the-bot-does-not-have"  # the owner's key ended at Garmin
    w.h.step()
    assert w.fake.paths() == ["POST token"]
    assert w.state()["state"] == "key_expired" and w.outbound()["state"] == "key_expired"
    w.later(1)  # the outbox sends the line
    assert w.h.tg.texts(OWNER_TG).count(texts.GARMIN_KEY_EXPIRED) == 1
    w.session(owner)
    w.later(16, steps=12)  # a session waits: still nothing is asked of Garmin
    assert len(w.fake.requests) == 1
    w.until(datetime(2026, 12, 1, 4, 10))  # the next morning: one exchange checks the key
    assert w.fake.paths() == ["POST token", "POST token"]
    w.later(30, steps=4)
    assert w.h.tg.texts(OWNER_TG).count(texts.GARMIN_KEY_EXPIRED) == 1  # told once only
    w.fake.key = "the-owners-new-key"
    w.key.write_text("the-owners-new-key\n")  # a new key in its file
    w.later(1)
    assert w.fake.paths()[2:] == ["POST token", "GET activities", "GET sleep"]
    assert w.state()["state"] == "ok"


def test_429_backs_off(w: World) -> None:
    w.owner()
    w.fake.answer(gp.ACTIVITIES_PATH, 429, headers={"retry-after": "1800"})
    w.h.step()
    assert w.fake.paths() == ["POST token", "GET activities"]
    assert w.outbound()["state"] == "backoff"
    w.later(10, steps=2)
    assert len(w.fake.requests) == 2  # Garmin said 30 minutes
    w.fake.answer(gp.ACTIVITIES_PATH, 429)  # and again: done for the day
    w.later(11)
    assert w.fake.paths()[2:] == ["GET activities"] and w.outbound()["state"] == "rate_limited"
    w.until(datetime(2026, 11, 30, 21, 0), every_min=30)
    assert len(w.fake.requests) == 3
    w.until(datetime(2026, 12, 1, 4, 5), every_min=30)  # tomorrow: again
    assert w.fake.paths()[3:] == ["GET activities", "GET sleep"]  # the token is still good
    assert w.outbound()["state"] == "ok"


def test_no_answer_waits_15_minutes(w: World) -> None:
    w.owner()
    w.fake.answer(gp.TOKEN_PATH, 503)
    w.h.step()
    assert w.outbound()["state"] == "away" and len(w.fake.requests) == 1
    w.later(10)
    assert len(w.fake.requests) == 1
    w.later(6)
    assert w.fake.paths()[1:] == ["POST token", "GET activities", "GET sleep"]


def test_requests_stay_under_30_a_day(factory: sessionmaker[Session], tmp_path: Path) -> None:
    w = World(factory, tmp_path, start=datetime(2026, 11, 29, 22, 5))  # Monday 00:05 in Vilnius
    owner = w.owner()
    for hour in (5, 9, 14, 18):  # four sessions, and the watch never syncs a thing
        w.until(datetime(2026, 11, 30, hour, 0), every_min=15)
        w.session(owner, f"s{hour}")
    w.until(datetime(2026, 11, 30, 21, 55), every_min=15)  # 23:55 in Vilnius
    assert len(w.fake.requests) == w.state()["calls"] == job.MAX_CALLS  # the cap, not more
    assert w.outbound()["state"] == "daily_cap"
    w.until(datetime(2026, 12, 1, 4, 5), every_min=15)  # a new day: the count starts again
    assert len(w.fake.requests) > job.MAX_CALLS and w.state()["calls"] < job.MAX_CALLS
    assert w.outbound()["state"] == "ok"


# --- the night -------------------------------------------------------------------------------


def test_night_is_pulled_in_the_morning_and_waits_for_the_sync(
    factory: sessionmaker[Session], tmp_path: Path
) -> None:
    w = World(factory, tmp_path, start=datetime(2026, 11, 30, 3, 30))  # 05:30 in Vilnius
    owner = w.owner()
    w.later(20)
    assert w.fake.requests == []  # before 06:00
    w.later(15)  # 06:05: the catch-up and the night; the watch has not synced the night yet
    assert w.fake.paths() == ["POST token", "GET activities", "GET sleep"]
    w.later(60)
    assert len(w.fake.requests) == 3
    w.fake.nights[date(2026, 11, 30)] = (402, 48, 52)
    w.later(61)  # two hours on: sleep, then HRV and the day
    assert w.fake.paths()[3:] == ["GET sleep", "GET hrv", "GET summary"]
    with w.h.factory() as db:
        (row,) = db.scalars(select(DeviceDay).where(DeviceDay.user_id == owner))
        assert (row.date, row.sleep_min, row.hrv_ms, row.resting_hr) == (
            date(2026, 11, 30), 402, 48, 52,
        )  # fmt: skip
    w.later(60, steps=8)
    assert len(w.fake.requests) == 6  # once a day


def test_a_night_that_never_syncs_is_tried_four_times(
    factory: sessionmaker[Session], tmp_path: Path
) -> None:
    w = World(factory, tmp_path, start=datetime(2026, 11, 30, 4, 0))
    w.owner()
    w.until(datetime(2026, 11, 30, 21, 0), every_min=20)
    assert w.fake.paths().count("GET sleep") == job.NIGHT_TRIES


def test_delete_all_takes_the_nights_too(w: World) -> None:
    owner = w.owner()
    w.fake.nights[date(2026, 11, 30)] = (402, 48, 52)
    w.pulled()
    w.h.step()
    assert len(w.rows(owner)) == 1 and w.h.count(DeviceDay) == 1
    w.h.tg.text(OWNER, "/watch")
    w.later(0.1)
    assert "wt:da" in w.h.tg.buttons(OWNER_TG)
    w.h.tg.press(OWNER, "wt:da")
    w.later(0.1)
    assert w.rows(owner) == [] and w.h.count(DeviceDay) == 0


def test_garmin_key_and_token_never_logged(w: World, caplog: pytest.LogCaptureFixture) -> None:
    """The key lives in its file and in the client's memory; the token in memory only.
    Neither reaches a log line, the database, the outbox or a message."""
    caplog.set_level(logging.DEBUG)
    owner = w.owner()
    w.fake.nights[date(2026, 11, 30)] = (402, 48, 52)
    w.h.step()
    w.session(owner)
    w.fake.answer(gp.ACTIVITIES_PATH, 401, text="echo")  # a token revoked: a new exchange
    w.pulled(1002)
    w.later(16)
    assert len(w.rows(owner)) == 1
    w.fake.key = "ended"
    w.fake.answer(gp.ACTIVITIES_PATH, 401)
    w.until(datetime(2026, 12, 1, 4, 5), every_min=30)  # the next catch-up: the key refused
    assert len(w.fake.tokens) >= 2 and w.state()["state"] == "key_expired"
    secrets = [KEY, *w.fake.tokens]
    stored = repr(dump(w.h.factory.kw["bind"]))
    logged = "\n".join(f"{r.getMessage()} {r.args}" for r in caplog.records)
    sent = repr([c.body for c in w.h.tg.calls])
    for secret in secrets:
        assert secret not in stored and secret not in logged and secret not in sent
    assert "ApiKey" not in logged and "Bearer" not in logged
