"""The Birthdays list through the API: sorting, the Home windows, grace, 29 February, year keys,
the tick per year, the "Gift?" switch, "Last time", settings and what is refused.

The clock starts at noon on 29 November 2026 in Vilnius (``conftest.clock``).
"""

from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from homehub_gifts import config
from homehub_gifts.models import GiverSettings, Person, PersonYear
from tests.conftest import API, Clock, vilnius

BIRTHDAYS = f"{API}/birthdays"
PEOPLE = f"{API}/people"
VILNIUS = ZoneInfo("Europe/Vilnius")


def at(year: int, month: int, day: int, hour: int = 12) -> datetime:
    return datetime(year, month, day, hour, tzinfo=VILNIUS)


def add_person(client: TestClient, name: str = "Robin", **over: Any) -> dict[str, Any]:
    body = {"name": name, "group": "family", "birth_day": 20, "birth_month": 12} | over
    response = client.post(PEOPLE, json=body)
    assert response.status_code == 201, response.text
    data: dict[str, Any] = response.json()
    return data


def listing(client: TestClient) -> dict[str, Any]:
    response = client.get(BIRTHDAYS)
    assert response.status_code == 200, response.text
    data: dict[str, Any] = response.json()
    return data


def named(client: TestClient, name: str = "Robin") -> dict[str, Any]:
    found: dict[str, Any] = next(p for p in listing(client)["people"] if p["name"] == name)
    return found


def set_year(client: TestClient, person_id: int, year: int, **fields: Any) -> dict[str, Any]:
    response = client.patch(f"{PEOPLE}/{person_id}/years/{year}", json=fields)
    assert response.status_code == 200, response.text
    data: dict[str, Any] = response.json()
    return data


def tick(client: TestClient, person: dict[str, Any], bought: bool = True) -> dict[str, Any]:
    """What the list's tick does: the year comes from the row."""
    return set_year(client, person["id"], person["birthday"]["year"], bought=bought)


# ------------------------------------------------------------------------------- the list


def test_a_new_person_comes_back_with_the_birthday_the_row_is_about(alex: TestClient) -> None:
    person = add_person(alex, birth_year=1996, starred=True, ideas="Likes tea\nand maps")
    assert person == {
        "id": person["id"],
        "name": "Robin",
        "group": "family",
        "birth_day": 20,
        "birth_month": 12,
        "birth_year": 1996,
        "starred": True,
        "gift_on": True,
        "ideas": "Likes tea\nand maps",
        "birthday": {
            "date": "2026-12-20",
            "year": 2026,
            "days": 21,
            "turns": 30,
            "moved": False,
            "gift": None,
            "bought": False,
            "due": False,
        },
        "last": None,
        "on_home": True,
    }
    assert listing(alex)["people"] == [person]


def test_the_list_is_sorted_by_days_until_with_a_passed_one_first(alex: TestClient) -> None:
    add_person(alex, "In January", birth_day=5, birth_month=1)
    add_person(alex, "In three weeks", birth_day=20, birth_month=12)
    add_person(alex, "Tomorrow", birth_day=30, birth_month=11)
    add_person(alex, "Today", birth_day=29, birth_month=11)
    add_person(alex, "Yesterday", birth_day=28, birth_month=11)
    add_person(alex, "also today", birth_day=29, birth_month=11)
    data = listing(alex)
    assert data["today"] == "2026-11-29"
    assert [(p["name"], p["birthday"]["days"]) for p in data["people"]] == [
        ("Yesterday", -1),
        ("also today", 0),
        ("Today", 0),
        ("Tomorrow", 1),
        ("In three weeks", 21),
        ("In January", 37),
    ]


def test_amber_is_two_weeks_before_and_only_while_not_bought(alex: TestClient) -> None:
    soon = add_person(alex, "Soon", birth_day=13, birth_month=12)  # in 14 days
    later = add_person(alex, "Later", birth_day=14, birth_month=12)  # in 15 days
    assert (soon["birthday"]["days"], soon["birthday"]["due"]) == (14, True)
    assert (later["birthday"]["days"], later["birthday"]["due"]) == (15, False)
    assert tick(alex, soon)["birthday"] | {"date": "x"} == {
        "date": "x",
        "year": 2026,
        "days": 14,
        "turns": None,
        "moved": False,
        "gift": None,
        "bought": True,
        "due": False,
    }
    assert tick(alex, soon, bought=False)["birthday"]["due"] is True


