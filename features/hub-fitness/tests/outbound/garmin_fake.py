"""A fake Garmin Personal API on ``httpx.MockTransport``.

The paths, field names and shapes are Garmin's own (the OpenAPI file of the Personal API's
Swagger page, read 2026-11-30; ``garmin_shapes.json`` keeps the names the code reads); every
value is made up. Nothing reaches the network: the session socket guard stays on. The fake
answers the token exchange with a made-up JWT, records every request, and can be told to
answer a path with any status, header or body.
"""

import base64
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx

from homehub_fitness.outbound import garmin_personal as gp

KEY = "made-up-garmin-key-0123456789abcdef"  # never a real key
HOST = gp.HOST


def jwt(exp: float, marker: str = "t1") -> str:
    """A token shaped like Garmin's (a JWT; the signature is nonsense: nobody checks it here)."""

    def part(obj: dict[str, Any]) -> str:
        return base64.urlsafe_b64encode(json.dumps(obj).encode()).decode().rstrip("=")

    return f"{part({'alg': 'RS256'})}.{part({'exp': int(exp), 'jti': marker})}.c2lnbmF0dXJl"


def gmt(at: datetime) -> str:
    return at.strftime("%Y-%m-%d %H:%M:%S")


def summary(
    activity_id: int,
    start: datetime,
    *,
    seconds: float = 3120.0,
    type_key: str = "strength_training",
    **over: Any,
) -> dict[str, Any]:
    """A ``SummarizedActivityDTO`` with made-up numbers, and the fields that must never be
    kept: a name, places, coordinates, the owner's names."""
    local = start + timedelta(hours=2)
    out: dict[str, Any] = {
        "activityId": activity_id,
        "activityName": "Secret gym session name",
        "description": "free text the bot must never keep",
        "startTimeLocal": gmt(local),
        "startTimeGMT": gmt(start),
        "beginTimestamp": int(start.replace(tzinfo=UTC).timestamp() * 1000),
        "activityType": {"typeId": 13, "typeKey": type_key, "parentTypeId": 29},
        "duration": seconds,
        "elapsedDuration": seconds + 12.5,
        "movingDuration": None,
        "calories": 310.0,
        "averageHR": 118.0,
        "maxHR": 156.0,
        "hrTimeInZone_1": 240.0,
        "hrTimeInZone_2": 900.0,
        "hrTimeInZone_3": 1200.0,
        "hrTimeInZone_4": 480.0,
        "hrTimeInZone_5": 120.0,
        "aerobicTrainingEffect": 2.4,
        "anaerobicTrainingEffect": 1.1,
        "activityTrainingLoad": 62.3,
        "totalSets": 14,
        "activeSets": 14,
        "totalReps": 120,
        "differenceBodyBattery": -9,
        "manufacturer": "GARMIN",
        "startLatitude": 54.687157,
        "startLongitude": 25.279652,
        "endLatitude": 54.687158,
        "endLongitude": 25.279653,
        "locationName": "Made-up Street 1",
        "ownerFullName": "Made Up Person",
        "ownerDisplayName": "madeupperson",
        "summarizedExerciseSets": [
            {"category": "BENCH_PRESS", "subCategory": None, "reps": 24, "volume": 1440000,
             "duration": 126000.0, "sets": 3, "maxWeight": 60000},
        ],
    }  # fmt: skip
    out.update(over)
    return out


def sleep(day: date, minutes: int | None) -> dict[str, Any]:
    """A ``DailySleepDTO`` (``sleepTimeSeconds`` missing: the watch has not synced yet)."""
    out: dict[str, Any] = {"id": 77, "userProfilePK": 1, "calendarDate": day.isoformat()}
    if minutes is not None:
        out |= {"sleepTimeSeconds": minutes * 60, "deepSleepSeconds": 3600, "avgHeartRate": 51.0}
    return out


def hrv(day: date, ms: int | None) -> dict[str, Any]:
    """An ``HrvChartDTO``."""
    return {
        "userProfilePk": 1,
        "hrvSummary": {"calendarDate": day.isoformat(), "weeklyAvg": 50, "lastNightAvg": ms,
                       "status": "BALANCED", "feedbackPhrase": "made up"},
        "hrvReadings": [{"hrvValue": 47, "readingTimeGMT": "2026-11-30T01:00:00.0"}],
    }  # fmt: skip


