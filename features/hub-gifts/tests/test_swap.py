"""Drag and drop: two days trade everything but their number and date, in one transaction.

Days that have begun trade too; they stay given and only what they hold moves."""

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from homehub_gifts import service
from homehub_gifts.models import Calendar, Door
from tests.conftest import API, Clock, make_calendar, patch_door, picture, upload, vilnius

NOT_FOUND = {"detail": "Not Found"}


def swap(client: TestClient, cid: int, a: int, b: int, status: int = 200) -> dict[str, Any]:
    answer = client.post(f"{API}/calendars/{cid}/days/swap", json={"a": a, "b": b})
    assert answer.status_code == status, answer.text
    data: dict[str, Any] = answer.json()
    return data


def door(calendar: dict[str, Any], day: int) -> dict[str, Any]:
    found: dict[str, Any] = calendar["doors"][day - 1]
    assert found["day"] == day
    return found


CONTENT = ("gift_name", "notes", "shop", "link_url", "price_cents", "source", "source_auto")


def stored_statuses(db: Session, cid: int) -> list[str]:
    db.expire_all()
    return list(db.scalars(select(Door.status).where(Door.calendar_id == cid).order_by(Door.day)))


def test_two_days_trade_everything_but_their_number_and_date(alex: TestClient) -> None:
    cid = make_calendar(alex)["id"]
    patch_door(
        alex,
        cid,
        3,
        gift_name="Scarf",
        notes="under the pillow\nblue paper",
        shop="Market",
        price_cents=2100,
        status="arrived",
    )
    patch_door(
        alex,
        cid,
        17,
        gift_name="Book",
        link_url="https://books.example/1",
        price_cents=1500,
        status="ordered",
    )
    photo = upload(alex, cid, picture(), day=17).json()["id"]
    before = alex.get(f"{API}/calendars/{cid}").json()

    after = swap(alex, cid, 3, 17)

    three, seventeen = door(after, 3), door(after, 17)
    for field in CONTENT:
        assert three[field] == door(before, 17)[field], field
        assert seventeen[field] == door(before, 3)[field], field
    assert (three["status"], seventeen["status"]) == ("ordered", "arrived")
    # The photo follows the gift and is still served.
    assert (three["photo_id"], seventeen["photo_id"]) == (photo, None)
    assert alex.get(f"{API}/calendars/{cid}/photos/{photo}").status_code == 200
    # Number and date stay; the default buy-by date follows the new date.
    assert (three["day"], three["date"], seventeen["date"]) == (3, "2026-12-03", "2026-12-17")
    assert three["buy_by_auto"] and seventeen["buy_by_auto"]
    assert three["buy_by"] == "2026-11-26"  # an online order (it has a link): 7 days before
    assert seventeen["buy_by"] == "2026-12-15"  # in a shop: 2 days
    # Every other day is untouched.
    for day in set(range(1, 25)) - {3, 17}:
        assert door(after, day) == door(before, day)
    assert after["summary"] == before["summary"]


def test_the_same_swap_again_undoes_it(alex: TestClient) -> None:
    cid = make_calendar(alex)["id"]
    patch_door(alex, cid, 5, gift_name="Tea", buy_by="2026-12-01", price_cents=900)
    upload(alex, cid, picture(), day=5)
    before = alex.get(f"{API}/calendars/{cid}").json()
    swap(alex, cid, 5, 9)
    after = swap(alex, cid, 9, 5)
    assert after["doors"] == before["doors"]


def test_any_order_by_repeated_pair_swaps(alex: TestClient) -> None:
    """Shuffle days 4..9 into any order with swaps alone; nothing is lost or doubled."""
    cid = make_calendar(alex)["id"]
    for day in range(4, 10):
        patch_door(alex, cid, day, gift_name=f"Gift {day}", price_cents=day * 100)
    wanted = [9, 4, 8, 5, 7, 6]  # the gift each of days 4..9 should end up with
    current = list(range(4, 10))
    for slot, gift in enumerate(wanted):
        here = current.index(gift)
        if here != slot:
            swap(alex, cid, 4 + slot, 4 + here)
            current[slot], current[here] = current[here], current[slot]
    calendar = alex.get(f"{API}/calendars/{cid}").json()
    got = [door(calendar, day)["gift_name"] for day in range(4, 10)]
    assert got == [f"Gift {g}" for g in wanted]
    assert calendar["summary"]["planned_cents"] == sum(day * 100 for day in range(4, 10))