# ------------------------------------------------------------- windows, the star, Home groups


def test_home_shows_30_days_ahead_and_half_a_year_for_a_starred_person(alex: TestClient) -> None:
    add_person(alex, "Near", birth_day=20, birth_month=12)  # 21 days
    add_person(alex, "Edge", birth_day=29, birth_month=12)  # 30 days
    add_person(alex, "Far", birth_day=30, birth_month=12)  # 31 days
    add_person(alex, "Far star", birth_day=15, birth_month=1, starred=True)  # 47 days
    add_person(alex, "Star edge", birth_day=28, birth_month=5, starred=True)  # 180 days
    add_person(alex, "Star too far", birth_day=29, birth_month=5, starred=True)  # 181 days
    add_person(alex, "Passed", birth_day=25, birth_month=11)  # 4 days ago, not bought
    data = listing(alex)
    assert data["settings"] == {
        "window_days": 30,
        "star_window_days": 180,
        "home_groups": ["family", "friends", "other"],
        "timezone": "Europe/Vilnius",
    }
    assert {p["name"]: (p["birthday"]["days"], p["on_home"]) for p in data["people"]} == {
        "Passed": (-4, True),
        "Near": (21, True),
        "Edge": (30, True),
        "Far": (31, False),
        "Far star": (47, True),
        "Star edge": (180, True),
        "Star too far": (181, False),
    }


def test_the_windows_and_the_groups_on_home_are_the_givers_own_settings(
    alex: TestClient, sam: TestClient
) -> None:
    add_person(alex, "Far", birth_day=30, birth_month=12)  # 31 days
    add_person(alex, "Friend", group="friends")  # 21 days
    add_person(alex, "Star", birth_day=15, birth_month=1, starred=True)  # 47 days
    add_person(sam, "Sam's far", birth_day=30, birth_month=12)
    changed = alex.patch(
        f"{BIRTHDAYS}/settings",
        json={"window_days": 60, "star_window_days": 40, "home_groups": ["other", "family"]},
    )
    assert changed.status_code == 200
    assert changed.json() == {
        "window_days": 60,
        "star_window_days": 40,
        "home_groups": ["family", "other"],  # always in the list's own order
        "timezone": "Europe/Vilnius",
    }
    data = listing(alex)
    assert data["settings"] == changed.json()
    assert {p["name"]: p["on_home"] for p in data["people"]} == {
        "Far": True,  # the wider window
        "Friend": False,  # friends are not shown on Home
        "Star": False,  # the star window is shorter now
    }
    # Sam keeps the defaults: one giver's settings never reach another's list.
    theirs = listing(sam)
    assert theirs["settings"]["window_days"] == 30
    assert theirs["people"][0]["on_home"] is False


# ------------------------------------------------------------------------------- grace


def test_a_passed_birthday_with_no_gift_stays_seven_days_then_rolls_over(
    alex: TestClient, clock: Clock
) -> None:
    add_person(alex, birth_day=25, birth_month=11, birth_year=1990)
    assert named(alex)["birthday"] == {
        "date": "2026-11-25",
        "year": 2026,
        "days": -4,
        "turns": 36,
        "moved": False,
        "gift": None,
        "bought": False,
        "due": True,
    }
    clock.set(vilnius(12, 2, 23, 59))  # the seventh day after
    assert named(alex)["birthday"]["days"] == -7
    clock.set(vilnius(12, 3, 0, 0))
    assert named(alex)["birthday"] == {
        "date": "2027-11-25",
        "year": 2027,
        "days": 357,
        "turns": 37,
        "moved": False,
        "gift": None,
        "bought": False,
        "due": False,
    }


