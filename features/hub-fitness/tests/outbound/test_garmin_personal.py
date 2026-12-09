"""The Garmin Personal API client.

Garmin is the fake of ``garmin_fake.py`` on ``httpx.MockTransport``; the key and every number
are made up. The fake echoes the ``Authorization`` header in its error bodies on purpose: the
client must never pass Garmin's text on.
"""

import json
import logging
from collections.abc import Callable
from datetime import date, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest

from homehub_fitness.outbound import garmin_personal as gp
from homehub_fitness.outbound.garmin_personal import (
    GarminError,
    GarminPersonal,
    KeyExpired,
    RateLimited,
)
from homehub_fitness.services import devices
from tests.outbound.garmin_fake import KEY, FakeGarmin, day_summary, jwt, summary

DAY = date(2026, 11, 30)
START = datetime(2026, 11, 30, 6, 0)
SHAPES = json.loads((Path(__file__).parent / "garmin_shapes.json").read_text())


class Wall:
    """A wall clock in seconds that the test moves."""

    def __init__(self) -> None:
        self.t = 1_796_000_000.0

    def __call__(self) -> float:
        return self.t


@pytest.fixture
def wall() -> Wall:
    return Wall()


@pytest.fixture
def fake(wall: Wall) -> FakeGarmin:
    return FakeGarmin(now=wall)


def client(fake: FakeGarmin, wall: Wall, **kw: Any) -> GarminPersonal:
    return GarminPersonal(KEY, fake.transport, clock=wall, **kw)


def test_token_is_exchanged_once_and_reused(fake: FakeGarmin, wall: Wall) -> None:
    c = client(fake, wall)
    c.activities(DAY, DAY)
    c.sleep(DAY)
    c.summary(DAY)
    assert fake.paths() == ["POST token", "GET activities", "GET sleep", "GET summary"]
    exchange, *data = fake.requests
    assert exchange.headers["authorization"] == f"ApiKey {KEY}"
    assert {r.headers["authorization"] for r in data} == {f"Bearer {fake.tokens[0]}"}
    wall.t += 24 * 3600 - 300  # 5 minutes before its end: a new one
    c.sleep(DAY)
    assert fake.paths()[-2:] == ["POST token", "GET sleep"] and len(fake.tokens) == 2
    assert c.calls == 6


def test_token_end_comes_from_its_exp_and_is_at_most_a_day() -> None:
    now = 1_796_000_000.0
    assert gp.token_ends(jwt(now + 3600), now) == now + 3600
    assert gp.token_ends(jwt(now + 9 * 24 * 3600), now) == now + 24 * 3600
    assert gp.token_ends("not-a-jwt", now) == now + 24 * 3600


def test_a_strange_token_answer_is_refused(fake: FakeGarmin, wall: Wall) -> None:
    fake.answer(gp.TOKEN_PATH, 200, text="two words")
    with pytest.raises(GarminError) as caught:
        client(fake, wall).token()
    assert caught.value.code == "bad_answer"
    fake.answer(gp.TOKEN_PATH, 200, json={"access_token": "abc.def.ghi"})
    assert client(fake, wall).token() == "abc.def.ghi"  # a JSON body works too


def test_requests_go_to_garmins_one_host_with_the_right_shapes(
    fake: FakeGarmin, wall: Wall
) -> None:
    fake.activities = [summary(1, START)]
    fake.files[1] = b"PK zip bytes"
    fake.nights[DAY] = (402, 48, 52)
    c = client(fake, wall)
    assert c.activities(date(2026, 11, 28), DAY)[0]["activityId"] == 1
    assert c.activity_file(1) == b"PK zip bytes"
    c.day(DAY)
    urls = [r.url for r in fake.requests]
    assert {u.host for u in urls} == {gp.HOST} and {u.scheme for u in urls} == {"https"}
    assert SHAPES["servers"][0] == gp.BASE
    listing = urls[1]
    assert listing.path in SHAPES["paths"]
    assert dict(listing.params) == {"startDate": "2026-11-28", "endDate": "2026-11-30",
                                    "start": "0", "limit": "50"}  # fmt: skip
    assert urls[2].path == "/download-service/files/activity/1"
    assert urls[3].path == gp.SLEEP_PATH and dict(urls[3].params) == {"date": "2026-11-30"}
    assert urls[4].path == "/hrv-service/hrv/2026-11-30"
    assert urls[5].path == gp.SUMMARY_PATH and dict(urls[5].params) == {
        "calendarDate": "2026-11-30"
    }


