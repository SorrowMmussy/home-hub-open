"""Email through the Hub API.

``/notify/email`` (the member's own), the owner's ``/group`` email requests and the mail's
numbers against ``GET /workouts/preview``. The web process never sends: an approval only marks
the row, the bot mails the code (done here by calling the service as the bot would). Addresses
are made up, on reserved domains.
"""

from datetime import date, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from homehub_fitness.bot import render_plans as rp
from homehub_fitness.config import FitnessConfig
from homehub_fitness.crypto import keyring_for
from homehub_fitness.models import Audit, BotOutbox, Email
from homehub_fitness.outbound import mail_render as mr
from homehub_fitness.services import account, emails, group, members
from homehub_fitness.services import preview as svc
from homehub_fitness.services.common import get_profile
from tests.conftest import OTHER, TODAY, login

API = "/api/fitness"
ADDRESS = "alice.w@example.org"
NONE = {"state": "none", "label": "none", "masked": None}
NOW = datetime(2026, 11, 30, 7, 30)


def _code(r: Any) -> tuple[int, str]:
    return r.status_code, r.json()["detail"]["code"]


def _mail_on(factory: sessionmaker[Session]) -> None:
    """What the bot writes at start with ``HUB_FITNESS_MAIL=smtp``."""
    with factory() as db:
        group.put_state(db, "outbound", {"mail": {"mode": "smtp"}}, NOW)
        db.commit()


def _link(factory: sessionmaker[Session], core_user_id: int, tg: int) -> None:
    with factory() as db:
        m = members.for_core_user(db, core_user_id, NOW)
        m.tg_user_id, m.can_dm = tg, True
        db.commit()


def _owner(factory: sessionmaker[Session], core_user_id: int = 2) -> None:
    with factory() as db:
        members.set_owner(db, members.for_core_user(db, core_user_id, NOW), NOW)
        db.commit()


def _bot_code(client: TestClient, factory: sessionmaker[Session], member_id: int) -> str:
    """What the bot's mail job does after the approval: make the code (it mails it)."""
    with factory() as db:
        code = emails.make_code(db, keyring_for(FitnessConfig.from_env()), member_id, NOW)
        db.commit()
    assert code is not None
    return code


V = emails.EMAIL_CONSENT_VERSION


def _stamp(owner: TestClient) -> int:
    """The stamp of the first request on the owner's card (it goes back with the decision)."""
    return int(owner.get(f"{API}/group").json()["email_requests"][0]["stamp"])


@pytest.fixture
def mail(client: TestClient, factory: sessionmaker[Session]) -> TestClient:
    """Alice (Hub user 1) with Telegram linked, Bob (user 2) the owner, mail on in the bot."""
    _mail_on(factory)
    _link(factory, 1, 5001)
    _owner(factory)
    _link(factory, 2, 5002)  # the owner reads requests in private too
    return client


def test_email_routes_need_login(anon: TestClient) -> None:
    for method, path in (
        ("get", "/notify/email"), ("put", "/notify/email"), ("delete", "/notify/email"),
        ("post", "/notify/email/confirm"), ("post", "/notify/email/code"),
        ("post", "/group/members/1/email/approve"), ("post", "/group/members/1/email/decline"),
    ):  # fmt: skip
        assert getattr(anon, method)(f"{API}{path}").status_code == 401


def test_get_email_shows_the_text_to_agree_to(
    client: TestClient, factory: sessionmaker[Session]
) -> None:
    body = client.get(f"{API}/notify/email").json()
    assert body["available"] is False  # the bot has no mail switched on
    assert {k: body[k] for k in NONE} == NONE
    assert body["consent"]["version"] == "2026-12c" == V
    assert "Google (Gmail)" in body["consent"]["text"] and "encrypted" in body["consent"]["text"]
    _mail_on(factory)
    assert client.get(f"{API}/notify/email").json()["available"] is True
    assert client.get(f"{API}/notify").json()["email"] == NONE


def test_put_email_needs_mail_on_telegram_and_consent(
    client: TestClient, factory: sessionmaker[Session]
) -> None:
    body = {"address": ADDRESS, "consent": True, "consent_version": V}
    assert _code(client.put(f"{API}/notify/email", json=body)) == (409, "mail_off")
    _mail_on(factory)
    assert _code(client.put(f"{API}/notify/email", json=body)) == (409, "no_telegram")
    _link(factory, 1, 5001)
    assert client.put(f"{API}/notify/email", json={"address": ADDRESS}).status_code == 422
    no = {"address": ADDRESS, "consent": False, "consent_version": V}
    assert client.put(f"{API}/notify/email", json=no).status_code == 422
    bad = {"address": "alice@@example.org", "consent": True, "consent_version": V}
    r = client.put(f"{API}/notify/email", json=bad)
    assert _code(r) == (422, "bad_address") and "alice@@" not in r.text
    with factory() as db:
        assert db.scalars(select(Email)).all() == []