def test_a_tick_in_the_grace_period_closes_that_year_at_once(alex: TestClient) -> None:
    person = add_person(alex, birth_day=25, birth_month=11)
    assert person["birthday"]["year"] == 2026
    after = tick(alex, person)
    assert (after["birthday"]["year"], after["birthday"]["bought"]) == (2027, False)
    # Undo (the same call with the same year) brings the passed birthday back.
    undone = set_year(alex, person["id"], 2026, bought=False)
    assert (undone["birthday"]["date"], undone["birthday"]["due"]) == ("2026-11-25", True)


# ------------------------------------------------------------------------- 29 February


def test_29_february_shows_on_the_28th_of_a_plain_year_with_a_hint(
    alex: TestClient, clock: Clock
) -> None:
    add_person(alex, birth_day=29, birth_month=2, birth_year=1992)
    assert named(alex)["birthday"] | {"days": 0} == {
        "date": "2027-02-28",
        "year": 2027,
        "days": 0,
        "turns": 35,
        "moved": True,
        "gift": None,
        "bought": False,
        "due": False,
    }
    clock.set(at(2027, 2, 28))
    today = named(alex)["birthday"]
    assert (today["date"], today["days"], today["moved"], today["due"]) == (
        "2027-02-28",
        0,
        True,
        True,
    )
    clock.set(at(2027, 3, 1))  # not bought: the 28th stays for the grace period
    assert (named(alex)["birthday"]["date"], named(alex)["birthday"]["days"]) == ("2027-02-28", -1)


def test_29_february_is_its_own_day_in_a_leap_year(alex: TestClient, clock: Clock) -> None:
    add_person(alex, birth_day=29, birth_month=2, birth_year=1992)
    clock.set(at(2028, 2, 28))
    tomorrow = named(alex)["birthday"]
    assert (tomorrow["date"], tomorrow["days"], tomorrow["moved"]) == ("2028-02-29", 1, False)
    clock.set(at(2028, 2, 29))
    today = named(alex)["birthday"]
    assert (today["date"], today["days"], today["moved"], today["turns"]) == (
        "2028-02-29",
        0,
        False,
        36,
    )


def test_29_february_needs_a_leap_birth_year_when_the_year_is_given(alex: TestClient) -> None:
    body = {"name": "Robin", "group": "family", "birth_day": 29, "birth_month": 2}
    assert alex.post(PEOPLE, json=body | {"birth_year": 1993}).status_code == 422
    assert alex.post(PEOPLE, json=body | {"birth_year": 1992}).status_code == 201
    person = add_person(alex, "No year", birth_day=29, birth_month=2)
    # Adding a plain year to a 29 February birthday is refused, and nothing changes.
    refused = alex.patch(f"{PEOPLE}/{person['id']}", json={"birth_year": 1993})
    assert refused.status_code == 422
    assert named(alex, "No year")["birth_year"] is None


# ------------------------------------------------------------- year key, the tick per year


def test_30_december_not_bought_seen_on_3_january_is_still_last_years_row(
    alex: TestClient, clock: Clock
) -> None:
    person = add_person(alex, birth_day=30, birth_month=12)
    set_year(alex, person["id"], 2026, gift="A book")
    clock.set(at(2027, 1, 3))
    row = named(alex)
    assert listing(alex)["today"] == "2027-01-03"
    assert row["birthday"] == {
        "date": "2026-12-30",
        "year": 2026,
        "days": -4,
        "turns": None,
        "moved": False,
        "gift": "A book",
        "bought": False,
        "due": True,
    }
    # The tick lands on 2026 (the row's year), and only then does 2027 start, empty.
    after = tick(alex, row)
    assert after["birthday"] == {
        "date": "2027-12-30",
        "year": 2027,
        "days": 361,
        "turns": None,
        "moved": False,
        "gift": None,
        "bought": False,
        "due": False,
    }
    assert after["last"] == {"year": 2026, "gift": "A book"}