def test_an_own_buy_by_after_the_new_day_goes_back_to_the_default(alex: TestClient) -> None:
    cid = make_calendar(alex)["id"]
    patch_door(alex, cid, 20, gift_name="Late one", buy_by="2026-12-15")
    patch_door(alex, cid, 21, gift_name="Early one", buy_by="2026-12-02")
    after = swap(alex, cid, 20, 6)
    six, twenty = door(after, 6), door(after, 20)
    # Dec 15 is after Dec 6: back to the default (2 days before, in a shop).
    assert (six["gift_name"], six["buy_by"], six["buy_by_auto"]) == ("Late one", "2026-12-04", True)
    assert twenty["gift_name"] is None and twenty["buy_by_auto"]
    # A date that still fits the new day is kept, the day itself included.
    after = swap(alex, cid, 21, 2)
    assert (door(after, 2)["buy_by"], door(after, 2)["buy_by_auto"]) == ("2026-12-02", False)


def test_ideas_used_for_a_day_follow_it(alex: TestClient) -> None:
    cid = make_calendar(alex)["id"]
    ideas = f"{API}/calendars/{cid}/ideas"
    first = alex.post(ideas, json={"text": "Tea pot"}).json()["id"]
    second = alex.post(ideas, json={"text": "Mug"}).json()["id"]
    alex.post(f"{ideas}/{first}/use", json={"day": 4})
    alex.post(f"{ideas}/{second}/use", json={"day": 11})
    swap(alex, cid, 4, 11)
    used = {idea["id"]: idea["used_day"] for idea in alex.get(ideas).json()}
    assert used == {first: 11, second: 4}
    swap(alex, cid, 11, 12)
    used = {idea["id"]: idea["used_day"] for idea in alex.get(ideas).json()}
    assert used == {first: 12, second: 4}


# ------------------------------------------------------------------ days that have begun
#
# A day that has begun is given and stays given, but a different gift may have been handed over:
# the swap moves what the two days hold and leaves both statuses where they are.


def plan_scarf_and_book(alex: TestClient, cid: int) -> None:
    """Day 3: a scarf from the market. Day 5: a book that is at home already, with a photo."""
    patch_door(
        alex,
        cid,
        3,
        gift_name="Scarf",
        notes="under the pillow",
        shop="Market",
        price_cents=2100,
        status="wrapped",
    )
    patch_door(
        alex,
        cid,
        5,
        gift_name="Book",
        link_url="https://books.example/1",
        price_cents=1500,
        status="arrived",
    )


@pytest.mark.parametrize("order", [(3, 5), (5, 3)])
def test_a_begun_day_trades_its_gift_with_an_open_day_and_stays_given(
    alex: TestClient, clock: Clock, order: tuple[int, int]
) -> None:
    cid = make_calendar(alex)["id"]
    plan_scarf_and_book(alex, cid)
    photo = upload(alex, cid, picture(), day=5).json()["id"]
    clock.set(vilnius(12, 3, 9))  # day 3 has begun; the book was handed over on it
    before = alex.get(f"{API}/calendars/{cid}").json()
    assert (door(before, 3)["status"], door(before, 5)["status"]) == ("given", "arrived")

    after = swap(alex, cid, *order)

    three, five = door(after, 3), door(after, 5)
    for field in CONTENT:
        assert three[field] == door(before, 5)[field], field
        assert five[field] == door(before, 3)[field], field
    assert (three["gift_name"], five["gift_name"]) == ("Book", "Scarf")
    # No status moves: day 3 is done, and day 5 keeps the stage it had reached.
    assert (three["status"], five["status"]) == ("given", "arrived")
    assert (three["photo_id"], five["photo_id"]) == (photo, None)
    # Numbers and dates stay.
    assert (three["date"], five["date"]) == ("2026-12-03", "2026-12-05")
    for day in set(range(1, 25)) - {3, 5}:
        assert door(after, day) == door(before, day)
    # Today's line follows the gift that is on today's day now.
    assert after["today"]["give"]["gift_name"] == "Book"
    assert after["today"]["give"]["status"] == "given"
    # The same swap again puts everything back.
    assert swap(alex, cid, *order)["doors"] == before["doors"]


def test_two_begun_days_trade_and_both_stay_given(alex: TestClient, clock: Clock) -> None:
    cid = make_calendar(alex)["id"]
    patch_door(alex, cid, 1, gift_name="Socks", price_cents=1200, status="wrapped")
    patch_door(alex, cid, 2, gift_name="Tea", price_cents=900, status="to_buy")
    clock.set(vilnius(12, 3, 9))
    before = alex.get(f"{API}/calendars/{cid}").json()

    after = swap(alex, cid, 1, 2)

    one, two = door(after, 1), door(after, 2)
    assert (one["gift_name"], one["price_cents"], one["status"]) == ("Tea", 900, "given")
    assert (two["gift_name"], two["price_cents"], two["status"]) == ("Socks", 1200, "given")
    assert after["summary"] == before["summary"]
    assert swap(alex, cid, 2, 1)["doors"] == before["doors"]


