"""Notification choices and the preview through the Hub API.

``GET`` and ``PUT /notify``, ``GET /workouts/preview`` and ``GET /agent/outbound``. The web
process never sends: it stores the member's choice and shows what the bot would send.
"""

from datetime import date, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select
from sqlalchemy.orm import Session, sessionmaker

from homehub_fitness.importers.base import PriceObservation
from homehub_fitness.models import Audit, Notify, PreviewRow
from homehub_fitness.services import account, group, members, prices_import
from tests.conftest import OTHER, TODAY, Clock, login

API = "/api/fitness"
DEFAULTS = {
    "tz": None,
    "preview": "off",
    "preview_time": "18:00",
    "cards": "new",
    "recap": False,
    "ask_effort": False,
    "updated_at": None,
    "tz_default": "Europe/Vilnius",
    "telegram": {"linked": False, "can_dm": False},
    "email": {"state": "none", "label": "none", "masked": None},
}


def _link(factory: sessionmaker[Session], core_user_id: int = 1, can_dm: bool = True) -> None:
    with factory() as db:
        hub = members.by_core_user(db, core_user_id)
        assert hub is not None
        hub.tg_user_id, hub.can_dm = 5001, can_dm
        db.commit()


def _code(r: Any) -> tuple[int, str]:
    return r.status_code, r.json()["detail"]["code"]


def test_notify_defaults_and_every_field(
    client: TestClient, factory: sessionmaker[Session]
) -> None:
    assert client.get(f"{API}/notify").json() == DEFAULTS  # no profile needed, no row made
    with factory() as db:
        assert db.scalars(select(Notify)).all() == []
    assert client.put(f"{API}/notify", json={}).json() == DEFAULTS
    assert client.put(f"{API}/notify", json={"preview": "off", "cards": "new"}).json() == DEFAULTS
    with factory() as db:  # nothing changed: still no row
        assert db.scalars(select(Notify)).all() == []
    body = client.put(f"{API}/notify", json={"preview_time": "19:15", "cards": "all"}).json()
    assert (body["preview_time"], body["cards"], body["preview"]) == ("19:15", "all", "off")
    assert body["updated_at"] == "2026-11-30T07:30:00"
    body = client.put(f"{API}/notify", json={"tz": "Europe/London"}).json()
    assert (body["tz"], body["preview_time"]) == ("Europe/London", "19:15")  # the rest stays
    body = client.put(f"{API}/notify", json={"tz": "Europe/Vilnius"}).json()
    assert body["tz"] is None  # the module's own zone is the default
    client.put(f"{API}/notify", json={"tz": "Europe/Oslo"})
    assert client.put(f"{API}/notify", json={"tz": None}).json()["tz"] is None
    assert client.get(f"{API}/notify").json() == body


def test_notify_needs_login(anon: TestClient) -> None:
    assert anon.get(f"{API}/notify").status_code == 401
    assert anon.put(f"{API}/notify", json={"cards": "all"}).status_code == 401
    assert anon.get(f"{API}/workouts/preview").status_code == 401


@pytest.mark.parametrize(
    ("body", "status", "code"),
    [
        ({"tz": "Mars/Olympus"}, 422, "bad_zone"),
        ({"tz": "../../etc/passwd"}, 422, "bad_zone"),
        ({"tz": "Europe"}, 422, "bad_zone"),
        ({"tz": "America/New_York"}, 422, "far_zone"),
        ({"tz": "Asia/Tokyo"}, 422, "far_zone"),
        ({"preview_time": "18:10"}, 422, "bad_time"),
        ({"preview_time": "05:45"}, 422, "bad_time"),
        ({"preview_time": "22:15"}, 422, "bad_time"),
        ({"preview_time": "7:00"}, 422, "bad_time"),
        ({"preview_time": "25:00"}, 422, "bad_time"),
        ({"preview_time": "ab:cd"}, 422, "bad_time"),
        ({"preview": "telegram"}, 409, "no_telegram"),
        ({"preview": "email"}, 409, "no_email"),
        ({"preview": "both"}, 409, "no_email"),
        ({"recap": True}, 409, "no_telegram"),  # both switches come in Telegram
        ({"ask_effort": True}, 409, "no_telegram"),
    ],
)
def test_notify_refuses(
    client: TestClient, factory: sessionmaker[Session], body: dict[str, Any], status: int, code: str
) -> None:
    assert _code(client.put(f"{API}/notify", json=body)) == (status, code)
    with factory() as db:
        assert db.scalars(select(Notify)).all() == []


