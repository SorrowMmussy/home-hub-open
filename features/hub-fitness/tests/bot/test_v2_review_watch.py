"""Watch files and the Garmin key: regressions (W1 to W9). Each test failed before its fix.

Every file is built here byte by byte (``tests/fit_builder.py`` style): no real activity file.
Garmin is the fake of ``tests/outbound/garmin_fake.py``; the socket guard stays on.
"""

import base64
import json
import struct
import zipfile
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from homehub_fitness.models import DeviceActivity, Member, Workout
from homehub_fitness.outbound import garmin_personal as gp
from homehub_fitness.outbound.garmin_personal import GarminError, GarminPersonal
from homehub_fitness.services import devices, members
from homehub_fitness.services.common import FitnessError
from homehub_fitness.services.devices import FitRefused, read_upload
from tests import fit_builder as fb
from tests.bot.fake import ANN_TG, add_member
from tests.bot.test_garmin import MORNING, World
from tests.bot.test_logging import _setup
from tests.outbound.garmin_fake import KEY, FakeGarmin, summary

API = "/api/fitness"


def _msg(number: int, fields: list[tuple[int, int, bytes]]) -> bytes:
    """A definition and its one data message (field number, base type byte, raw bytes)."""
    body = struct.pack("<BBBHB", 0x40, 0, 0, number, len(fields))
    for num, base, raw in fields:
        body += struct.pack("<BBB", num, len(raw), base)
    return body + b"\x00" + b"".join(raw for _, _, raw in fields)


# --- W1: a crafted session with a huge elapsed time is refused, never a crash -----------------


@pytest.mark.parametrize(
    "raw",
    [
        (0x89, struct.pack("<d", 1e300)),  # float64
        (0x89, struct.pack("<d", -1e300)),
        (0x88, struct.pack("<f", 3e38)),  # float32
        (0x8F, struct.pack("<Q", 2**64 - 2)),  # uint64
    ],
)
def test_a_session_with_a_huge_elapsed_time_is_refused(raw: tuple[int, bytes]) -> None:
    end = fb.fit_time(datetime(2026, 11, 30, 16, 0)) + 600
    body = _msg(fb.FILE_ID, [(0, 0x00, b"\x04")])
    body += _msg(fb.SESSION, [(253, 0x86, struct.pack("<I", end)), (7, raw[0], raw[1])])
    with pytest.raises(FitRefused):  # was OverflowError: a 500 in the Hub, "That did not work"
        read_upload(fb.wrap(body))


# --- W2: a zip64 record cannot get around the table limit -------------------------------------


def _zip64_lying(n: int) -> bytes:
    name = b"a.fit"
    local = struct.pack("<4sHHHHHIIIHH", b"PK\x03\x04", 20, 0, 0, 0, 0, 0, 0, 0, len(name), 0)
    local += name
    one = struct.pack(
        "<4sHHHHHHIIIHHHHHII", b"PK\x01\x02", 20, 20, 0, 0, 0, 0, 0, 0, 0, len(name), 0, 0, 0,
        0, 0, 0,
    ) + name  # fmt: skip
    table = one * n
    z64_at = len(local) + len(table)
    z64 = struct.pack("<4sQHHIIQQQQ", b"PK\x06\x06", 44, 45, 45, 0, 0, n, n, len(table), len(local))
    locator = struct.pack("<4sIQI", b"PK\x06\x07", 0, z64_at, 1)
    end = struct.pack("<4sHHHHIIH", b"PK\x05\x06", 0, 0, 1, 1, len(one), len(local), 0)
    return local + table + z64 + locator + end


def test_a_zip64_record_is_refused_before_its_table_is_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    made = [0]

    class Counting(zipfile.ZipInfo):
        __slots__ = ()

        def __init__(self, *a: Any, **k: Any) -> None:
            made[0] += 1
            super().__init__(*a, **k)

    monkeypatch.setattr(zipfile, "ZipInfo", Counting)
    with pytest.raises(FitRefused) as err:
        read_upload(_zip64_lying(20_000))
    assert err.value.reason == "bad_zip" and made[0] == 0  # was 20,000 entries parsed
    assert devices.read_upload(fb.zipped(("a.fit", fb.strength(MORNING))))[0].sets  # still fine