def test_put_email_is_locked_without_the_data_key(
    mail: TestClient, factory: sessionmaker[Session]
) -> None:
    key = mail.app.state.fitness_runtime.config.data_key_file  # type: ignore[attr-defined]
    key.unlink()
    r = mail.put(
        f"{API}/notify/email", json={"address": ADDRESS, "consent": True, "consent_version": V}
    )
    assert _code(r) == (503, "locked")


def test_the_whole_way_in_the_hub(mail: TestClient, factory: sessionmaker[Session]) -> None:
    r = mail.put(
        f"{API}/notify/email", json={"address": ADDRESS, "consent": True, "consent_version": V}
    )
    assert r.json() == {
        "state": "asked",
        "label": "waiting for approval",
        "masked": "a•••@e•••.org",
    }
    assert ADDRESS not in r.text
    with factory() as db:  # the owner is told in private: kind and member id only
        (notice,) = db.scalars(select(BotOutbox)).all()
        assert notice.payload == {"kind": "email_ask", "member_id": 1}
    assert _code(mail.put(f"{API}/notify", json={"preview": "email"})) == (409, "no_email")
    assert _code(mail.post(f"{API}/notify/email/confirm", json={"code": "123456"})) == (
        409, "conflict",
    )  # fmt: skip
    bob = login(TestClient(mail.app), OTHER)
    requests = bob.get(f"{API}/group").json()["email_requests"]
    assert [(x["member_id"], x["masked"]) for x in requests] == [(1, "a•••@e•••.org")]
    assert ADDRESS not in bob.get(f"{API}/group").text
    (card,) = bob.get(f"{API}/group").json()["email_requests"]
    r = bob.post(f"{API}/group/members/1/email/approve", json={"stamp": card["stamp"]})
    assert r.json() == {"member_id": 1, "email": {"state": "approved", "label": "enter the code",
                                                   "masked": "a•••@e•••.org"}}  # fmt: skip
    again = bob.post(f"{API}/group/members/1/email/approve", json={"stamp": card["stamp"]})
    assert _code(again) == (409, "conflict")
    code = _bot_code(mail, factory, 1)
    wrong = f"{(int(code) + 1) % 10**6:06d}"
    assert _code(mail.post(f"{API}/notify/email/confirm", json={"code": wrong})) == (
        422, "code_wrong",
    )  # fmt: skip
    r = mail.post(f"{API}/notify/email/confirm", json={"code": f"{code[:3]} {code[3:]}"})
    assert r.json()["state"] == "active"
    body = mail.put(f"{API}/notify", json={"preview": "both"}).json()
    assert body["preview"] == "both" and body["email"]["state"] == "active"
    assert mail.delete(f"{API}/notify/email").json() == NONE
    assert mail.get(f"{API}/notify").json()["preview"] == "telegram"  # Telegram stays
    with factory() as db:
        actions = [a.action for a in db.scalars(select(Audit).where(Audit.subject_id == 1))]
    assert [a for a in actions if a.startswith("email_")] == [
        "email_consent", "email_ask", "email_approve", "email_confirm", "email_off",
    ]  # fmt: skip


def test_a_wrong_code_counts_through_the_api(
    mail: TestClient, factory: sessionmaker[Session]
) -> None:
    mail.put(
        f"{API}/notify/email", json={"address": ADDRESS, "consent": True, "consent_version": V}
    )
    bob = login(TestClient(mail.app), OTHER)
    bob.post(f"{API}/group/members/1/email/approve", json={"stamp": _stamp(bob)})
    code = _bot_code(mail, factory, 1)
    wrong = f"{(int(code) + 1) % 10**6:06d}"
    for _ in range(4):
        assert _code(mail.post(f"{API}/notify/email/confirm", json={"code": wrong})) == (
            422, "code_wrong",
        )  # fmt: skip
    assert _code(mail.post(f"{API}/notify/email/confirm", json={"code": wrong})) == (
        409, "code_tries",
    )  # fmt: skip
    assert _code(mail.post(f"{API}/notify/email/confirm", json={"code": code})) == (
        409, "conflict",
    )  # fmt: skip
    assert mail.post(f"{API}/notify/email/code").json()["state"] == "approved"
    with factory() as db:
        e = db.get(Email, 1)
        assert e is not None and (e.code_due, e.code_hash) == (True, None)


def test_group_email_routes_are_the_owners(
    mail: TestClient, factory: sessionmaker[Session]
) -> None:
    mail.put(
        f"{API}/notify/email", json={"address": ADDRESS, "consent": True, "consent_version": V}
    )
    any_stamp = {"stamp": 0}
    for verb in ("approve", "decline"):
        r = mail.post(f"{API}/group/members/1/email/{verb}", json=any_stamp)
        assert _code(r) == (403, "not_owner")
    bob = login(TestClient(mail.app), OTHER)
    r = bob.post(f"{API}/group/members/99/email/approve", json=any_stamp)
    assert _code(r) == (404, "not_found")
    assert bob.post(f"{API}/group/members/0/email/approve", json=any_stamp).status_code == 422
    assert bob.post(f"{API}/group/members/1/email/approve").status_code == 422  # no stamp
    r = bob.post(f"{API}/group/members/1/email/decline", json={"stamp": _stamp(bob)})
    assert r.json()["email"] == NONE
    assert mail.get(f"{API}/notify/email").json()["state"] == "none"
    with factory() as db:
        assert db.get(Email, 1) is None  # the address is gone with the decline