def test_bought_is_per_year_and_the_next_year_starts_empty(
    alex: TestClient, clock: Clock, db: Session
) -> None:
    person = add_person(alex)  # 20 December
    after = set_year(alex, person["id"], 2026, gift="  A warm   scarf ", bought=True)
    assert (after["birthday"]["gift"], after["birthday"]["bought"]) == ("A warm scarf", True)
    clock.set(vilnius(12, 20, 9))
    today = named(alex)["birthday"]
    assert (today["days"], today["bought"], today["due"]) == (0, True, False)
    clock.set(vilnius(12, 21, 9))  # bought, so no grace: the next birthday, nothing ticked
    row = named(alex)
    assert row["birthday"] == {
        "date": "2027-12-20",
        "year": 2027,
        "days": 364,
        "turns": None,
        "moved": False,
        "gift": None,
        "bought": False,
        "due": False,
    }
    assert row["last"] == {"year": 2026, "gift": "A warm scarf"}
    # Nothing was written for 2027: the history row is the only one.
    assert [(y.year, y.bought) for y in db.scalars(select(PersonYear))] == [(2026, True)]


def test_a_year_row_changes_only_what_was_sent(alex: TestClient) -> None:
    person = add_person(alex)
    pid = person["id"]
    assert set_year(alex, pid, 2026, gift="Scarf")["birthday"]["bought"] is False
    ticked = set_year(alex, pid, 2026, bought=True)["birthday"]
    assert (ticked["gift"], ticked["bought"]) == ("Scarf", True)
    cleared = set_year(alex, pid, 2026, gift=None)["birthday"]
    assert (cleared["gift"], cleared["bought"]) == (None, True)
    assert set_year(alex, pid, 2026)["birthday"] == cleared  # an empty body changes nothing
    url = f"{PEOPLE}/{pid}/years/2026"
    assert alex.patch(url, json={"bought": None}).status_code == 422
    assert alex.patch(url, json={"gift": "x" * 301}).status_code == 422
    assert alex.patch(url, json={"price": 5}).status_code == 422
    for year in (1899, 2201, 0, -5):
        assert alex.patch(f"{PEOPLE}/{pid}/years/{year}", json={"bought": True}).status_code == 404


# ------------------------------------------------------------------------ the Gift? switch


def test_gift_off_means_no_amber_and_no_grace_and_the_date_still_shows(alex: TestClient) -> None:
    passed = add_person(alex, "Passed", birth_day=25, birth_month=11, gift_on=False)
    soon = add_person(alex, "Soon", birth_day=1, birth_month=12, gift_on=False)
    today = add_person(alex, "Today", birth_day=29, birth_month=11, gift_on=False)
    assert (passed["birthday"]["date"], passed["birthday"]["due"]) == ("2027-11-25", False)
    assert (soon["birthday"]["days"], soon["birthday"]["due"], soon["on_home"]) == (2, False, True)
    assert (today["birthday"]["days"], today["birthday"]["due"]) == (0, False)
    # Switched on again, the passed birthday is back in its grace period.
    on = alex.patch(f"{PEOPLE}/{passed['id']}", json={"gift_on": True}).json()
    assert (on["gift_on"], on["birthday"]["date"], on["birthday"]["due"]) == (
        True,
        "2026-11-25",
        True,
    )


# ------------------------------------------------------------------------------ last time


def test_last_time_is_the_latest_earlier_year_with_a_gift_written_down(alex: TestClient) -> None:
    person = add_person(alex)
    pid = person["id"]
    assert person["last"] is None
    set_year(alex, pid, 2023, gift="Mug", bought=True)
    set_year(alex, pid, 2024, bought=True)  # ticked, nothing written
    assert set_year(alex, pid, 2025, gift="Book")["last"] == {"year": 2025, "gift": "Book"}
    # This year's own gift is not "last time".
    assert set_year(alex, pid, 2026, gift="Scarf")["last"] == {"year": 2025, "gift": "Book"}
    assert set_year(alex, pid, 2025, gift=None)["last"] == {"year": 2023, "gift": "Mug"}
    assert set_year(alex, pid, 2023, gift="")["last"] is None
    other = add_person(alex, "Kim")
    assert named(alex, "Kim")["last"] is None and other["last"] is None


# ---------------------------------------------------------------------------- unknown year


