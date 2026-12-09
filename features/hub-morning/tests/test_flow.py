"""The simple flow end to end through the API: the one thing, the day, the evening, the next day."""

from datetime import date, datetime
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from homehub_morning.models import Day, Item, Mit
from tests.conftest import API, Clock, bearer

D = "2026-11-25"
NEXT_DAY = "2026-11-26"
LATER_DAY = "2026-11-30"


def today(client: TestClient, day: str = D) -> dict[str, Any]:
    response = client.get(f"{API}/today", params={"date": day})
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def plan(
    client: TestClient,
    day: str = D,
    highlight: str | dict[str, Any] = "Write the report",
    extras: tuple[str | dict[str, Any], ...] = (),
    when: str | None = None,
    status: int = 200,
) -> dict[str, Any]:
    def pick(value: str | dict[str, Any]) -> dict[str, Any]:
        return {"title": value} if isinstance(value, str) else value

    body = {"highlight": pick(highlight), "extras": [pick(e) for e in extras], "when": when}
    response = client.put(f"{API}/days/{day}/plan", json=body)
    assert response.status_code == status, response.text
    out: dict[str, Any] = response.json()
    return out


def titles(body: dict[str, Any], key: str = "mits") -> list[str]:
    return [row["title"] for row in body[key]]


def tick(client: TestClient, mit_id: int, done: bool = True) -> dict[str, Any]:
    response = client.patch(f"{API}/mits/{mit_id}", json={"done": done})
    assert response.status_code == 200, response.text
    out: dict[str, Any] = response.json()
    return out


def evening(client: TestClient, day: str = D, **body: Any) -> dict[str, Any]:
    response = client.post(f"{API}/days/{day}/evening", json=body)
    assert response.status_code == 200, response.text
    out: dict[str, Any] = response.json()
    return out


# ------------------------------------------------------------------------------- today


def test_empty_today_has_nothing_to_fill_in(logged_in: TestClient) -> None:
    body = today(logged_in)
    assert body == {
        "date": D,
        "local_date": D,
        "settings": {"timezone": "Europe/Vilnius", "nudge_morning": None, "nudge_evening": None},
        "day": None,
        "mits": [],
        "max_mits": 3,
        "suggestions": [],
        "inbox": [],
        "later": [],
        "showed_up": {"month": 0, "total": 0},
    }


def test_today_without_a_date_uses_the_owner_time_zone(logged_in: TestClient) -> None:
    assert logged_in.get(f"{API}/today").json()["date"] == D


# -------------------------------------------------------------------------------- morning


def test_the_whole_morning_is_one_request(logged_in: TestClient, clock: Clock) -> None:
    body = plan(logged_in, highlight="Write the report", when="After lunch")
    assert [(m["rank"], m["title"], m["done"]) for m in body["mits"]] == [
        (1, "Write the report", False)
    ]
    assert body["day"]["when"] == "After lunch"
    assert body["day"]["committed_at"] == clock.current.isoformat()
    assert body["showed_up"] == {"month": 1, "total": 1}
    assert today(logged_in) == body


def test_only_the_one_thing_is_required(logged_in: TestClient) -> None:
    url = f"{API}/days/{D}/plan"
    assert logged_in.put(url, json={}).status_code == 422
    assert logged_in.put(url, json={"highlight": {}}).status_code == 422
    assert logged_in.put(url, json={"highlight": {"title": "  "}}).status_code == 422
    assert logged_in.put(url, json={"highlight": {"title": "x" * 201}}).status_code == 422
    assert logged_in.put(url, json={"highlight": {"title": "A"}}).status_code == 200
    assert today(logged_in)["day"]["when"] is None


def test_up_to_two_extras(logged_in: TestClient) -> None:
    body = plan(logged_in, highlight="A", extras=("B", "C"))
    assert [(m["rank"], m["title"]) for m in body["mits"]] == [(1, "A"), (2, "B"), (3, "C")]
    too_many = {"highlight": {"title": "A"}, "extras": [{"title": t} for t in "BCD"]}
    assert logged_in.put(f"{API}/days/{D}/plan", json=too_many).status_code == 422


