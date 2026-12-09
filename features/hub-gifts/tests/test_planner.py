"""The planner: calendars, days, buy-by dates, the Today block, the shopping tick, ideas."""

from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.conftest import API, Clock, make_calendar, patch_door, vilnius

GIFT = {
    "gift_name": "Wool scarf",
    "notes": "under the pillow\nwrap in the blue paper",
    "shop": "Corner shop",
    "price_cents": 2499,
    "status": "to_buy",
}


def get(client: TestClient, cid: int) -> dict[str, Any]:
    response = client.get(f"{API}/calendars/{cid}")
    assert response.status_code == 200, response.text
    data: dict[str, Any] = response.json()
    return data


def test_create_gives_24_empty_days_with_defaults(alex: TestClient) -> None:
    calendar = make_calendar(alex, start_date=None)
    assert calendar["start_date"] == "2026-12-01"  # the clock says November 29, 2026
    assert (calendar["year"], calendar["days"]) == (2026, 24)
    assert calendar["timezone"] == "Europe/Vilnius"
    assert calendar["status"] == "active"
    assert [door["day"] for door in calendar["doors"]] == list(range(1, 25))
    assert calendar["doors"][0] == {
        "day": 1,
        "date": "2026-12-01",
        "gift_name": None,
        "notes": None,
        "shop": None,
        "link_url": None,
        "price_cents": None,
        "source": "shop",
        "source_auto": True,
        "buy_by": "2026-11-29",
        "buy_by_auto": True,
        "status": "idea",
        "photo_id": None,
    }
    assert calendar["summary"] == {
        "planned_count": 0,
        "given_count": 0,
        "to_buy_count": 0,
        "planned_cents": 0,
        "spent_cents": 0,
        "ends_on": "2026-12-24",
    }
    # Nothing of the old "digital gift" is left in the payload.
    gone = {"share", "recipient_language", "theme", "intro_message", "finale_message"}
    assert not gone & set(calendar)
    assert not {"kind", "message", "title", "riddle_answer", "unlocks_at"} & set(
        calendar["doors"][0]
    )


def test_default_start_after_christmas_is_next_december(alex: TestClient, clock: Clock) -> None:
    clock.set(vilnius(12, 27, 9))
    assert make_calendar(alex, start_date=None)["start_date"] == "2027-12-01"


def test_stored_timestamps_say_they_are_utc(alex: TestClient) -> None:
    calendar = make_calendar(alex)
    assert calendar["created_at"] == "2026-11-29T10:00:00Z"
    assert calendar["updated_at"] == "2026-11-29T10:00:00Z"


def test_today_is_the_calendars_day_not_the_servers(alex: TestClient, clock: Clock) -> None:
    clock.set(vilnius(12, 2, 0, 30))  # still December 1 in New York, already December 2 in Vilnius
    here = make_calendar(alex)
    there = make_calendar(alex, timezone="America/New_York")
    assert here["today"]["local_date"] == "2026-12-02"
    assert here["today"]["give"]["day"] == 2
    assert there["today"]["local_date"] == "2026-12-01"
    assert there["today"]["give"]["day"] == 1


def test_list_shows_cards_without_doors(alex: TestClient) -> None:
    make_calendar(alex, title="For Robin")
    make_calendar(alex, title="For Kim", start_date="2027-12-01")
    cards = alex.get(f"{API}/calendars").json()
    assert [card["title"] for card in cards] == ["For Kim", "For Robin"]
    assert all("doors" not in card for card in cards)
    assert all("today" in card and "summary" in card for card in cards)


def test_autosave_changes_only_the_fields_sent(alex: TestClient) -> None:
    cid = make_calendar(alex)["id"]
    patch_door(alex, cid, 3, gift_name="Wool scarf")
    door = patch_door(alex, cid, 3, **{k: v for k, v in GIFT.items() if k != "gift_name"})
    assert {key: door[key] for key in GIFT} == GIFT
    cleared = patch_door(alex, cid, 3, notes="  ", shop=None)
    assert cleared["notes"] is None and cleared["shop"] is None
    assert cleared["gift_name"] == "Wool scarf"
    assert alex.get(f"{API}/calendars/{cid}/doors/3").json() == cleared


@pytest.mark.parametrize(
    "body",
    [
        {"status": "lost"},
        {"status": "ready"},
        {"status": None},
        {"source": "post"},
        {"price_cents": -1},
        {"buy_by": "soon"},
        {"link_url": "javascript:alert(1)"},
        {"link_url": "ftp://shop.example"},
        {"gift_name": "x" * 121},
        {"photo_id": 999},
        {"owner_user_id": 2},
        {"day": 4},
        {"kind": "riddle"},
        {"message": "for them"},
        {"riddle_answer": "snow"},
    ],
)
def test_door_patch_rejects_bad_input(alex: TestClient, body: dict[str, Any]) -> None:
    cid = make_calendar(alex)["id"]
    assert alex.patch(f"{API}/calendars/{cid}/doors/1", json=body).status_code == 422