def day_summary(day: date, resting: int | None = 52, **over: Any) -> dict[str, Any]:
    """A ``UserDailySummaryDto``."""
    out: dict[str, Any] = {
        "calendarDate": day.isoformat(), "restingHeartRate": resting,
        "bodyBatteryHighestValue": 81, "bodyBatteryLowestValue": 22, "averageStressLevel": 31,
        "maxStressLevel": 90, "sleepingSeconds": 25000,
    }  # fmt: skip
    out.update(over)
    return out


Answer = Callable[[httpx.Request], httpx.Response]


@dataclass
class FakeGarmin:
    """The Personal API. ``now`` gives the wall clock (seconds) the tokens' ``exp`` count from.
    ``activities``: the list's answer; ``files``: activity id -> the zip; ``nights``: date ->
    (sleep minutes | None, HRV | None, resting heart rate | None)."""

    now: Callable[[], float]
    key: str = KEY
    activities: list[dict[str, Any]] = field(default_factory=list)
    files: dict[int, bytes] = field(default_factory=dict)
    nights: dict[date, tuple[int | None, int | None, int | None]] = field(default_factory=dict)
    requests: list[httpx.Request] = field(default_factory=list)
    scripted: dict[str, list[Answer]] = field(default_factory=dict)  # path start -> answers
    tokens: list[str] = field(default_factory=list)

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        for start, answers in self.scripted.items():
            if path.startswith(start) and answers:
                return answers.pop(0)(request)
        if request.url.host != HOST:
            return httpx.Response(200, text="not garmin")
        if path == gp.TOKEN_PATH:
            if (
                request.method != "POST"
                or request.headers.get("authorization") != f"ApiKey {self.key}"
            ):
                return httpx.Response(401, text=f"bad key {request.headers.get('authorization')}")
            token = jwt(self.now() + 24 * 3600, marker=f"t{len(self.tokens) + 1}")
            self.tokens.append(token)
            return httpx.Response(200, text=token)
        auth = request.headers.get("authorization", "")
        if not self.tokens or auth != f"Bearer {self.tokens[-1]}":
            return httpx.Response(401, text="token refused: " + auth)
        if path == gp.ACTIVITIES_PATH:
            return httpx.Response(200, json=self.activities)
        if path.startswith("/download-service/files/activity/"):
            activity_id = int(path.rsplit("/", 1)[1])
            if activity_id not in self.files:
                return httpx.Response(404)
            body = self.files[activity_id]
            return httpx.Response(
                200, content=body, headers={"content-type": "application/x-zip-compressed"}
            )
        if path == gp.SLEEP_PATH:
            day = date.fromisoformat(request.url.params["date"])
            minutes = self.nights.get(day, (None, None, None))[0]
            return httpx.Response(200, json=sleep(day, minutes))
        if path.startswith("/hrv-service/hrv/"):
            day = date.fromisoformat(path.rsplit("/", 1)[1])
            ms = self.nights.get(day, (None, None, None))[1]
            return httpx.Response(204) if ms is None else httpx.Response(200, json=hrv(day, ms))
        if path == gp.SUMMARY_PATH:
            day = date.fromisoformat(request.url.params["calendarDate"])
            resting = self.nights.get(day, (None, None, None))[2]
            return httpx.Response(200, json=day_summary(day, resting))
        return httpx.Response(404)

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def answer(self, path: str, status: int, **kw: Any) -> None:
        """The next request to a path that starts with ``path`` gets this answer."""
        self.scripted.setdefault(path, []).append(lambda _r: httpx.Response(status, **kw))

    def paths(self) -> list[str]:
        """Every request as ``METHOD name``: ``POST token``, ``GET activities`` …"""
        names = {
            gp.TOKEN_PATH: "token", gp.ACTIVITIES_PATH: "activities", gp.SLEEP_PATH: "sleep",
            gp.SUMMARY_PATH: "summary",
        }  # fmt: skip
        out = []
        for r in self.requests:
            p = r.url.path
            name = names.get(p) or ("file" if p.startswith("/download-service/") else None)
            name = name or ("hrv" if p.startswith("/hrv-service/") else p)
            out.append(f"{r.method} {name}")
        return out
