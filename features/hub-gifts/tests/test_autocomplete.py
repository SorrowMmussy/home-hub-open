"""Auto-complete: a day is given once it begins (00:00 of its date in the calendar's zone).

It is stored, not only shown: the Today card, the Days grid, the Home widget, the shopping list
and the budget all read the same stored status.
"""

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from homehub_gifts.models import Door
from tests.conftest import API, Clock, make_calendar, patch_door, vilnius


def get(client: TestClient, cid: int) -> dict[str, Any]:
    answer = client.get(f"{API}/calendars/{cid}")
    assert answer.status_code == 200, answer.text
    data: dict[str, Any] = answer.json()
    return data


def statuses(calendar: dict[str, Any]) -> list[str]:
    return [door["status"] for door in calendar["doors"]]


def stored(db: Session, cid: int) -> list[str]:
    db.expire_all()
    return list(db.scalars(select(Door.status).where(Door.calendar_id == cid).order_by(Door.day)))


def plan(client: TestClient, cid: int) -> None:
    patch_door(client, cid, 2, gift_name="Tea", price_cents=900, status="to_buy")
    patch_door(client, cid, 3, gift_name="Scarf", price_cents=2100, status="wrapped")
    patch_door(client, cid, 4, gift_name="Candle", price_cents=1500, status="ordered")


def test_a_day_is_given_at_midnight_not_a_second_before(
    alex: TestClient, clock: Clock, db: Session
) -> None:
    cid = make_calendar(alex)["id"]
    plan(alex, cid)
    clock.set(vilnius(12, 2, 23, 59, 59))
    calendar = get(alex, cid)
    assert statuses(calendar)[:4] == ["given", "given", "wrapped", "ordered"]
    assert calendar["today"]["give"]["day"] == 2
    clock.set(vilnius(12, 3, 0, 0, 0))
    calendar = get(alex, cid)
    assert statuses(calendar)[:4] == ["given", "given", "given", "ordered"]
    assert set(statuses(calendar)[4:]) == {"idea"}
    assert calendar["today"]["give"] | {"status": "given", "day": 3} == calendar["today"]["give"]
    # Stored, not only shown.
    assert stored(db, cid)[:4] == ["given", "given", "given", "ordered"]


def test_midnight_is_the_calendars_own(alex: TestClient, clock: Clock) -> None:
    here = make_calendar(alex)["id"]
    there = make_calendar(alex, timezone="America/New_York")["id"]
    for cid in (here, there):
        plan(alex, cid)
    clock.set(vilnius(12, 3, 0, 30))  # Dec 3 in Vilnius, still Dec 2 (17:30) in New York
    assert statuses(get(alex, here))[2] == "given"
    assert statuses(get(alex, there))[1:3] == ["given", "wrapped"]
    clock.set(vilnius(12, 3, 7, 0))  # 00:00 on Dec 3 in New York
    assert statuses(get(alex, there))[2] == "given"


def test_the_list_and_the_widget_store_it_too(alex: TestClient, clock: Clock, db: Session) -> None:
    cid = make_calendar(alex)["id"]
    plan(alex, cid)
    clock.set(vilnius(12, 4, 8))
    assert stored(db, cid)[:4] == ["idea", "to_buy", "wrapped", "ordered"]  # nothing read yet
    cards = alex.get(f"{API}/calendars").json()
    assert stored(db, cid)[:4] == ["given"] * 4
    card = cards[0]
    assert card["today"]["give"]["status"] == "given"
    assert card["summary"]["given_count"] == 3  # named days only; day 1 has no gift
    assert card["summary"]["to_buy_count"] == 0
    # Spent counts what is given: Tea was never ticked as bought, and it is spent now.
    assert card["summary"]["spent_cents"] == 900 + 2100 + 1500


def test_it_is_idempotent(alex: TestClient, clock: Clock, db: Session) -> None:
    cid = make_calendar(alex)["id"]
    plan(alex, cid)
    clock.set(vilnius(12, 3, 9))
    first = get(alex, cid)
    stamps = list(db.scalars(select(Door.updated_at).where(Door.calendar_id == cid)))
    clock.advance(hours=1)
    assert get(alex, cid)["doors"] == first["doors"]
    db.expire_all()
    assert list(db.scalars(select(Door.updated_at).where(Door.calendar_id == cid))) == stamps


def test_later_days_still_change_by_hand_and_begun_days_stay_given(
    alex: TestClient, clock: Clock
) -> None:
    cid = make_calendar(alex)["id"]
    plan(alex, cid)
    clock.set(vilnius(12, 3, 9))
    assert patch_door(alex, cid, 4, status="wrapped")["status"] == "wrapped"
    assert patch_door(alex, cid, 5, status="given")["status"] == "given"
    assert patch_door(alex, cid, 5, status="to_buy")["status"] == "to_buy"
    # Today and earlier: other fields save, the status stays given.
    door = patch_door(alex, cid, 3, status="wrapped", notes="in the hall")
    assert (door["status"], door["notes"]) == ("given", "in the hall")
    assert alex.post(f"{API}/calendars/{cid}/doors/2/advance").json()["status"] == "given"
    assert statuses(get(alex, cid))[:5] == ["given", "given", "given", "wrapped", "to_buy"]


def test_a_calendar_that_starts_in_the_past(alex: TestClient, clock: Clock) -> None:
    clock.set(vilnius(12, 5, 12))
    created = make_calendar(alex, start_date="2026-12-01", days=10)
    assert statuses(created) == ["given"] * 5 + ["idea"] * 5
    moved = alex.patch(f"{API}/calendars/{created['id']}", json={"start_date": "2026-11-28"})
    assert statuses(moved.json()) == ["given"] * 8 + ["idea"] * 2
    after = alex.get(f"{API}/calendars/{created['id']}").json()
    assert after["today"]["phase"] == "running"


@pytest.mark.parametrize(
    ("fake", "given"),
    [("2026-12-04T23:59", 4), ("2026-12-05T00:00", 5), ("2026-12-05", 5), ("2026-11-30", 0)],
)
def test_the_fake_date_drives_it_in_test_environments(
    alex: TestClient, monkeypatch: pytest.MonkeyPatch, fake: str, given: int
) -> None:
    cid = make_calendar(alex)["id"]
    monkeypatch.setenv("HUB_ENV", "test")
    monkeypatch.setenv("GIFTS_FAKE_TODAY", fake)
    got = statuses(get(alex, cid))
    assert got == ["given"] * given + ["idea"] * (24 - given)


def test_the_fake_date_is_ignored_in_prod(
    alex: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    cid = make_calendar(alex)["id"]
    monkeypatch.setenv("GIFTS_FAKE_TODAY", "2026-12-10")  # HUB_ENV unset = prod
    assert set(statuses(get(alex, cid))) == {"idea"}  # the real (test) clock says Nov 29