def test_text_is_cleaned(alex: TestClient) -> None:
    cid = make_calendar(alex)["id"]
    door = patch_door(
        alex, cid, 1, gift_name="  Two\twords \x00 here\n", notes="line one\r\nline two\x07  "
    )
    assert door["gift_name"] == "Two words here"
    assert door["notes"] == "line one\nline two"


# ------------------------------------------------------------------------------- buy-by


def test_buy_by_follows_the_source_until_the_owner_sets_it(alex: TestClient) -> None:
    cid = make_calendar(alex)["id"]
    shop = patch_door(alex, cid, 10, gift_name="Candle")
    assert (shop["source"], shop["buy_by"], shop["buy_by_auto"]) == ("shop", "2026-12-08", True)
    # A link makes it an online order: seven days of lead time.
    online = patch_door(alex, cid, 10, link_url="https://shop.example/candle")
    assert (online["source"], online["source_auto"]) == ("online", True)
    assert online["buy_by"] == "2026-12-03"
    # The owner knows better: it is in a shop, the link is only for the price.
    chosen = patch_door(alex, cid, 10, source="shop")
    assert (chosen["source"], chosen["source_auto"], chosen["buy_by"]) == (
        "shop",
        False,
        "2026-12-08",
    )
    custom = patch_door(alex, cid, 10, buy_by="2026-12-05")
    assert (custom["buy_by"], custom["buy_by_auto"]) == ("2026-12-05", False)
    # Changing the source no longer moves a date the owner picked.
    assert patch_door(alex, cid, 10, source="online")["buy_by"] == "2026-12-05"
    reset = patch_door(alex, cid, 10, buy_by=None, source=None)
    assert (reset["buy_by"], reset["buy_by_auto"], reset["source"]) == (
        "2026-12-03",
        True,
        "online",
    )


def test_default_buy_by_moves_with_the_start_date(alex: TestClient) -> None:
    cid = make_calendar(alex)["id"]
    alex.patch(f"{API}/calendars/{cid}", json={"start_date": "2026-12-05"})
    assert alex.get(f"{API}/calendars/{cid}/doors/1").json()["buy_by"] == "2026-12-03"


# -------------------------------------------------------------------------------- today


def test_today_before_the_start(alex: TestClient) -> None:
    cid = make_calendar(alex)["id"]  # November 29, the calendar starts on December 1
    patch_door(alex, cid, 1, gift_name="Socks", shop="Market")  # buy-by Nov 29: today
    patch_door(alex, cid, 5, gift_name="Book", link_url="https://b.example/1")  # Nov 28: late
    patch_door(alex, cid, 20, gift_name="Tickets", link_url="https://t.example")  # Dec 13
    patch_door(alex, cid, 3, gift_name="Tea", status="arrived")  # bought: not listed
    today = get(alex, cid)["today"]
    assert (today["local_date"], today["phase"], today["starts_in_days"]) == (
        "2026-11-29",
        "before",
        2,
    )
    assert today["give"] is None and today["prep"] is None
    assert [(line["day"], line["gift_name"], line["days_late"]) for line in today["buy_now"]] == [
        (5, "Book", 1),
        (1, "Socks", 0),
    ]
    assert today["buy_now"][1]["shop"] == "Market"
    assert today["unplanned"] == [2]  # day 1 is planned; day 2 is within three days


def test_today_while_it_runs(alex: TestClient, clock: Clock) -> None:
    cid = make_calendar(alex)["id"]
    patch_door(alex, cid, 2, gift_name="Old", status="to_buy")  # its day has passed
    patch_door(alex, cid, 3, **(GIFT | {"status": "wrapped"}))
    patch_door(alex, cid, 4, gift_name="Candle", status="ordered", notes="in the left boot")
    patch_door(alex, cid, 6, gift_name="Tea", shop="Tea house")  # buy-by Dec 4: not yet
    clock.set(vilnius(12, 3, 9))
    today = get(alex, cid)["today"]
    assert (today["phase"], today["starts_in_days"]) == ("running", 0)
    assert today["give"] == {
        "day": 3,
        "date": "2026-12-03",
        "gift_name": "Wool scarf",
        "note": "under the pillow",
        "status": "given",  # the day has begun: given by itself
        "shop": "Corner shop",
        "link_url": None,
        "price_cents": 2499,
        "buy_by": "2026-12-01",
        "days_late": 2,
    }
    assert today["prep"]["day"] == 4
    assert (today["prep"]["action"], today["prep"]["note"]) == ("wait", "in the left boot")
    assert today["buy_now"] == []  # day 2 has passed: it is not chased
    assert today["unplanned"] == [5]  # of days 3..6 only day 5 has no gift

    clock.set(vilnius(12, 4, 9))
    later = get(alex, cid)["today"]
    assert [line["day"] for line in later["buy_now"]] == [6]
    assert later["give"]["gift_name"] == "Candle"
    assert later["prep"]["action"] == "plan" and later["prep"]["gift_name"] is None