@pytest.mark.parametrize(
    "body",
    [
        {"preview": "sms"},
        {"cards": "some"},
        {"preview_time": "18:00:00"},
        {"tz": "x" * 41},
        {"recap": "maybe"},  # the switches are true or false
        {"user_id": 2},
    ],
)
def test_notify_schema_errors_are_422(client: TestClient, body: dict[str, Any]) -> None:
    assert client.put(f"{API}/notify", json=body).status_code == 422


def test_telegram_preview_needs_a_linked_account(
    client: TestClient, factory: sessionmaker[Session]
) -> None:
    assert _code(client.put(f"{API}/notify", json={"preview": "telegram"})) == (409, "no_telegram")
    _link(factory, can_dm=False)
    body = client.put(f"{API}/notify", json={"preview": "telegram"}).json()
    assert body["preview"] == "telegram"
    assert body["telegram"] == {"linked": True, "can_dm": False}  # the Hub can say "open the bot"
    client.put(f"{API}/notify", json={"preview_time": "20:00"})  # no second audit row
    assert client.put(f"{API}/notify", json={"preview": "off"}).json()["preview"] == "off"
    with factory() as db:
        codes = db.execute(
            select(Audit.action, Audit.actor_id, Audit.subject_id, Audit.detail).order_by(Audit.id)
        ).all()
    assert [tuple(c) for c in codes if c[0].startswith("preview")] == [
        ("preview_on", 1, 1, None),
        ("preview_off", 1, 1, None),
    ]


def test_notify_is_per_member(client: TestClient, factory: sessionmaker[Session]) -> None:
    client.put(f"{API}/notify", json={"preview_time": "07:00"})
    client.post("/api/auth/logout")
    login(client, OTHER)
    assert client.get(f"{API}/notify").json() == DEFAULTS
    client.put(f"{API}/notify", json={"cards": "none"})
    with factory() as db:
        found = {n.user_id: (n.preview_time, n.cards) for n in db.scalars(select(Notify))}
    assert found == {1: ("07:00", "new"), 2: ("18:00", "none")}


# --- GET /workouts/preview ---------------------------------------------------------------------


def test_preview_shows_the_plans_numbers(ready: TestClient) -> None:
    """the preview of a date holds the same sets, reps, targets and rests as the plan."""
    for day in ("2026-12-02", "2026-12-04", "2026-12-05"):
        plan = ready.get(f"{API}/workouts/plan", params={"date": day}).json()
        preview = ready.get(f"{API}/workouts/preview", params={"date": day}).json()
        assert plan["state"] == preview["state"] == "planned"
        assert preview["for_date"] == day and preview["is_deload"] is plan["is_deload"]
        assert preview["experience"] == "some" and preview["experience_label"] == "Intermediate"
        assert preview["day"]["name"] == plan["day"]["name"]
        assert preview["day"]["est_min"] == plan["day"]["est_min"]
        assert len(preview["day"]["exercises"]) == len(plan["day"]["exercises"])
        for got, want in zip(preview["day"]["exercises"], plan["day"]["exercises"], strict=True):
            assert {k: got[k] for k in want} == want  # every field of the plan, unchanged
            assert set(got) - set(want) == {"name_lt", "load", "known", "media"}
            assert got["known"] is False  # nothing logged yet
            assert got["media"] is None or len(got["media"]["steps"]) >= 3