def test_unknown_fields_are_refused(logged_in: TestClient) -> None:
    for body in (
        {"highlight": {"title": "A"}, "estimate_min": 30},
        {"highlight": {"title": "A", "tag": "deep"}},
        {"highlight": {"title": "A"}, "when": "x" * 201},
    ):
        assert logged_in.put(f"{API}/days/{D}/plan", json=body).status_code == 422, body


def test_blank_when_is_no_when(logged_in: TestClient) -> None:
    assert plan(logged_in, when="At 9")["day"]["when"] == "At 9"
    assert plan(logged_in, when="   ")["day"]["when"] is None


def test_pick_from_the_inbox_and_rename_it(logged_in: TestClient) -> None:
    item = logged_in.post(f"{API}/items", json={"title": "Call the bank"}).json()
    body = plan(logged_in, highlight={"item_id": item["id"]}, extras=("New one",))
    assert titles(body) == ["Call the bank", "New one"]
    assert body["mits"][0]["item_id"] == item["id"]
    assert body["inbox"] == []  # it is on the plan now, not in the backlog
    # The same pick with other words renames it.
    again = plan(
        logged_in,
        highlight={"item_id": item["id"], "title": "Call the bank about the card"},
        extras=({"item_id": body["mits"][1]["item_id"]},),
    )
    assert titles(again) == ["Call the bank about the card", "New one"]
    assert [m["id"] for m in again["mits"]] == [m["id"] for m in body["mits"]]


def test_saving_twice_makes_no_copies(logged_in: TestClient) -> None:
    first = plan(logged_in, highlight="A", extras=("B",))
    second = plan(logged_in, highlight="A", extras=("B",))  # a retry after a lost answer
    assert [m["id"] for m in second["mits"]] == [m["id"] for m in first["mits"]]
    assert second["inbox"] == []


def test_changing_the_plan_puts_open_things_back_in_the_inbox(logged_in: TestClient) -> None:
    plan(logged_in, highlight="A", extras=("B", "C"))
    body = plan(logged_in, highlight="C", extras=("D",))
    assert [(m["rank"], m["title"]) for m in body["mits"]] == [(1, "C"), (2, "D")]
    assert sorted(titles(body, "inbox")) == ["A", "B"]


def test_a_finished_thing_stays_on_the_day(logged_in: TestClient) -> None:
    first = plan(logged_in, highlight="A", extras=("B",))
    tick(logged_in, first["mits"][0]["id"])
    body = plan(logged_in, highlight="New one thing")
    assert [(m["rank"], m["title"], m["done"]) for m in body["mits"]] == [
        (1, "New one thing", False),
        (2, "A", True),
    ]
    assert titles(body, "inbox") == ["B"]
    # Three is still the most, with the finished one counted.
    full = plan(logged_in, highlight="X", extras=("Y", "Z"), status=409)
    assert full["detail"].startswith("Three is the max")
    assert titles(today(logged_in)) == ["New one thing", "A"]  # nothing half-saved


def test_a_done_or_planned_item_cannot_be_picked(logged_in: TestClient) -> None:
    first = plan(logged_in, highlight="A")
    done_item = first["mits"][0]["item_id"]
    tick(logged_in, first["mits"][0]["id"])
    evening(logged_in)
    assert plan(logged_in, NEXT_DAY, highlight={"item_id": done_item}, status=409)
    planned = plan(logged_in, LATER_DAY, highlight="Far ahead")["mits"][0]["item_id"]
    assert plan(logged_in, NEXT_DAY, highlight={"item_id": planned}, status=409)
    assert plan(logged_in, NEXT_DAY, highlight={"item_id": 9999}, status=404)


def test_one_more_from_the_backlog(logged_in: TestClient) -> None:
    item = logged_in.post(f"{API}/items", json={"title": "From the inbox"}).json()
    url = f"{API}/days/{D}/mits"
    # With no plan yet, the first one added is the one thing and the day counts.
    mit = logged_in.post(url, json={"item_id": item["id"]})
    assert (mit.status_code, mit.json()["rank"]) == (201, 1)
    assert today(logged_in)["showed_up"]["month"] == 1
    assert logged_in.post(url, json={"item_id": item["id"]}).json()["id"] == mit.json()["id"]
    assert logged_in.post(url, json={"title": "Two"}).json()["rank"] == 2
    assert logged_in.post(url, json={"title": "Three"}).json()["rank"] == 3
    full = logged_in.post(url, json={"title": "Four"})
    assert (full.status_code, full.json()["detail"][:16]) == (409, "Three is the max")
    for bad in ({}, {"item_id": 1, "title": "both"}, {"title": ""}, {"title": "x", "tag": "a"}):
        assert logged_in.post(url, json=bad).status_code == 422, bad
    assert logged_in.post(url, json={"item_id": 9999}).status_code == 404