# --- W3, W4, W5: odd Garmin answers are refusals, and the job goes on -------------------------


class Wall:
    def __init__(self) -> None:
        self.t = 1_796_000_000.0

    def __call__(self) -> float:
        return self.t


def _client(fake: FakeGarmin, wall: Wall) -> GarminPersonal:
    return GarminPersonal(KEY, fake.transport, clock=wall)


def _part(obj: bytes) -> str:
    return base64.urlsafe_b64encode(obj).decode().rstrip("=")


def test_odd_garmin_answers_are_refusals() -> None:
    wall = Wall()
    fake = FakeGarmin(now=wall)
    c = _client(fake, wall)
    day = date(2026, 11, 30)
    fake.answer(gp.ACTIVITIES_PATH, 200, content=b"[" * 50_000)  # nesting too deep
    with pytest.raises(GarminError) as err:
        c.activities(day, day)
    assert err.value.code == "bad_answer"
    fake.answer(gp.ACTIVITIES_PATH, 200, json={"errorMessage": "x"})  # an error, not "nothing"
    with pytest.raises(GarminError) as err:
        c.activities(day, day)
    assert err.value.code == "bad_answer"
    claims = b'{"exp": 1' + b"0" * 400 + b"}"
    assert gp.token_ends(f"{_part(b'{}')}.{_part(claims)}.c2ln", wall.t) == wall.t + gp.TOKEN_MAX_S
    for odd in ("0001-01-01T00:00:00+01:00", "9999-12-31T23:59:59-01:00"):
        # was OverflowError; now the text is no start and the timestamp beside it counts
        assert devices.garmin_start(summary(5, MORNING, startTimeGMT=odd)) == MORNING


def test_a_token_already_ended_is_not_swapped_before_every_call() -> None:
    wall = Wall()
    fake = FakeGarmin(now=wall)
    past = _part(json.dumps({"exp": wall.t - 60}).encode())
    token = f"{_part(b'{}')}.{past}.c2ln"
    fake.answer(gp.TOKEN_PATH, 200, text=token)
    fake.tokens.append(token)  # Garmin takes it (its end is Garmin's business)
    c = _client(fake, wall)
    day = date(2026, 11, 30)
    c.sleep(day)
    c.summary(day)
    c.hrv(day)
    assert fake.paths().count("POST token") == 1  # was one before each of the three


@pytest.fixture
def w(factory: sessionmaker[Session], tmp_path: Path) -> World:
    return World(factory, tmp_path)