def test_code_reads_only_fields_garmins_spec_has() -> None:
    """Every name the services read of a summary or a day is in Garmin's own OpenAPI file."""
    schemas = SHAPES["schemas"]
    read = {
        "SummarizedActivityDTO": ["activityId", "startTimeGMT", "beginTimestamp", "activityType",
                                  "duration", "elapsedDuration", "movingDuration", "calories",
                                  "averageHR", "maxHR", "aerobicTrainingEffect",
                                  "anaerobicTrainingEffect", "activityTrainingLoad",
                                  "manufacturer", *(f"hrTimeInZone_{n}" for n in range(1, 6))],
        "ActivityTypeDTO": ["typeKey"],
        "DailySleepDTO": ["sleepTimeSeconds"],
        "HrvChartDTO": ["hrvSummary"],
        "HrvSummaryDTO": ["lastNightAvg"],
        "UserDailySummaryDto": ["restingHeartRate", "bodyBatteryHighestValue",
                                "bodyBatteryLowestValue", "averageStressLevel"],
    }  # fmt: skip
    for name, fields in read.items():
        assert set(fields) <= set(schemas[name]), name
    for path in (gp.ACTIVITIES_PATH, gp.SLEEP_PATH, gp.SUMMARY_PATH):
        assert path in SHAPES["paths"]
    assert gp.HRV_PATH.replace("{day}", "{calendarDate}") in SHAPES["paths"]
    assert gp.FILE_PATH.replace("{id}", "{activityId}") in SHAPES["paths"]
    assert SHAPES["token"]["path"] == gp.TOKEN_PATH
    # and the fake speaks the same names (a field it sends that the spec lacks is a typo)
    assert set(summary(1, START)) >= set(read["SummarizedActivityDTO"])
    assert set(day_summary(DAY)) >= set(read["UserDailySummaryDto"])


def test_garmin_client_refuses_other_hosts(fake: FakeGarmin, wall: Wall) -> None:
    c = client(fake, wall)
    c.token()
    for status in (301, 302, 307, 308):
        fake.answer(gp.SLEEP_PATH, status, headers={"location": "https://evil.example/steal"})
        with pytest.raises(GarminError) as caught:
            c.sleep(DAY)
        assert caught.value.code == "redirect"
    assert {r.url.host for r in fake.requests} == {gp.HOST}  # never followed
    assert "base_url" not in GarminPersonal.__init__.__code__.co_varnames  # no other host to give


def test_401_on_a_data_call_tries_one_new_token(fake: FakeGarmin, wall: Wall) -> None:
    c = client(fake, wall)
    c.token()
    fake.answer(gp.SLEEP_PATH, 401)  # the token was revoked early
    assert c.sleep(DAY) is not None
    assert fake.paths() == ["POST token", "GET sleep", "POST token", "GET sleep"]


def test_an_ended_key_is_key_expired(fake: FakeGarmin, wall: Wall) -> None:
    for status in (401, 403):
        fake.answer(gp.TOKEN_PATH, status, text=f"key {KEY} has ended")
        with pytest.raises(KeyExpired):
            client(fake, wall).sleep(DAY)
    c = client(fake, wall)
    c.token()
    fake.answer(gp.SLEEP_PATH, 401)
    fake.answer(gp.TOKEN_PATH, 401)
    with pytest.raises(KeyExpired):  # refused, a new exchange refused too
        c.sleep(DAY)
    with pytest.raises(KeyExpired):
        GarminPersonal("  ", fake.transport, clock=wall).token()  # an empty key file


def test_429_backs_off_for_retry_after(fake: FakeGarmin, wall: Wall) -> None:
    c = client(fake, wall)
    c.token()
    fake.answer(gp.SLEEP_PATH, 429, headers={"retry-after": "120"})
    with pytest.raises(RateLimited) as caught:
        c.sleep(DAY)
    assert caught.value.retry_after == 120
    fake.answer(gp.SLEEP_PATH, 429)
    with pytest.raises(RateLimited) as caught:
        c.sleep(DAY)
    assert caught.value.retry_after == 15 * 60  # Garmin said nothing: 15 minutes
    fake.answer(gp.SLEEP_PATH, 429, headers={"retry-after": "Wed, 21 Oct 2099 07:28:00 GMT"})
    with pytest.raises(RateLimited) as caught:
        c.sleep(DAY)
    assert caught.value.retry_after == 24 * 3600  # far away: at most a day


def test_other_errors_are_short_codes(fake: FakeGarmin, wall: Wall) -> None:
    c = client(fake, wall)
    c.token()
    for status, code in ((500, "server"), (503, "server"), (403, "refused"), (400, "status")):
        fake.answer(gp.SUMMARY_PATH, status, text="Garmin's own words")
        with pytest.raises(GarminError) as caught:
            c.summary(DAY)
        assert caught.value.code == code and str(caught.value) == code
    fake.answer(gp.SUMMARY_PATH, 200, text="{not json")
    with pytest.raises(GarminError, match="bad_answer"):
        c.summary(DAY)

    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    fake.scripted.setdefault(gp.SUMMARY_PATH, []).append(down)
    with pytest.raises(GarminError, match="network"):
        c.summary(DAY)