def test_preview_defaults_to_tomorrow_and_skips_rest_days(ready: TestClient, clock: Clock) -> None:
    body = ready.get(f"{API}/workouts/preview").json()  # Monday: tomorrow is a rest day
    assert body == {
        "state": "skipped",
        "for_date": "2026-12-01",
        "reason": "rest",
        "next": {"date": "2026-12-02", "name": "Lower A"},
    }
    clock.set(TODAY + timedelta(days=1))
    body = ready.get(f"{API}/workouts/preview").json()
    assert (body["state"], body["for_date"], body["day"]["name"]) == (
        "planned", "2026-12-02", "Lower A",
    )  # fmt: skip
    # A session that exists for that day is no preview any more.
    w = ready.post(f"{API}/workouts", json={"date": "2026-12-02", "client_id": "w1"})
    assert w.status_code == 201
    body = ready.get(f"{API}/workouts/preview").json()
    assert (body["state"], body["reason"]) == ("skipped", "started")
    assert ready.get(f"{API}/workouts/preview", params={"date": "1999-01-01"}).status_code == 422


def test_preview_knows_what_was_done_before(ready: TestClient, clock: Clock) -> None:
    w = ready.post(f"{API}/workouts", json={"date": "2026-11-30", "client_id": "w1"}).json()
    we = w["exercises"][0]
    for i in range(we["sets_planned"]):
        body = {"workout_exercise_id": we["id"], "set_index": i, "weight_kg": 60,
                "reps": we["rep_hi"], "done": True, "client_ts": 1}  # fmt: skip
        assert ready.put(f"{API}/workouts/{w['id']}/sets/s{i}", json=body).status_code == 200
    assert ready.post(f"{API}/workouts/{w['id']}/finish", json={}).status_code == 200
    clock.set(date(2026, 12, 6))  # Sunday: tomorrow is Upper A again
    preview = ready.get(f"{API}/workouts/preview").json()
    first, second = preview["day"]["exercises"][:2]
    assert first["exercise_id"] == we["exercise_id"] and first["known"] is True
    assert second["known"] is False
    assert first["target_weight_kg"] == 62.5 and first["delta_kg"] == 2.5
    assert first["suggestion"]["kind"] == "increase"
    plan = ready.get(f"{API}/workouts/plan", params={"date": "2026-12-07"}).json()
    assert plan["day"]["exercises"][0]["delta_kg"] == 2.5
    assert plan["day"]["exercises"][1]["delta_kg"] is None


def test_preview_needs_a_profile(client: TestClient) -> None:
    assert _code(client.get(f"{API}/workouts/preview")) == (409, "no_profile")


# --- GET /agent/outbound -----------------------------------------------------------------------


NO_PRICES = {"mode": None, "state": None, "last_run_on": None, "saved_on": None, "prices": 0}