# ------------------------------------------------------------------------------ the day


def test_tick_done_and_untick(logged_in: TestClient, clock: Clock) -> None:
    mit = plan(logged_in, highlight="A")["mits"][0]
    done = tick(logged_in, mit["id"])
    assert (done["done"], done["done_at"]) == (True, clock.current.isoformat())
    undone = tick(logged_in, mit["id"], done=False)
    assert (undone["done"], undone["done_at"]) == (False, None)
    assert today(logged_in)["inbox"] == []  # still on the plan
    assert logged_in.patch(f"{API}/mits/{mit['id']}", json={}).status_code == 422
    assert logged_in.patch(f"{API}/mits/{mit['id']}", json={"actual_min": 5}).status_code == 422
    assert logged_in.patch(f"{API}/mits/9999", json={"done": True}).status_code == 404


def test_quick_add_and_item_edits(logged_in: TestClient) -> None:
    item = logged_in.post(f"{API}/items", json={"title": "  Buy milk  "}).json()
    assert (item["title"], item["state"]) == ("Buy milk", "inbox")
    parked = logged_in.post(f"{API}/items", json={"title": "Someday", "state": "later"}).json()
    assert parked["state"] == "later"
    url = f"{API}/items/{item['id']}"
    assert logged_in.patch(url, json={"state": "later"}).json()["state"] == "later"
    assert sorted(titles(today(logged_in), "later")) == ["Buy milk", "Someday"]
    assert logged_in.patch(url, json={"state": "dropped"}).json()["state"] == "dropped"
    body = today(logged_in)
    assert titles(body, "later") == ["Someday"] and body["inbox"] == []
    # Undo of a drop puts it back.
    assert logged_in.patch(url, json={"state": "inbox", "title": "Buy oat milk"}).status_code == 200
    assert titles(today(logged_in), "inbox") == ["Buy oat milk"]
    for bad in ({}, {"title": None}, {"state": "done"}, {"state": "planned"}, {"tag": "x"}):
        assert logged_in.patch(url, json=bad).status_code == 422, bad
    assert logged_in.patch(f"{API}/items/9999", json={"title": "x"}).status_code == 404
    # A thing on the plan is moved by changing the plan, not from the list.
    planned = plan(logged_in, highlight={"item_id": item["id"]})["mits"][0]["item_id"]
    assert logged_in.patch(f"{API}/items/{planned}", json={"state": "later"}).status_code == 409


# ------------------------------------------------------------------------------ evening


def test_evening_yes_ticks_the_one_thing_and_keeps_the_win(
    logged_in: TestClient, clock: Clock
) -> None:
    plan(logged_in, highlight="A", extras=("B",))
    day = evening(logged_in, did_it="yes", win="  Sent it before lunch  ")
    assert day == {
        "date": D,
        "committed_at": clock.current.isoformat(),
        "evening_done_at": clock.current.isoformat(),
        "when": None,
        "did_it": "yes",
        "win": "Sent it before lunch",
    }
    body = today(logged_in)
    assert [(m["title"], m["done"]) for m in body["mits"]] == [("A", True), ("B", False)]
    assert titles(body, "inbox") == ["B"]  # the unfinished extra is back, without a word


def test_evening_partly_and_no_leave_it_unfinished(logged_in: TestClient) -> None:
    for day, answer in ((D, "partly"), (NEXT_DAY, "no")):
        mit = plan(logged_in, day, highlight=f"Thing {answer}")["mits"][0]
        tick(logged_in, mit["id"])  # ticked by mistake during the day
        assert evening(logged_in, day, did_it=answer)["did_it"] == answer
        body = today(logged_in, day)
        assert body["mits"][0]["done"] is False
        assert f"Thing {answer}" in titles(body, "inbox")