def test_turns_shows_only_when_the_birth_year_is_known(alex: TestClient) -> None:
    unknown = add_person(alex, "Unknown")
    known = add_person(alex, "Known", birth_year=1996)
    baby = add_person(alex, "Born this year", birth_year=2026)
    assert unknown["birth_year"] is None and unknown["birthday"]["turns"] is None
    assert known["birthday"]["turns"] == 30
    assert baby["birthday"]["turns"] is None  # turning 0 is not a birthday yet
    cleared = alex.patch(f"{PEOPLE}/{known['id']}", json={"birth_year": None}).json()
    assert cleared["birth_year"] is None and cleared["birthday"]["turns"] is None


# ---------------------------------------------------------------------------- the person


def test_a_patch_changes_only_what_was_sent(alex: TestClient) -> None:
    person = add_person(alex, birth_year=1996, ideas="Tea")
    url = f"{PEOPLE}/{person['id']}"
    moved = alex.patch(url, json={"birth_day": 5, "birth_month": 1}).json()
    assert moved["birthday"]["date"] == "2027-01-05"
    assert (moved["name"], moved["birth_year"], moved["ideas"]) == ("Robin", 1996, "Tea")
    renamed = alex.patch(
        url, json={"name": "  Robin   B. ", "group": "friends", "starred": True, "ideas": None}
    ).json()
    assert (renamed["name"], renamed["group"], renamed["starred"], renamed["ideas"]) == (
        "Robin B.",
        "friends",
        True,
        None,
    )
    assert alex.patch(url, json={}).json() == renamed


@pytest.mark.parametrize(
    "bad",
    [
        {"name": "   "},
        {"name": "x" * 81},
        {"group": "colleagues"},
        {"birth_day": 31, "birth_month": 4},
        {"birth_day": 30, "birth_month": 2},
        {"birth_day": 0},
        {"birth_month": 13},
        {"birth_year": 1899},
        {"ideas": "x" * 4001},
        {"gift": "a field of another route"},
    ],
)
def test_a_person_that_makes_no_sense_is_refused(alex: TestClient, bad: dict[str, Any]) -> None:
    good = {"name": "Robin", "group": "family", "birth_day": 20, "birth_month": 12}
    assert alex.post(PEOPLE, json=good | bad).status_code == 422
    assert listing(alex)["people"] == []


def test_a_patch_cannot_leave_a_day_that_is_not_in_its_month(alex: TestClient) -> None:
    person = add_person(alex, birth_day=31, birth_month=3)
    url = f"{PEOPLE}/{person['id']}"
    assert alex.patch(url, json={"birth_month": 4}).status_code == 422
    assert alex.patch(url, json={"birth_month": 4, "birth_day": 30}).status_code == 200
    assert alex.patch(url, json={"birth_day": 31}).status_code == 422
    for null in ("name", "group", "birth_day", "birth_month", "starred", "gift_on"):
        assert alex.patch(url, json={null: None}).status_code == 422, null
    row = named(alex)
    assert (row["birth_day"], row["birth_month"]) == (30, 4)


def test_deleting_a_person_removes_their_years_too(alex: TestClient, db: Session) -> None:
    keep = add_person(alex, "Keep")
    gone = add_person(alex, "Gone")
    set_year(alex, keep["id"], 2026, gift="Mug")
    set_year(alex, gone["id"], 2025, gift="Book", bought=True)
    set_year(alex, gone["id"], 2026, gift="Scarf")
    assert alex.delete(f"{PEOPLE}/{gone['id']}").status_code == 204
    assert [p["name"] for p in listing(alex)["people"]] == ["Keep"]
    assert [(y.person_id, y.year) for y in db.scalars(select(PersonYear))] == [(keep["id"], 2026)]
    assert alex.delete(f"{PEOPLE}/{gone['id']}").status_code == 404
    assert alex.patch(f"{PEOPLE}/{gone['id']}/years/2026", json={"bought": True}).status_code == 404