def test_a_begun_day_without_a_gift_takes_one_and_stays_given(
    alex: TestClient, clock: Clock
) -> None:
    cid = make_calendar(alex)["id"]
    patch_door(alex, cid, 6, gift_name="Tea", price_cents=900, status="to_buy")
    clock.set(vilnius(12, 2, 9))
    after = swap(alex, cid, 2, 6)
    two, six = door(after, 2), door(after, 6)
    assert (two["gift_name"], two["status"]) == ("Tea", "given")
    assert (six["gift_name"], six["price_cents"], six["status"]) == (None, None, "to_buy")
    assert after["summary"]["given_count"] == 1 and after["summary"]["to_buy_count"] == 0


def test_open_days_still_trade_their_status_while_others_have_begun(
    alex: TestClient, clock: Clock
) -> None:
    cid = make_calendar(alex)["id"]
    patch_door(alex, cid, 3, gift_name="Scarf")
    patch_door(alex, cid, 4, gift_name="Candle", status="ordered")
    patch_door(alex, cid, 24, gift_name="Watch", status="to_buy")
    clock.set(vilnius(12, 3, 0, 0))  # day 3 has just begun
    after = swap(alex, cid, 4, 24)
    assert (door(after, 4)["gift_name"], door(after, 4)["status"]) == ("Watch", "to_buy")
    assert (door(after, 24)["gift_name"], door(after, 24)["status"]) == ("Candle", "ordered")
    assert door(after, 3)["status"] == "given"


def spent_on(calendar: dict[str, Any]) -> int:
    """What the doors say was spent: every price on a day that is ordered or later, once."""
    bought = ("ordered", "arrived", "wrapped", "given")
    return sum(d["price_cents"] or 0 for d in calendar["doors"] if d["status"] in bought)


def test_money_is_counted_once_after_swaps_with_begun_days(alex: TestClient, clock: Clock) -> None:
    cid = make_calendar(alex, budget_cents=10000)["id"]
    plan_scarf_and_book(alex, cid)  # 21.00 wrapped, 15.00 arrived
    patch_door(alex, cid, 1, gift_name="Socks", price_cents=1200, status="wrapped")
    patch_door(alex, cid, 8, gift_name="Tea", price_cents=900, status="to_buy")
    clock.set(vilnius(12, 3, 9))
    before = alex.get(f"{API}/calendars/{cid}").json()
    assert (before["summary"]["planned_cents"], before["summary"]["spent_cents"]) == (5700, 4800)

    # Given and bought, given and given: both gifts are paid for before and after, so no number
    # moves.
    for a, b in ((3, 5), (1, 3)):
        after = swap(alex, cid, a, b)
        assert after["summary"] == before["summary"]
        assert spent_on(after) == 4800
        assert swap(alex, cid, a, b)["doors"] == before["doors"]

    # Given and not bought yet: the tea (9.00) is the one that was given, and the socks (12.00)
    # wait on day 8 as "to buy". The plan is the same money; nothing is counted twice or lost.
    after = swap(alex, cid, 1, 8)
    assert (door(after, 1)["gift_name"], door(after, 1)["status"]) == ("Tea", "given")
    assert (door(after, 8)["gift_name"], door(after, 8)["status"]) == ("Socks", "to_buy")
    summary = after["summary"]
    assert summary["planned_cents"] == 5700
    assert summary["spent_cents"] == spent_on(after) == 4800 - 1200 + 900
    assert (summary["planned_count"], summary["given_count"], summary["to_buy_count"]) == (4, 2, 1)
    assert sorted(d["price_cents"] for d in after["doors"] if d["price_cents"]) == [
        900,
        1200,
        1500,
        2100,
    ]
    # And back: the first numbers again.
    assert swap(alex, cid, 8, 1)["summary"] == before["summary"]


def test_a_swap_does_not_give_or_reopen_a_day(alex: TestClient, clock: Clock, db: Session) -> None:
    """Auto-complete is untouched: a day is given when its own date comes, swap or no swap."""
    cid = make_calendar(alex)["id"]
    plan_scarf_and_book(alex, cid)
    clock.set(vilnius(12, 3, 9))
    swap(alex, cid, 3, 5)
    assert stored_statuses(db, cid)[:5] == ["given", "given", "given", "idea", "arrived"]
    # The open day still changes by hand; the begun one does not.
    assert patch_door(alex, cid, 5, status="wrapped")["status"] == "wrapped"
    assert patch_door(alex, cid, 3, status="idea")["status"] == "given"
    clock.set(vilnius(12, 5, 0, 0))
    calendar = alex.get(f"{API}/calendars/{cid}").json()
    assert (door(calendar, 5)["gift_name"], door(calendar, 5)["status"]) == ("Scarf", "given")
    assert stored_statuses(db, cid)[:6] == ["given"] * 5 + ["idea"]