def test_evening_is_optional_and_asks_for_nothing(logged_in: TestClient) -> None:
    # No plan, no answer, no win: still fine.
    day = evening(logged_in)
    assert (day["did_it"], day["win"], day["committed_at"]) == (None, None, None)
    assert day["evening_done_at"] is not None
    assert today(logged_in)["showed_up"] == {"month": 0, "total": 0}  # no one thing was picked
    url = f"{API}/days/{D}/evening"
    assert logged_in.post(url, json={"did_it": "maybe"}).status_code == 422
    assert logged_in.post(url, json={"win": "x" * 301}).status_code == 422
    assert logged_in.post(url, json={"lesson": "x"}).status_code == 422


def test_the_evening_answer_can_change(logged_in: TestClient) -> None:
    plan(logged_in, highlight="A")
    first = evening(logged_in, did_it="no")
    second = evening(logged_in, did_it="yes", win="Got there after all")
    assert second["evening_done_at"] == first["evening_done_at"]
    body = today(logged_in)
    assert (body["mits"][0]["done"], body["inbox"]) == (True, [])
    assert (body["day"]["did_it"], body["day"]["win"]) == ("yes", "Got there after all")


def test_a_closed_day_takes_no_new_plan(logged_in: TestClient) -> None:
    plan(logged_in, highlight="A")
    evening(logged_in, did_it="no")
    assert plan(logged_in, highlight="B", status=409)["detail"] == "that day is already closed"
    refused = logged_in.post(f"{API}/days/{D}/mits", json={"title": "B"})
    assert refused.status_code == 409


def test_unticking_after_the_evening_keeps_the_day_closed(logged_in: TestClient) -> None:
    mit = plan(logged_in, highlight="A")["mits"][0]
    evening(logged_in, did_it="yes")
    tick(logged_in, mit["id"], done=False)
    body = today(logged_in)
    assert body["day"]["evening_done_at"] is not None
    assert (body["mits"][0]["done"], titles(body, "inbox")) == (False, ["A"])
    tick(logged_in, mit["id"])  # and ticking it later still counts
    assert today(logged_in)["inbox"] == []


# --------------------------------------------------------------------------- the next day


def test_a_skipped_evening_changes_nothing_until_the_next_plan(logged_in: TestClient) -> None:
    first = plan(logged_in, highlight="A", extras=("B", "C"))
    tick(logged_in, first["mits"][1]["id"])  # B is done; A and C are not
    logged_in.post(f"{API}/items", json={"title": "Inbox one"})

    morning = today(logged_in, NEXT_DAY)
    assert morning["mits"] == [] and morning["day"] is None
    # Yesterday's unfinished things come first, as one-tap picks, then the inbox.
    assert [(s["title"], s["source"]) for s in morning["suggestions"]] == [
        ("A", "yesterday"),
        ("C", "yesterday"),
        ("Inbox one", "inbox"),
    ]
    assert titles(morning, "inbox") == ["Inbox one"]  # reading moved nothing

    a = morning["suggestions"][0]["item_id"]
    body = plan(logged_in, NEXT_DAY, highlight={"item_id": a})
    assert titles(body) == ["A"]
    # Planning the new day closed the old one: C is simply in the inbox again.
    assert titles(body, "inbox") == ["C", "Inbox one"]
    assert [s["title"] for s in body["suggestions"]] == ["C", "Inbox one"]
    yesterday = today(logged_in, D)
    assert [(m["title"], m["done"]) for m in yesterday["mits"]] == [
        ("A", False),
        ("B", True),
        ("C", False),
    ]


def test_suggestions_after_a_closed_evening(logged_in: TestClient) -> None:
    plan(logged_in, highlight="A", extras=("B",))
    evening(logged_in, did_it="partly")
    morning = today(logged_in, NEXT_DAY)
    assert [(s["title"], s["source"]) for s in morning["suggestions"]] == [
        ("A", "yesterday"),
        ("B", "yesterday"),
    ]
    # After a gap the same things are "earlier", never "overdue".
    later = today(logged_in, LATER_DAY)
    assert {s["source"] for s in later["suggestions"]} == {"earlier"}
    # Parked or dropped on purpose: not offered.
    for s, state in zip(morning["suggestions"], ("later", "dropped"), strict=True):
        logged_in.patch(f"{API}/items/{s['item_id']}", json={"state": state})
    assert today(logged_in, NEXT_DAY)["suggestions"] == []