def test_the_list_has_a_limit(alex: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "MAX_PERSONS_PER_USER", 2)
    add_person(alex, "One")
    add_person(alex, "Two")
    full = alex.post(
        PEOPLE, json={"name": "Three", "group": "other", "birth_day": 1, "birth_month": 1}
    )
    assert full.status_code == 409
    assert len(listing(alex)["people"]) == 2


# ------------------------------------------------------------------------------- settings


def test_a_giver_without_a_settings_row_gets_the_defaults_and_a_read_writes_none(
    alex: TestClient, db: Session
) -> None:
    assert listing(alex)["settings"] == {
        "window_days": 30,
        "star_window_days": 180,
        "home_groups": ["family", "friends", "other"],
        "timezone": "Europe/Vilnius",
    }
    assert db.scalar(select(func.count()).select_from(GiverSettings)) == 0
    assert alex.patch(f"{BIRTHDAYS}/settings", json={"window_days": 45}).status_code == 200
    row = db.scalars(select(GiverSettings)).one()
    assert (row.window_days, row.star_window_days, row.home_groups, row.timezone) == (
        45,
        180,
        "family,friends,other",
        "Europe/Vilnius",
    )
    assert listing(alex)["settings"]["window_days"] == 45


def test_a_row_left_from_the_old_nudge_switch_reads_as_the_defaults(
    alex: TestClient, db: Session
) -> None:
    """gifts0003 made rows for some givers; gifts0004 gave them the new columns' defaults."""
    person = add_person(alex)
    owner = db.scalars(select(Person.owner_user_id).where(Person.id == person["id"])).one()
    db.add(GiverSettings(user_id=owner, nudges_on=True, updated_at=datetime(2026, 11, 30)))
    db.commit()
    assert listing(alex)["settings"]["star_window_days"] == 180
    changed = alex.patch(f"{BIRTHDAYS}/settings", json={"home_groups": ["friends"]}).json()
    assert changed == {
        "window_days": 30,
        "star_window_days": 180,
        "home_groups": ["friends"],
        "timezone": "Europe/Vilnius",
    }


@pytest.mark.parametrize(
    "bad",
    [
        {"window_days": 0},
        {"window_days": 367},
        {"star_window_days": 0},
        {"home_groups": []},
        {"home_groups": ["colleagues"]},
        {"home_groups": None},
        {"window_days": None},
        {"timezone": "Mars/Olympus"},
        {"timezone": None},
        {"nudges_on": True},
    ],
)
def test_settings_that_make_no_sense_are_refused(alex: TestClient, bad: dict[str, Any]) -> None:
    assert alex.patch(f"{BIRTHDAYS}/settings", json=bad).status_code == 422
    assert listing(alex)["settings"]["window_days"] == 30


def test_today_is_the_givers_own_date(alex: TestClient, clock: Clock) -> None:
    add_person(alex, birth_day=30, birth_month=11)
    clock.set(datetime(2026, 11, 29, 21, 30, tzinfo=UTC))  # 23:30 in Vilnius
    assert (listing(alex)["today"], named(alex)["birthday"]["days"]) == ("2026-11-29", 1)
    assert (
        alex.patch(f"{BIRTHDAYS}/settings", json={"timezone": "Pacific/Auckland"}).status_code
        == 200
    )
    assert (listing(alex)["today"], named(alex)["birthday"]["days"]) == ("2026-11-30", 0)
    clock.set(datetime(2026, 11, 29, 22, 0, tzinfo=UTC))  # midnight in Vilnius
    assert alex.patch(f"{BIRTHDAYS}/settings", json={"timezone": "Europe/Vilnius"}).json()[
        "timezone"
    ] == ("Europe/Vilnius")
    assert listing(alex)["today"] == "2026-11-30"


def test_the_fake_date_moves_birthdays_only_where_it_is_allowed(
    alex: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_person(alex)
    monkeypatch.setenv("GIFTS_FAKE_TODAY", "2026-12-20")
    assert listing(alex)["today"] == "2026-11-29"  # prod (HUB_ENV unset): the real clock
    monkeypatch.setenv("HUB_ENV", "dev")
    assert (listing(alex)["today"], named(alex)["birthday"]["days"]) == ("2026-12-20", 0)