def test_a_day_that_began_since_the_last_read_is_stored_as_given(
    alex: TestClient, clock: Clock, db: Session
) -> None:
    """Midnight between the calendar guard and the swap itself: the swap settles the day."""
    cid = make_calendar(alex)["id"]
    plan_scarf_and_book(alex, cid)
    clock.set(vilnius(12, 3, 0, 0))  # nothing has read the calendar since
    calendar = db.get(Calendar, cid)
    assert calendar is not None
    service.swap_days(db, calendar, 3, 5)
    db.commit()
    assert stored_statuses(db, cid)[2:5] == ["given", "idea", "arrived"]
    names = db.scalars(select(Door.gift_name).where(Door.calendar_id == cid).order_by(Door.day))
    assert list(names)[2:5] == ["Book", None, "Scarf"]


def test_an_own_buy_by_after_a_begun_day_goes_back_to_the_default(
    alex: TestClient, clock: Clock
) -> None:
    cid = make_calendar(alex)["id"]
    patch_door(alex, cid, 3, gift_name="Scarf", buy_by="2026-11-30")
    patch_door(alex, cid, 9, gift_name="Book", buy_by="2026-12-07")
    clock.set(vilnius(12, 3, 9))
    after = swap(alex, cid, 3, 9)
    three, nine = door(after, 3), door(after, 9)
    assert (three["gift_name"], three["buy_by"], three["buy_by_auto"]) == (
        "Book",
        "2026-12-01",
        True,
    )
    assert (nine["gift_name"], nine["buy_by"], nine["buy_by_auto"]) == (
        "Scarf",
        "2026-11-30",
        False,
    )


def test_ideas_follow_a_swap_with_a_begun_day(alex: TestClient, clock: Clock) -> None:
    cid = make_calendar(alex)["id"]
    ideas = f"{API}/calendars/{cid}/ideas"
    first = alex.post(ideas, json={"text": "Tea pot"}).json()["id"]
    second = alex.post(ideas, json={"text": "Mug"}).json()["id"]
    alex.post(f"{ideas}/{first}/use", json={"day": 2})
    alex.post(f"{ideas}/{second}/use", json={"day": 11})
    clock.set(vilnius(12, 3, 9))
    swap(alex, cid, 2, 11)
    used = {idea["id"]: idea["used_day"] for idea in alex.get(ideas).json()}
    assert used == {first: 11, second: 2}


@pytest.mark.parametrize(
    "body",
    [
        {"a": 3, "b": 3},
        {"a": 0, "b": 3},
        {"a": 3, "b": 32},
        {"a": 3},
        {"a": "x", "b": 3},
        {"a": 3, "b": 4, "c": 5},
    ],
)
def test_bad_swaps_are_refused(alex: TestClient, body: dict[str, Any]) -> None:
    cid = make_calendar(alex)["id"]
    assert alex.post(f"{API}/calendars/{cid}/days/swap", json=body).status_code == 422


def test_a_day_past_the_end_is_a_404_and_nothing_moves(alex: TestClient) -> None:
    cid = make_calendar(alex, days=12)["id"]
    patch_door(alex, cid, 5, gift_name="Tea")
    before = alex.get(f"{API}/calendars/{cid}").json()
    answer = alex.post(f"{API}/calendars/{cid}/days/swap", json={"a": 5, "b": 20})
    assert (answer.status_code, answer.json()) == (404, NOT_FOUND)
    assert alex.get(f"{API}/calendars/{cid}").json() == before


def test_another_givers_calendar_is_a_404_and_untouched(alex: TestClient, sam: TestClient) -> None:
    cid = make_calendar(alex)["id"]
    patch_door(alex, cid, 5, gift_name="Tea")
    before = alex.get(f"{API}/calendars/{cid}").json()
    for target in (cid, 987654):
        answer = sam.post(f"{API}/calendars/{target}/days/swap", json={"a": 5, "b": 6})
        assert (answer.status_code, answer.json()) == (404, NOT_FOUND)
    assert alex.get(f"{API}/calendars/{cid}").json() == before
    # Sam's own calendar cannot reach Alex's photo by swapping either.
    photo = upload(alex, cid, picture(), day=5).json()["id"]
    sams = make_calendar(sam)["id"]
    swap(sam, sams, 5, 6)
    assert sam.get(f"{API}/calendars/{sams}/photos/{photo}").status_code == 404