def test_an_address_in_use_says_nothing_of_whose(
    mail: TestClient, factory: sessionmaker[Session]
) -> None:
    mail.put(
        f"{API}/notify/email", json={"address": ADDRESS, "consent": True, "consent_version": V}
    )
    _link(factory, 2, 5002)
    bob = login(TestClient(mail.app), OTHER)
    r = bob.put(
        f"{API}/notify/email",
        json={"address": ADDRESS.upper(), "consent": True, "consent_version": V},
    )
    assert _code(r) == (409, "in_use") and "alice" not in r.text.lower()


def test_three_addresses_a_day(mail: TestClient) -> None:
    for n in range(3):
        address = {"address": f"alice{n}@example.org", "consent": True, "consent_version": V}
        assert mail.put(f"{API}/notify/email", json=address).status_code == 200
    r = mail.put(
        f"{API}/notify/email",
        json={"address": "alice9@example.org", "consent": True, "consent_version": V},
    )
    assert _code(r) == (429, "too_many")


def test_export_opens_the_address_and_forget_deletes_it(
    mail: TestClient, factory: sessionmaker[Session]
) -> None:
    mail.put(
        f"{API}/notify/email", json={"address": ADDRESS, "consent": True, "consent_version": V}
    )
    (exported,) = mail.get(f"{API}/export").json()["tables"]["fitness_emails"]
    assert exported["address"] == ADDRESS and exported["masked"] == "a•••@e•••.org"
    assert account.SEALED[("fitness_emails", "address")] == "email"
    with factory() as db:
        raw = db.get(Email, 1)
        assert raw is not None and raw.address is not None and ADDRESS.encode() not in raw.address
        assert members.has_data(db, 1) is True  # an address is data, like a profile
        runtime = mail.app.state.fitness_runtime  # type: ignore[attr-defined]
        counts = account.delete_all(runtime.ctx_for(db, 1, today=TODAY))
        db.commit()
        db.expire_all()
        assert counts["fitness_emails"] == 1 and db.get(Email, 1) is None


def test_mail_numbers_are_those_of_get_workouts_preview(
    ready: TestClient, factory: sessionmaker[Session]
) -> None:
    """The mail (text and HTML) shows the sets, reps, weights and rests the Hub answers."""
    day = date(2026, 12, 2)
    body = ready.get(f"{API}/workouts/preview", params={"date": day.isoformat()}).json()
    assert body["state"] == "planned"
    runtime = ready.app.state.fitness_runtime  # type: ignore[attr-defined]
    with factory() as db:
        ctx = runtime.ctx_for(db, 1, today=date(2026, 12, 1), now=lambda: NOW)
        profile = get_profile(ctx)
        assert profile is not None
        built = svc.build(ctx, profile, day)
    assert isinstance(built, svc.Preview)
    msg = mr.preview_mail(
        runtime.catalog, built, date(2026, 12, 1), mr.Links("example_fit_bot"), mr.Images(),
        sender="fitbot@example.org", now=NOW,
    )  # fmt: skip
    text = str(msg.get_body(("plain",)).get_content())  # type: ignore[union-attr]
    html = str(msg.get_body(("html",)).get_content())  # type: ignore[union-attr]
    for e in body["day"]["exercises"]:
        reps = rp.reps_text(e["sets"], e["rep_lo"], e["rep_hi"], e["measure"])
        rest = rp.rest_text(e["rest_s"])
        assert f"{reps} · " in text and mr.h(reps) in html
        assert rest in text and rest in html
        if e["target_weight_kg"]:
            kg = f"{rp.num(e['target_weight_kg'], 2)} kg"
            assert kg in text and kg in html
        assert f"sw_{e['slot_id']}" in text
    assert body["experience_label"] in text


def test_the_hub_approves_only_the_request_on_the_card(mail: TestClient) -> None:
    """The card's Approve sent no stamp, so an address typed after the owner
    opened the card was approved in its place."""
    mail.put(
        f"{API}/notify/email", json={"address": ADDRESS, "consent": True, "consent_version": V}
    )
    bob = login(TestClient(mail.app), OTHER)
    seen = _stamp(bob)
    assert bob.get(f"{API}/group").json()["email_requests"][0]["masked"] == "a•••@e•••.org"
    body = {"address": "zed@victim.test", "consent": True, "consent_version": V}
    assert mail.put(f"{API}/notify/email", json=body).status_code == 200
    for verb in ("approve", "decline"):
        r = bob.post(f"{API}/group/members/1/email/{verb}", json={"stamp": seen})
        assert _code(r) == (409, "changed")
    assert mail.get(f"{API}/notify/email").json()["state"] == "asked"
    old = {"address": "new@example.org", "consent": True, "consent_version": "2026-12b"}
    assert _code(mail.put(f"{API}/notify/email", json=old)) == (422, "old_consent")