def test_suggestions_are_capped(logged_in: TestClient) -> None:
    for n in range(9):
        logged_in.post(f"{API}/items", json={"title": f"Item {n}"})
    body = today(logged_in)
    assert [s["title"] for s in body["suggestions"]] == [f"Item {n}" for n in range(3)]
    assert len(body["inbox"]) == 9


def test_old_kept_and_leftover_items_read_as_the_inbox(logged_in: TestClient, db: Session) -> None:
    stamp = datetime(2026, 11, 20)
    for title, state in (("Kept", "next"), ("Leftover", "leftover")):
        db.add(Item(title=title, state=state, source="quick", created_at=stamp, updated_at=stamp))
    db.commit()
    body = today(logged_in)
    assert [(i["title"], i["state"]) for i in body["inbox"]] == [
        ("Kept", "inbox"),
        ("Leftover", "inbox"),
    ]
    assert [s["title"] for s in body["suggestions"]] == ["Kept", "Leftover"]
    picked = plan(logged_in, highlight={"item_id": body["inbox"][0]["id"]})
    assert titles(picked) == ["Kept"] and titles(picked, "inbox") == ["Leftover"]


# ------------------------------------------------------------------------------ progress


def test_showed_up_counts_days_and_never_resets(logged_in: TestClient) -> None:
    for day in ("2026-10-30", "2026-11-02", "2026-11-03", "2026-11-25"):
        plan(logged_in, day, highlight=f"Thing {day}")
    assert today(logged_in)["showed_up"] == {"month": 3, "total": 4}
    # A gap changes nothing; a new month starts its own count and the total keeps growing.
    assert today(logged_in, "2026-12-01")["showed_up"] == {"month": 0, "total": 4}
    assert today(logged_in, "2026-11-02")["showed_up"] == {"month": 1, "total": 2}


def test_history_is_a_done_list(logged_in: TestClient) -> None:
    a = plan(logged_in, "2026-11-23", highlight="A", extras=("A2", "A3"))
    tick(logged_in, a["mits"][0]["id"])
    tick(logged_in, a["mits"][1]["id"])
    evening(logged_in, "2026-11-23", did_it="yes", win="Out the door")
    plan(logged_in, "2026-11-24", highlight="B")
    evening(logged_in, "2026-11-24", did_it="partly")
    plan(logged_in, D, highlight="C")
    body = logged_in.get(f"{API}/history", params={"date": D}).json()
    assert body["date"] == D
    assert body["showed_up"] == {"month": 3, "total": 3}
    assert body["highlights_done"] == 1
    assert body["days"] == [
        {"date": D, "title": "C", "done": False, "did_it": None}
        | {"extras_total": 0, "extras_done": 0, "win": None},
        {"date": "2026-11-24", "title": "B", "done": False, "did_it": "partly"}
        | {"extras_total": 0, "extras_done": 0, "win": None},
        {"date": "2026-11-23", "title": "A", "done": True, "did_it": "yes"}
        | {"extras_total": 2, "extras_done": 1, "win": "Out the door"},
    ]
    # A day asked for earlier sees only what was there by then.
    earlier = logged_in.get(f"{API}/history", params={"date": "2026-11-23"}).json()
    assert [d["title"] for d in earlier["days"]] == ["A"]
    assert earlier["showed_up"] == {"month": 1, "total": 1}


def test_history_on_an_empty_database(logged_in: TestClient) -> None:
    body = logged_in.get(f"{API}/history").json()
    assert body == {
        "date": D,
        "showed_up": {"month": 0, "total": 0},
        "highlights_done": 0,
        "days": [],
    }