def test_agent_outbound_counts_and_states_only(
    anon: TestClient, factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HUB_AGENT_TOKEN", "s3cret-agent")
    url = f"{API}/agent/outbound"
    assert anon.get(url).status_code == 401
    assert anon.get(url, headers={"Authorization": "Bearer nope"}).status_code == 401
    headers = {"Authorization": "Bearer s3cret-agent"}
    assert anon.get(url, headers=headers).json() == {  # the bot never ran: no modes known
        "preview": {"mode": None, "sent_today": 0, "failed_today": 0},
        "linkcheck": {"mode": None, "checked_at": None, "dead": 0},
        "mail": {"mode": None, "state": None, "sent_today": 0, "bounced": 0},
        "garmin": {"mode": None, "state": None, "last_pull_at": None},
        "prices": NO_PRICES,
    }
    now = datetime(2026, 11, 30, 7, 30)
    with factory() as db:
        group.put_state(
            db, "outbound", {"preview": {"mode": "on"}, "linkcheck": {"mode": "off"}}, now
        )
        rows = [
            ("telegram", "sent", now - timedelta(hours=1)),
            ("telegram", "sent", now - timedelta(hours=9, minutes=31)),  # yesterday in Vilnius
            ("telegram", "failed", now - timedelta(minutes=5)),
            ("telegram", "skipped", now),
            ("now", "sent", now),  # asked for by the member: not one of the bot's own sends
        ]
        for n, (channel, state, at) in enumerate(rows):
            db.add(
                PreviewRow(
                    user_id=1, for_date=date(2026, 12, 1) + timedelta(days=n), channel=channel,
                    state=state, attempts=1, claimed_at=at,
                    sent_at=at if state == "sent" else None,
                )
            )  # fmt: skip
        db.commit()
    body = anon.get(url, headers=headers).json()
    assert body == {
        "preview": {"mode": "on", "sent_today": 1, "failed_today": 1},
        "linkcheck": {"mode": "off", "checked_at": None, "dead": 0},
        "mail": {"mode": None, "state": None, "sent_today": 0, "bounced": 0},
        "garmin": {"mode": None, "state": None, "last_pull_at": None},
        "prices": NO_PRICES,
    }
    with factory() as db:  # the owner's Garmin key was refused
        garmin = {"mode": "personal", "state": "key_expired", "last_pull_at": "2026-11-29T06:00:00"}
        group.put_state(db, "outbound", {"garmin": garmin}, now)
        db.commit()
    assert anon.get(url, headers=headers).json()["garmin"] == garmin
    with factory() as db:  # a bad week, and what the table holds
        facts = {"mode": "on", "state": "blocked", "last_run_on": "2026-11-30", "priced": 6}
        group.put_state(db, "outbound", {"prices": facts}, now)
        obs = PriceObservation("eggs", "maxima", 2.79, 10, "pcs", 0.279, date(2026, 11, 30))
        prices_import.save(db, "barbora", [obs], now)
        db.commit()
    assert anon.get(url, headers=headers).json()["prices"] == {
        "mode": "on", "state": "blocked", "last_run_on": "2026-11-30",
        "saved_on": "2026-11-30", "prices": 1,
    }  # fmt: skip


# --- export and delete -------------------------------------------------------------------------


def test_export_and_delete_cover_both_tables(
    client: TestClient, factory: sessionmaker[Session]
) -> None:
    client.put(f"{API}/notify", json={"preview_time": "19:00"})
    with factory() as db:
        db.add(
            PreviewRow(
                user_id=1, for_date=TODAY, channel="telegram", state="sent", attempts=1,
                claimed_at=datetime(2026, 11, 29, 16), sent_at=datetime(2026, 11, 29, 16),
                message_ids={"summary": 7, "cards": []},
            )
        )  # fmt: skip
        db.add(Notify(user_id=2, preview_time="07:00"))
        db.commit()
    tables = client.get(f"{API}/export").json()["tables"]
    assert [r["preview_time"] for r in tables["fitness_notify"]] == ["19:00"]
    assert [r["state"] for r in tables["fitness_previews"]] == ["sent"]
    scopes = account.scopes()
    assert scopes["fitness_notify"].via is None and scopes["fitness_previews"].via is None
    assert "fitness_previews" in account.BOOKKEEPING  # a history of sends is not data
    assert "fitness_notify" not in account.BOOKKEEPING  # the member's choice is
    with factory() as db:
        assert members.has_data(db, 1) is True
        db.execute(delete(Notify).where(Notify.user_id == 1))
        db.commit()
        assert members.has_data(db, 1) is False  # only the send history is left
        runtime = client.app.state.fitness_runtime  # type: ignore[attr-defined]
        counts = account.delete_all(runtime.ctx_for(db, 1, today=TODAY))
        db.commit()
        assert counts["fitness_previews"] == 1
        assert db.scalars(select(PreviewRow)).all() == []
        assert [n.user_id for n in db.scalars(select(Notify))] == [2]  # the other member's stays
