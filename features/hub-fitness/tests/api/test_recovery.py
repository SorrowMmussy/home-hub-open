"""The recovery line on Today and in the preview.

The owner's nights come from their own Garmin key (``fitness_device_days``); here they are
written straight into the table, made up: 20 ordinary nights, then a short one with a low HRV.
One sentence appears; no number of the day changes with it.
"""

from collections.abc import Iterator
from datetime import date, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select
from sqlalchemy.orm import Session, sessionmaker

from homehub_fitness.bot import render_preview
from homehub_fitness.models import DeviceDay, Member
from homehub_fitness.services.preview import Preview
from tests.conftest import TODAY

API = "/api/fitness"
LINE = (
    "Short night and HRV under your usual: the low end of the rep range is fine today "
    "(general guidance)."
)


def member_id(factory: sessionmaker[Session]) -> int:
    with factory() as db:
        found = db.scalar(select(Member.id).where(Member.core_user_id.is_not(None)))
        assert found is not None
        return found


def nights(factory: sessionmaker[Session], who: int, *, tonight: tuple[int, int, int]) -> None:
    at = datetime(2026, 11, 30, 5)
    with factory() as db:
        for k in range(1, 21):
            db.add(DeviceDay(user_id=who, date=TODAY - timedelta(days=k), sleep_min=450,
                             hrv_ms=50, resting_hr=52, fetched_at=at))  # fmt: skip
        s, h, r = tonight
        db.add(DeviceDay(user_id=who, date=TODAY, sleep_min=s, hrv_ms=h, resting_hr=r,
                         fetched_at=at))  # fmt: skip
        db.commit()


def drop_nights(factory: sessionmaker[Session]) -> None:
    with factory() as db:
        db.execute(delete(DeviceDay))
        db.commit()


@pytest.fixture
def owner(ready: TestClient, factory: sessionmaker[Session]) -> Iterator[int]:
    assert ready.put(f"{API}/devices/watch", json={"on": True}).status_code == 200
    yield member_id(factory)


def without(body: dict[str, Any], key: str = "recovery") -> dict[str, Any]:
    return {k: v for k, v in body.items() if k != key}


def test_recovery_line_on_today_and_in_the_preview(
    ready: TestClient, factory: sessionmaker[Session], owner: int
) -> None:
    assert ready.get(f"{API}/today").json()["recovery"] is None  # no nights: nothing said
    nights(factory, owner, tonight=(300, 40, 52))
    today = ready.get(f"{API}/today").json()
    assert today["recovery"] == LINE
    preview = ready.get(f"{API}/workouts/preview", params={"date": TODAY.isoformat()}).json()
    assert preview["state"] == "planned" and preview["recovery"] == LINE
    tomorrow = ready.get(f"{API}/workouts/preview").json()  # tomorrow's night is not known
    assert tomorrow.get("recovery") is None


def test_recovery_line_changes_no_target(
    ready: TestClient, factory: sessionmaker[Session], owner: int
) -> None:
    day = {"date": TODAY.isoformat()}
    plain = (
        ready.get(f"{API}/today").json(),
        ready.get(f"{API}/workouts/preview", params=day).json(),
        ready.get(f"{API}/workouts/plan", params=day).json(),
        ready.get(f"{API}/targets").json(),
    )
    nights(factory, owner, tonight=(300, 40, 70))
    told = (
        ready.get(f"{API}/today").json(),
        ready.get(f"{API}/workouts/preview", params=day).json(),
        ready.get(f"{API}/workouts/plan", params=day).json(),
        ready.get(f"{API}/targets").json(),
    )
    assert told[0]["recovery"] and told[1]["recovery"]
    assert without(told[0]) == without(plain[0])  # targets, meals, the session: all the same
    assert without(told[1]) == without(plain[1])  # every set, rep and weight of the preview
    assert told[2:] == plain[2:]


def test_no_line_with_the_switch_off_or_for_another_day(
    ready: TestClient, factory: sessionmaker[Session], owner: int
) -> None:
    nights(factory, owner, tonight=(300, 40, 70))
    yesterday = (TODAY - timedelta(days=1)).isoformat()
    assert ready.get(f"{API}/today", params={"date": yesterday}).json()["recovery"] is None
    ready.put(f"{API}/devices/watch", json={"on": False})
    assert ready.get(f"{API}/today").json()["recovery"] is None
    drop_nights(factory)


def test_the_telegram_preview_shows_the_line() -> None:
    p = Preview(date(2026, 11, 30), "Upper A", 55, "some", False, (), recovery=LINE)
    text = render_preview.summary(p, date(2026, 11, 30))
    assert f"<i>{LINE}</i>" in text
    assert (
        "<i>"
        not in render_preview.summary(
            Preview(date(2026, 11, 30), "Upper A", 55, "some", False, ()), date(2026, 11, 30)
        ).split("\n\n")[0]
    )