@pytest.mark.parametrize(
    ("status", "action"),
    [
        ("idea", "buy"),
        ("to_buy", "buy"),
        ("ordered", "wait"),
        ("arrived", "wrap"),
        ("wrapped", "ready"),
    ],
)
def test_tomorrows_prep_says_what_is_left(
    alex: TestClient, clock: Clock, status: str, action: str
) -> None:
    cid = make_calendar(alex)["id"]
    patch_door(alex, cid, 4, gift_name="Candle", status=status)
    clock.set(vilnius(12, 3, 19))
    assert get(alex, cid)["today"]["prep"]["action"] == action


def test_today_on_the_last_day_and_after(alex: TestClient, clock: Clock) -> None:
    cid = make_calendar(alex)["id"]
    patch_door(alex, cid, 24, gift_name="The big one", status="wrapped")
    clock.set(vilnius(12, 24, 8))
    last = get(alex, cid)["today"]
    assert last["give"]["day"] == 24 and last["prep"] is None and last["unplanned"] == []
    clock.set(vilnius(12, 25, 8))
    after = get(alex, cid)["today"]
    assert (after["phase"], after["give"], after["prep"], after["buy_now"]) == (
        "after",
        None,
        None,
        [],
    )


def test_day_one_is_given_by_itself_and_the_summary(alex: TestClient, clock: Clock) -> None:
    cid = make_calendar(alex, budget_cents=10000)["id"]
    patch_door(alex, cid, 1, gift_name="Socks", price_cents=1200, status="wrapped")
    patch_door(alex, cid, 2, gift_name="Tea", price_cents=800, status="to_buy")
    patch_door(alex, cid, 3, gift_name="Pen", price_cents=500, status="ordered")
    patch_door(alex, cid, 4, price_cents=300)  # a price without a name still counts as planned
    clock.set(vilnius(12, 1, 8))
    calendar = get(alex, cid)
    assert calendar["today"]["give"]["status"] == "given"
    assert calendar["summary"] == {
        "planned_count": 3,
        "given_count": 1,
        "to_buy_count": 1,
        "planned_cents": 2800,
        "spent_cents": 1700,
        "ends_on": "2026-12-24",
    }
    assert calendar["budget_cents"] == 10000


# ----------------------------------------------------------------------------- shopping


def test_the_tick_moves_a_gift_one_step(alex: TestClient) -> None:
    cid = make_calendar(alex)["id"]
    advance = f"{API}/calendars/{cid}/doors"
    patch_door(alex, cid, 1, gift_name="Socks", status="to_buy")
    patch_door(alex, cid, 2, gift_name="Book", link_url="https://b.example/1")
    # Bought in a shop: it is at home. Ordered online: it still has to arrive.
    assert alex.post(f"{advance}/1/advance").json()["status"] == "arrived"
    assert alex.post(f"{advance}/2/advance").json()["status"] == "ordered"
    assert alex.post(f"{advance}/2/advance").json()["status"] == "arrived"
    assert alex.post(f"{advance}/2/advance").json()["status"] == "wrapped"
    assert alex.post(f"{advance}/2/advance").json()["status"] == "given"
    assert alex.post(f"{advance}/2/advance").json()["status"] == "given"
    assert alex.post(f"{advance}/25/advance").status_code == 404
    assert get(alex, cid)["summary"]["to_buy_count"] == 0


# ------------------------------------------------------------------------------ settings


def test_patch_calendar_and_resize(alex: TestClient) -> None:
    cid = make_calendar(alex)["id"]
    patch_door(alex, cid, 24, gift_name="Last")
    blocked = alex.patch(f"{API}/calendars/{cid}", json={"days": 12})
    assert blocked.status_code == 409
    patch_door(alex, cid, 24, gift_name=None)
    smaller = alex.patch(f"{API}/calendars/{cid}", json={"days": 12, "title": " Twelve  days "})
    assert smaller.status_code == 200
    assert (smaller.json()["days"], smaller.json()["title"]) == (12, "Twelve days")
    assert len(smaller.json()["doors"]) == 12
    bigger = alex.patch(f"{API}/calendars/{cid}", json={"days": 24, "status": "archived"}).json()
    assert len(bigger["doors"]) == 24 and bigger["status"] == "archived"
    assert (
        alex.patch(f"{API}/calendars/{cid}", json={"recipient_name": None}).json()["recipient_name"]
        == ""
    )