def test_a_bug_in_an_answer_waits_and_never_loops(
    w: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    w.owner()
    w.pulled()

    def broken(*_a: Any, **_k: Any) -> Any:
        raise OverflowError("an answer nobody foresaw")

    monkeypatch.setattr(devices, "read_garmin", broken)
    w.h.step()
    asked = len(w.fake.requests)
    w.later(1, steps=10)  # within the 15 minutes' wait nothing more is asked
    assert len(w.fake.requests) == asked
    state = w.state()
    assert (state["state"], state["error"]) == ("away", "bug")
    assert w.outbound()["state"] == "away"


# --- W6: the key stays with the person it was pulled for -------------------------------------


def test_the_key_does_not_follow_the_owner_role(w: World) -> None:
    owner = w.owner()
    w.pulled()
    w.h.step()
    assert len(w.rows(owner)) == 1
    ann = add_member(w.h, ANN_TG, "Ann")
    _setup(w.h, ann)
    with w.h.factory() as db:
        devices.set_watch(w.ctx(db, ann), True)
        m = db.get(Member, ann)
        assert m is not None
        members.set_owner(db, m, w.clock.now())
        db.commit()
    w.pulled(2002)
    w.session(ann, "ann1")
    w.later(16, steps=3)
    assert w.rows(ann) == []  # was: Alice's session stored as Ann's
    assert w.state()["state"] == "member_changed"
    w.configure(garmin_member=ann)  # the variable names her: her own key, say
    w.later(16)
    assert [r.external_id for r in w.rows(ann)] == ["garmin:2002"]


# --- W7: a run is never put on a strength session ---------------------------------------------


def test_a_run_cannot_be_matched_to_a_strength_session(w: World) -> None:
    owner = w.owner()
    session = w.session(owner)
    with w.h.factory() as db:
        ctx = w.ctx(db, owner)
        out = devices.ingest_fit(ctx, fb.run(MORNING - timedelta(hours=2)))
        with pytest.raises(FitnessError) as err:
            devices.rematch(ctx, int(out["id"]), session)
        assert err.value.code == "not_strength"
        w_row = db.get(Workout, session)
        assert w_row is not None and w_row.kind == "strength"


# --- W8: the Hub takes 10 files a day, as the bot ---------------------------------------------


def test_the_hub_takes_ten_files_a_day(client: TestClient) -> None:
    assert client.put(f"{API}/devices/watch", json={"on": True}).status_code == 200
    headers = {"content-type": "application/octet-stream"}
    codes = []
    for n in range(12):
        body = fb.strength(datetime(2026, 11, 20 + n % 5, 7, 0) + timedelta(minutes=n))
        codes.append(client.post(f"{API}/devices/activities", content=body, headers=headers))
    assert [r.status_code for r in codes[:10]] == [201] * 10
    assert [r.status_code for r in codes[10:]] == [429, 429]
    assert codes[-1].json()["detail"]["code"] == "too_many"


# --- W9: a slow Garmin holds the bot at most a minute -----------------------------------------


def test_a_slow_garmin_stops_the_run_at_its_deadline(w: World) -> None:
    w.owner()
    w.pulled()
    seen: list[str] = []
    real = w.fake.handle

    def slow(request: Any) -> Any:
        seen.append(request.url.path)
        w.clock.advance(25)  # each answer takes 25 s (the client's clock is the fake one)
        return real(request)

    w.fake.handle = slow  # type: ignore[method-assign]
    w.h.step()  # the job's client runs on the bot's clock: 25 s an answer
    assert len(seen) == 3  # token, list, file: then the run's minute is over
    assert w.state()["error"] == "slow"
    assert gp.TIMEOUT <= 10 and gp.RUN_MAX_S <= 60


# --- held, now with a test: nothing is open while Garmin answers; settle stops at 14 days ----


def test_no_write_is_open_while_garmin_answers(w: World) -> None:
    from tests.bot.test_review import _db_path, _write_lock_free

    w.owner()
    w.pulled()
    w.fake.nights[w.h.runner.bot.today()] = (402, 48, 52)
    path = _db_path(w.h)
    held: list[str] = []
    real = w.fake.handle

    def probe(request: Any) -> Any:
        if not _write_lock_free(path):
            held.append(request.url.path)
        return real(request)

    w.fake.handle = probe  # type: ignore[method-assign]
    w.h.step()
    assert len(w.fake.requests) >= 5 and held == []  # token, list, file, the night's three


@pytest.mark.parametrize(("days", "matched"), [(13, True), (15, False)])
def test_a_file_waits_for_its_session_14_days_and_no_longer(
    w: World, days: int, matched: bool
) -> None:
    from homehub_fitness.schemas import WorkoutIn
    from homehub_fitness.services import workouts
    from homehub_fitness.services.common import require_profile

    owner = w.owner()
    with w.h.factory() as db:
        out = devices.ingest_fit(w.ctx(db, owner), fb.strength(MORNING))
        assert out["workout_id"] is None  # no session that day yet: it waits
    later = MORNING + timedelta(days=days)
    with w.h.factory() as db:  # that day's session, logged late in the Hub
        ctx = w.h.runner.runtime.ctx_for(db, owner, today=later.date(), now=lambda: later)
        body = WorkoutIn(date=MORNING.date(), client_id="late")
        session, _ = workouts.create_workout(ctx, require_profile(ctx), body)
        workouts.finish(ctx, session.id, None)
        db.commit()
        (row,) = db.scalars(select(DeviceActivity).where(DeviceActivity.user_id == owner))
        assert (row.workout_id == session.id) is matched
