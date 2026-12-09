"""Garmin's Personal API data becomes the same activity a sent file gives (pure:
no database). Summaries are ``tests/outbound/garmin_fake``'s,
files ``tests/fit_builder``'s; every number is made up."""

from dataclasses import asdict
from datetime import date, datetime
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from homehub_fitness.engine import device as dev
from homehub_fitness.services import devices
from homehub_fitness.services.devices import FitRefused
from tests import fit_builder as fb
from tests.outbound.garmin_fake import day_summary, hrv, sleep, summary

START = datetime(2026, 11, 30, 6, 0)  # naive UTC
FIT = fb.strength(START)
ZIP = fb.zipped(("123_ACTIVITY.fit", FIT))


def test_summary_without_a_file_gives_totals_and_zones() -> None:
    a = devices.activity_from_garmin(summary(123, START))
    assert (a.sport, a.started_at, a.duration_s, a.elapsed_s) == ("strength", START, 3120, 3132)
    assert (a.avg_hr, a.max_hr, a.kcal) == (118, 156, 310)
    assert a.zones == (240, 900, 1200, 480, 120)
    assert (a.aerobic_te, a.anaerobic_te, a.load) == (2.4, 1.1, 62)
    assert a.sets == () and a.sets_n == 0  # only the file has set times
    assert a.device == "Garmin device"  # the summary names no model
    assert devices.garmin_id(summary(123, START)) == 123


def test_file_from_the_api_gives_the_same_activity_as_an_upload() -> None:
    activity, external_id, why = devices.read_garmin(summary(123, START), ZIP)
    uploaded, _digest = devices.read_upload(ZIP)
    assert activity == uploaded and why is None
    assert external_id == "garmin:123"
    assert activity.device == "Garmin Forerunner 265" and activity.sets_n == 4


def test_a_refused_or_strange_file_falls_back_to_the_summary() -> None:
    s = summary(123, START)
    from_json = devices.activity_from_garmin(s)
    assert devices.read_garmin(s, b"PK\x03\x04broken") == (from_json, "garmin:123", "bad_zip")
    other = fb.zipped(("x.fit", fb.strength(datetime(2026, 11, 29, 6, 0))))
    assert devices.read_garmin(s, other) == (from_json, "garmin:123", "mismatch")
    assert devices.read_garmin(s, None) == (from_json, "garmin:123", None)
    with pytest.raises(FitRefused):
        devices.read_garmin(summary(0, START), ZIP)  # no id of its own: not taken


def test_the_sport_is_ours() -> None:
    assert devices.garmin_type(summary(1, START)) == "strength"
    assert devices.garmin_type(summary(1, START, type_key="treadmill_running")) == "run"
    assert devices.garmin_type(summary(1, START, type_key="<b>made up</b>")) == "other"
    assert devices.garmin_type(summary(1, START, activityType="strength_training")) == "other"
    # the file's sport would say "training": the summary's word wins (a file's free text never)
    run = fb.zipped(("r.fit", fb.run(START)))
    activity, _, _ = devices.read_garmin(summary(1, START, type_key="running"), run)
    assert activity.sport == "run"


def test_times() -> None:
    s = summary(1, START)
    assert devices.garmin_start(s) == START
    assert devices.garmin_start(s | {"startTimeGMT": None}) == START  # from beginTimestamp
    assert devices.garmin_start(s | {"startTimeGMT": "2026-11-30T08:00:00+02:00"}) == START
    assert devices.garmin_start({"startTimeGMT": "1970-01-01 00:00:00"}) is None
    assert devices.garmin_start({"startTimeGMT": "x" * 500}) is None
    with pytest.raises(FitRefused, match="no_session"):
        devices.activity_from_garmin(s | {"duration": None, "elapsedDuration": None})
    with pytest.raises(FitRefused, match="no_session"):
        devices.activity_from_garmin(s | {"duration": 3 * 86400.0})


def test_positions_names_and_free_text_are_never_kept() -> None:
    s = summary(123, START)
    kept = repr(asdict(devices.activity_from_garmin(s)))
    for value in ("54.68", "25.27", "Secret gym", "Made Up Person", "madeupperson",
                  "Made-up Street", "free text", "BENCH_PRESS"):  # fmt: skip
        assert value not in kept


def test_numbers_are_range_checked() -> None:
    s = summary(1, START, averageHR=400.0, maxHR="156", calories=float("nan"),
                aerobicTrainingEffect=9.0, activityTrainingLoad=-5.0, hrTimeInZone_3=-60.0,
                movingDuration=999_999.0)  # fmt: skip
    a = devices.activity_from_garmin(s)
    assert (a.avg_hr, a.max_hr, a.kcal, a.aerobic_te, a.load, a.moving_s) == (None,) * 6
    assert a.zones == (240, 900, 0, 480, 120)
    assert devices.activity_from_garmin(s | {"averageHR": True}).avg_hr is None


VALUES = st.one_of(
    st.none(), st.booleans(), st.integers(-(2**70), 2**70), st.floats(allow_nan=True),
    st.text(max_size=20), st.just([1, 2]),
    st.fixed_dictionaries({"typeKey": st.sampled_from(["strength_training", "running", "x"])}),
)  # fmt: skip
FIELDS = ["activityId", "startTimeGMT", "beginTimestamp", "activityType", "duration",
          "elapsedDuration", "movingDuration", "calories", "averageHR", "maxHR",
          "aerobicTrainingEffect", "anaerobicTrainingEffect", "activityTrainingLoad",
          "manufacturer", *(f"hrTimeInZone_{n}" for n in range(1, 6))]  # fmt: skip


@given(st.dictionaries(st.sampled_from(FIELDS), VALUES), st.booleans())
def test_hostile_summaries_never_crash(changes: dict[str, Any], keep_rest: bool) -> None:
    s = summary(9, START) | changes if keep_rest else changes
    try:
        a, external_id, _ = devices.read_garmin(s)
    except FitRefused as exc:
        assert exc.reason == "no_session"
        return
    assert external_id.startswith("garmin:") and len(external_id) <= 64
    assert 1 <= a.duration_s <= a.elapsed_s <= devices.MAX_DURATION_S
    assert 2010 <= a.started_at.year <= 2100
    for hr in (a.avg_hr, a.max_hr):
        assert hr is None or 25 <= hr <= 250
    assert a.zones is None or (len(a.zones) == 5 and all(z >= 0 for z in a.zones))
    assert a.sport in dev.SPORT_WORDS and a.sets == ()


def test_day_values_are_range_checked() -> None:
    day = date(2026, 11, 30)
    raw = {"sleep": sleep(day, 402), "hrv": hrv(day, 48)["hrvSummary"], "summary": day_summary(day)}
    assert devices.day_values(raw) == {
        "sleep_min": 402, "hrv_ms": 48, "resting_hr": 52, "body_battery_high": 81,
        "body_battery_low": 22, "stress_avg": 31,
    }  # fmt: skip
    odd = {"sleep": {"sleepTimeSeconds": -5}, "hrv": {"lastNightAvg": "48"},
           "summary": day_summary(day, resting=None, averageStressLevel=-1,
                                  bodyBatteryHighestValue=180)}  # fmt: skip
    assert devices.day_values(odd) == {
        "sleep_min": None, "hrv_ms": None, "resting_hr": None, "body_battery_high": None,
        "body_battery_low": 22, "stress_avg": None,
    }  # fmt: skip
    assert set(devices.day_values({}).values()) == {None}
    assert set(devices.day_values({"sleep": "x", "hrv": 3, "summary": []}).values()) == {None}