@pytest.mark.parametrize(
    "body",
    [
        {"title": "  "},
        {"days": 0},
        {"days": 32},
        {"timezone": "Mars/Olympus"},
        {"status": "live"},
        {"status": None},
        {"currency": "euro"},
        {"theme": "snow"},
        {"recipient_language": "lt"},
        {"intro_message": "hello"},
        {"owner_user_id": 2},
    ],
)
def test_calendar_patch_rejects_bad_input(alex: TestClient, body: dict[str, Any]) -> None:
    cid = make_calendar(alex)["id"]
    assert alex.patch(f"{API}/calendars/{cid}", json=body).status_code == 422


def test_calendar_limit_per_user(alex: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GIFTS_MAX_CALENDARS_PER_USER", "1")
    make_calendar(alex)
    assert alex.post(f"{API}/calendars", json={"title": "One more"}).status_code == 409


def test_delete_calendar_takes_everything_with_it(alex: TestClient) -> None:
    cid = make_calendar(alex)["id"]
    alex.post(f"{API}/calendars/{cid}/ideas", json={"text": "Mentioned a tea pot"})
    assert alex.delete(f"{API}/calendars/{cid}").status_code == 204
    assert alex.get(f"{API}/calendars/{cid}").status_code == 404
    assert alex.get(f"{API}/calendars").json() == []


# --------------------------------------------------------------------------------- ideas


def test_seed_ideas_come_from_the_package(alex: TestClient, anon: TestClient) -> None:
    seeds = alex.get(f"{API}/idea-seeds").json()
    assert 35 <= len(seeds) <= 60
    assert all(set(seed) == {"text", "group"} and seed["text"] for seed in seeds)
    assert len({seed["text"] for seed in seeds}) == len(seeds)
    assert len({seed["group"] for seed in seeds}) >= 4
    assert anon.get(f"{API}/idea-seeds").status_code == 401


def test_idea_bank_add_use_delete(alex: TestClient) -> None:
    cid = make_calendar(alex)["id"]
    ideas = f"{API}/calendars/{cid}/ideas"
    first = alex.post(ideas, json={"text": "  They mentioned\ta tea pot "})
    assert first.status_code == 201
    assert first.json() == {
        "id": first.json()["id"],
        "text": "They mentioned a tea pot",
        "price_cents": None,
        "link_url": None,
        "used_day": None,
        "created_at": "2026-11-29T10:00:00Z",
    }
    second = alex.post(
        ideas, json={"text": "Blue mug", "price_cents": 1500, "link_url": "https://m.example/1"}
    ).json()
    assert [idea["text"] for idea in alex.get(ideas).json()] == ["Blue mug", first.json()["text"]]

    patch_door(alex, cid, 7, gift_name="Old plan", price_cents=100)
    used = alex.post(f"{ideas}/{second['id']}/use", json={"day": 7})
    assert used.status_code == 200 and used.json()["used_day"] == 7
    door = alex.get(f"{API}/calendars/{cid}/doors/7").json()
    assert (door["gift_name"], door["price_cents"], door["link_url"]) == (
        "Blue mug",
        1500,
        "https://m.example/1",
    )
    assert door["source"] == "online"  # the link came along
    # Used ideas sink below the fresh ones.
    assert [idea["used_day"] for idea in alex.get(ideas).json()] == [None, 7]

    assert alex.post(f"{ideas}/{second['id']}/use", json={"day": 25}).status_code == 404
    assert alex.post(f"{ideas}/{second['id']}/use", json={"day": 0}).status_code == 422
    assert alex.post(f"{ideas}/987654/use", json={"day": 1}).status_code == 404
    assert alex.delete(f"{ideas}/{second['id']}").status_code == 204
    assert alex.delete(f"{ideas}/{second['id']}").status_code == 404
    assert alex.get(f"{API}/calendars/{cid}/doors/7").json()["gift_name"] == "Blue mug"


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"text": " "},
        {"text": "x" * 301},
        {"text": "a", "link_url": "javascript:x"},
        {"text": "a", "kind": "gift"},
    ],
)
def test_idea_rejects_bad_input(alex: TestClient, body: dict[str, Any]) -> None:
    cid = make_calendar(alex)["id"]
    assert alex.post(f"{API}/calendars/{cid}/ideas", json=body).status_code == 422


def test_idea_bank_has_a_limit(alex: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("homehub_gifts.config.MAX_IDEAS_PER_CALENDAR", 2)
    cid = make_calendar(alex)["id"]
    ideas = f"{API}/calendars/{cid}/ideas"
    assert alex.post(ideas, json={"text": "one"}).status_code == 201
    assert alex.post(ideas, json={"text": "two"}).status_code == 201
    assert alex.post(ideas, json={"text": "three"}).status_code == 409