def test_answers_are_read_with_a_cap(fake: FakeGarmin, wall: Wall) -> None:
    c = client(fake, wall)
    c.token()
    huge = b"[" + b"0," * (gp.MAX_JSON_BYTES // 2) + b"0]"
    fake.answer(gp.ACTIVITIES_PATH, 200, content=huge, headers={"content-length": "10"})
    with pytest.raises(GarminError, match="too_big"):
        c.activities(DAY, DAY)
    fake.files[9] = b"x" * (gp.MAX_FILE_BYTES + 1)
    with pytest.raises(GarminError, match="too_big"):
        c.activity_file(9)
    assert gp.MAX_FILE_BYTES == devices.MAX_BYTES
    for bad in (0, -3, True):
        with pytest.raises(GarminError):
            c.activity_file(bad)


def test_the_budget_stops_before_sending(fake: FakeGarmin, wall: Wall) -> None:
    c = client(fake, wall, budget=2)
    c.sleep(DAY)  # the exchange and the call
    with pytest.raises(GarminError, match="limit"):
        c.summary(DAY)
    assert len(fake.requests) == 2 and c.calls == 2


def test_the_list_takes_both_of_garmins_shapes(fake: FakeGarmin, wall: Wall) -> None:
    c = client(fake, wall)
    fake.answer(gp.ACTIVITIES_PATH, 200, json={"activityList": [summary(3, START), "junk"]})
    assert [a["activityId"] for a in c.activities(DAY, DAY)] == [3]
    fake.answer(gp.ACTIVITIES_PATH, 204)
    assert c.activities(DAY, DAY) == []
    fake.answer(gp.ACTIVITIES_PATH, 200, json="a string")
    with pytest.raises(GarminError, match="bad_answer"):
        c.activities(DAY, DAY)


def test_a_day_waits_for_the_night(fake: FakeGarmin, wall: Wall) -> None:
    c = client(fake, wall)
    assert c.day(DAY) is None  # the watch has not synced: one request after the exchange
    assert fake.paths() == ["POST token", "GET sleep"]
    fake.nights[DAY] = (402, 48, 52)
    raw = c.day(DAY)
    assert raw is not None and raw["sleep"]["sleepTimeSeconds"] == 402 * 60
    assert raw["hrv"]["lastNightAvg"] == 48 and raw["summary"]["restingHeartRate"] == 52
    fake.answer(gp.SLEEP_PATH, 200, json={"dailySleepDTO": {"sleepTimeSeconds": 60}})
    assert c.sleep(DAY) == {"sleepTimeSeconds": 60}  # the app's wrapped shape


def test_garmin_key_and_token_never_logged(
    fake: FakeGarmin, wall: Wall, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)  # every logger, httpx's own included
    seen: list[str] = []
    c = client(fake, wall)
    c.sleep(DAY)
    token = fake.tokens[0]
    fake.answer(gp.SLEEP_PATH, 401, text=f"refused Bearer {token}")
    fake.answer(gp.TOKEN_PATH, 401, text=f"refused ApiKey {KEY}")
    fake.answer(gp.SUMMARY_PATH, 500, text=f"echo {token}")
    calls: list[Callable[[], object]] = [
        lambda: c.sleep(DAY), lambda: client(fake, wall).summary(DAY),
    ]  # fmt: skip
    for call in calls:
        try:
            call()
        except GarminError as exc:
            seen += [str(exc), repr(exc), str(exc.args), str(exc.__cause__), str(exc.__context__)]
    seen += [repr(c), str(c), repr(c.__dict__.get("calls"))]
    seen += [r.getMessage() for r in caplog.records] + [str(r.args) for r in caplog.records]
    text = "\n".join(seen)
    assert KEY not in text and token not in text
    assert "ApiKey" not in text and "Bearer" not in text
    assert repr(c) == "GarminPersonal(key=[hidden])"


def test_garmin_switch_is_off_by_default_and_checked() -> None:
    from homehub_fitness.config import FitnessConfig

    c = FitnessConfig.from_env({})
    assert (c.garmin, c.garmin_member) == ("off", None)
    assert c.garmin_key_file == Path("/run/secrets/fitness-garmin-key")
    c = FitnessConfig.from_env(
        {"HUB_FITNESS_GARMIN": "Personal", "HUB_FITNESS_GARMIN_KEY_FILE": "/run/k",
         "HUB_FITNESS_GARMIN_MEMBER": "1000004"}
    )  # fmt: skip
    assert (c.garmin, c.garmin_key_file, c.garmin_member) == ("personal", Path("/run/k"), 1000004)
    for bad in ({"HUB_FITNESS_GARMIN": "starter"}, {"HUB_FITNESS_GARMIN_MEMBER": "-1"},
                {"HUB_FITNESS_GARMIN_MEMBER": "owner"}):  # fmt: skip
        with pytest.raises(ValueError):
            FitnessConfig.from_env(bad)