def test_old_days_still_read(logged_in: TestClient, db: Session) -> None:
    """A day of the old ritual: estimates, a timebox, a check-in, a missed priority."""
    day = date(2026, 11, 20)
    stamp = datetime(2026, 11, 20, 6, 0)
    items = [
        Item(title=t, tag="deep", state=s, source="dump", created_at=stamp, updated_at=stamp)
        for t, s in (("Old report", "done"), ("Old call", "leftover"))
    ]
    db.add_all(items)
    db.flush()
    db.add(
        Day(
            date=day,
            mode="short",
            step="done",
            committed_at=stamp,
            sleep_hours=7.5,
            energy=2,
            if_then_when="9:00 at my desk",
            if_then_obstacle="Messages",
            good_thing="A walk",
            lesson="Sleep earlier",
        )
    )
    db.add(
        Mit(
            date=day,
            item_id=items[0].id,
            rank=1,
            estimate_min=45,
            timebox_start="09:00",
            outcome="done",
            actual_min=60,
            created_at=stamp,
        )
    )
    db.add(Mit(date=day, item_id=items[1].id, rank=2, outcome="missed", created_at=stamp))
    db.commit()

    old = today(logged_in, "2026-11-20")
    assert [(m["title"], m["done"]) for m in old["mits"]] == [
        ("Old report", True),
        ("Old call", False),
    ]
    assert (old["day"]["when"], old["day"]["win"], old["day"]["did_it"]) == (
        "9:00 at my desk",
        "A walk",
        None,
    )
    history = logged_in.get(f"{API}/history").json()
    assert history["days"] == [
        {"date": "2026-11-20", "title": "Old report", "done": True, "did_it": None}
        | {"extras_total": 1, "extras_done": 0, "win": "A walk"}
    ]
    assert (history["showed_up"], history["highlights_done"]) == ({"month": 1, "total": 1}, 1)
    assert [s["title"] for s in today(logged_in)["suggestions"]] == ["Old call"]


# ------------------------------------------------------------------------------ settings


def test_settings_are_the_nudge_times(logged_in: TestClient) -> None:
    url = f"{API}/settings"
    assert logged_in.get(url).json() == {
        "timezone": "Europe/Vilnius",
        "nudge_morning": None,
        "nudge_evening": None,
    }
    changed = logged_in.patch(url, json={"nudge_morning": "08:15", "timezone": "Europe/London"})
    assert changed.json() == {
        "timezone": "Europe/London",
        "nudge_morning": "08:15",
        "nudge_evening": None,
    }
    assert logged_in.patch(url, json={"nudge_morning": None}).json()["nudge_morning"] is None
    assert logged_in.get(url).json()["timezone"] == "Europe/London"


def test_settings_validation(logged_in: TestClient) -> None:
    url = f"{API}/settings"
    for body in (
        {"nudge_morning": "8:15"},
        {"nudge_evening": "25:00"},
        {"timezone": "Mars/Olympus"},
        {"timezone": None},
        {"work_start": "09:00"},  # the old ritual's settings are gone
        {"tags": ["deep"]},
    ):
        assert logged_in.patch(url, json=body).status_code == 422, body
    assert logged_in.get(url).json()["nudge_morning"] is None  # nothing half-saved


# --------------------------------------------------------------------------------- agent


def test_agent_status_follows_the_day(logged_in: TestClient) -> None:
    status_url = f"{API}/agent/status"
    logged_in.patch(f"{API}/settings", json={"nudge_morning": "08:30"})  # new people start off
    body = logged_in.get(status_url, params={"date": D}, headers=bearer()).json()
    assert (body["morning_done"], body["evening_done"], body["mits_total"]) == (False, False, 0)
    first = plan(logged_in, highlight="A", extras=("B",))
    tick(logged_in, first["mits"][0]["id"])
    body = logged_in.get(status_url, params={"date": D}, headers=bearer()).json()
    assert (body["morning_done"], body["evening_done"]) == (True, False)
    assert (body["mits_total"], body["mits_done"], body["streak"]) == (2, 1, 1)
    evening(logged_in, did_it="yes")
    body = logged_in.get(status_url, params={"date": D}, headers=bearer()).json()
    assert (body["morning_done"], body["evening_done"]) == (True, True)
    plan(logged_in, NEXT_DAY, highlight="C")
    body = logged_in.get(status_url, params={"date": NEXT_DAY}, headers=bearer()).json()
    assert (body["morning_done"], body["evening_done"], body["streak"]) == (True, False, 2)
    body = logged_in.get(status_url, params={"date": "2026-11-27"}, headers=bearer()).json()
    assert (body["morning_done"], body["mits_total"], body["streak"]) == (False, 0, 2)
