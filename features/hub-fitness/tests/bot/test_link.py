"""Linking a Hub login with a one-time code; a look-alike name gets nothing."""

from datetime import timedelta
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import select

from homehub_fitness.bot import texts
from homehub_fitness.models import BotLinkCode, Member, Weight
from homehub_fitness.services import group
from tests.bot.fake import (
    ANN_TG,
    EVE_TG,
    GROUP,
    GROUP_ID,
    OWNER_TG,
    Harness,
    add_member,
    setup_owner,
    user,
)
from tests.conftest import TODAY, Clock

OWNER = user(OWNER_TG, "Alice", "alice")
API = "/api/fitness/group"


def _code(client: TestClient, clock: Clock | None = None, h: Harness | None = None) -> str:
    if clock is not None and h is not None:
        clock.now = h.clock.now()  # the Hub's clock and the bot's agree
    r = client.post(f"{API}/link-code")
    assert r.status_code == 201, r.text
    code: str = r.json()["code"]
    return code


def test_owner_links_with_a_hub_code(h: Harness, client: TestClient) -> None:
    owner_id = setup_owner(h, link=False)
    h.tg.in_chat[(GROUP_ID, OWNER_TG)] = "creator"
    h.tg.text(OWNER, "/members")  # not linked yet: a stranger to the bot
    h.step()
    assert not any("·" in t for t in h.tg.texts(OWNER_TG))
    code = _code(client)
    assert len(code) == 11 and code[3] == code[7] == "-"
    h.tg.text(OWNER, f"/link {code}")
    h.step()
    owner = h.member(OWNER_TG)
    assert owner is not None and owner.id == owner_id and owner.role == "owner"
    assert any(t.startswith("Linked. You are the owner.") for t in h.tg.texts(OWNER_TG))
    assert owner.consent_version == texts.OWNER_CONSENT_VERSION
    assert h.tg.buttons(OWNER_TG) == ["share:r1", "share:r0"]  # the two sharing questions
    h.tg.press(OWNER, "share:r1")
    h.tg.press(OWNER, "share:r1w0")
    h.tg.text(OWNER, "/members")
    h.step()
    owner = h.member(OWNER_TG)
    assert owner is not None and owner.settings["announce_prs"] is True
    assert owner.settings["weekly_summary"] is False
    assert any("owner" in t and "·" in t for t in h.tg.texts(OWNER_TG))
    assert client.get(f"{API}/me").json()["linked"] is True


def test_same_name_other_id_is_a_stranger(h: Harness) -> None:
    """Eve copies the owner's name and @name; only the numeric id counts."""
    setup_owner(h)
    ann = add_member(h, ANN_TG, "Ann", status="pending")
    eve = user(EVE_TG, "Alice", "alice")
    h.tg.text(eve, f"/approve {ann}")
    h.tg.text(eve, f"/approve {ann}", GROUP)
    h.tg.text(eve, "/members")
    h.tg.press(eve, f"approve:{ann}")
    h.step()
    row = h.member(ANN_TG)
    assert row is not None and row.status == "pending"
    assert h.member(EVE_TG) is None
    assert texts.NOT_YOURS in h.tg.answers()
    assert not any("·" in t or "Approved" in t for t in h.tg.texts())


def test_link_moves_the_login_to_a_telegram_member_with_data(
    h: Harness, client: TestClient
) -> None:
    """Bob has a Hub login with no fitness data; his Telegram row has weigh-ins."""
    setup_owner(h)
    tg_id = add_member(h, ANN_TG, "Bob")
    with h.session() as db:
        db.add(Weight(user_id=tg_id, date=TODAY, kg=Decimal("80.5")))
        db.commit()
    client.post("/api/auth/logout")
    from tests.conftest import OTHER, login

    login(client, OTHER)
    assert client.get(f"{API}/me").json()["member_id"] == 2  # an empty Hub row for Bob
    h.tg.text(user(ANN_TG, "Bob"), f"/link {_code(client)}")
    h.step()
    row = h.member(ANN_TG)
    assert row is not None and row.id == tg_id and row.core_user_id == 2
    me = client.get(f"{API}/me").json()
    assert me == {
        "member_id": tg_id, "linked": True, "role": "member", "bot_username": "example_fit_bot"
    }  # fmt: skip
    weights = client.get("/api/fitness/export").json()["tables"]["fitness_weights"]
    assert [(w["user_id"], w["kg"]) for w in weights] == [(tg_id, 80.5)]  # the Hub sees it now
    with h.session() as db:
        assert db.get(Member, 2) is None  # the empty Hub row is gone
    assert row.consent_version == texts.CONSENT_VERSION  # what Bob agreed to: never rewritten
    assert "30 days" not in h.tg.texts(ANN_TG)[-2]  # the Hub rule from now on


def test_a_linked_member_reads_only_the_hub_rule(h: Harness, client: TestClient) -> None:
    """Bob links his Hub login: his consent says his data stays in the Hub until /forget, with
    no 30-day line (that rule is Telegram-only), and his row records that version. Removed by
    the owner, he is told the same."""
    setup_owner(h)
    client.post("/api/auth/logout")
    from tests.conftest import OTHER, login

    login(client, OTHER)
    bob = user(ANN_TG, "Bob")
    h.tg.in_chat[(GROUP_ID, ANN_TG)] = "member"
    h.tg.text(bob, f"/link {_code(client)}")
    h.step()
    shown = h.tg.texts(ANN_TG)[-2]
    assert shown.startswith("Linked.") and texts.HUB_CONSENT in shown
    assert "30 days" not in shown and "stays in the Hub until you use /forget" in shown
    row = h.member(ANN_TG)
    assert row is not None and row.core_user_id == 2
    assert row.consent_version == texts.HUB_CONSENT_VERSION
    h.tg.text(OWNER, f"/remove {row.id}")
    h.step()
    told = h.tg.texts(ANN_TG)[-1]
    assert told == texts.REMOVED_HUB and "30 days" not in told


def test_link_refused_when_both_sides_have_data(h: Harness, client: TestClient) -> None:
    setup_owner(h)
    tg_id = add_member(h, ANN_TG, "Bob")
    with h.session() as db:
        db.add(Weight(user_id=tg_id, date=TODAY, kg=Decimal("80.5")))
        db.add(Weight(user_id=2, date=TODAY, kg=Decimal("81.0")))
        db.commit()
    client.post("/api/auth/logout")
    from tests.conftest import OTHER, login

    login(client, OTHER)
    h.tg.text(user(ANN_TG, "Bob"), f"/link {_code(client)}")
    h.step()
    assert "nothing is merged" in h.tg.texts(ANN_TG)[-1]
    row = h.member(ANN_TG)
    assert row is not None and row.core_user_id is None
    assert client.get(f"{API}/me").json()["linked"] is False


def test_link_code_rules(h: Harness, client: TestClient, clock: Clock) -> None:
    """9 digits, stored hashed, 10 minutes, single use, earlier codes die, 5 wrong tries an
    hour per Telegram id, and a code posted in the group is void at once."""
    setup_owner(h, link=False)
    first = _code(client, clock, h)
    second = _code(client, clock, h)
    digits = second.replace("-", "")
    with h.session() as db:
        rows = db.scalars(select(BotLinkCode)).all()
        assert len(rows) == 1  # the first code died
        assert rows[0].code_hash == group.hash_code(digits) and digits not in rows[0].code_hash
        assert rows[0].expires_at == h.clock.now() + timedelta(minutes=10)
    h.tg.text(OWNER, f"/link {first}")
    h.step()
    assert h.tg.texts(OWNER_TG)[-1] == texts.CODE_WRONG
    # Posted in the group: void.
    h.tg.text(OWNER, f"/link {second}", GROUP)
    h.tg.text(OWNER, f"/link {second}")
    h.step()
    assert texts.CODE_IN_GROUP in h.tg.texts(GROUP_ID)
    assert h.tg.texts(OWNER_TG)[-1] == texts.CODE_WRONG
    # Expired after 10 minutes.
    third = _code(client, clock, h)
    h.clock.advance(601)
    h.tg.text(OWNER, f"/link {third}")
    h.step()
    assert h.tg.texts(OWNER_TG)[-1] == texts.CODE_WRONG
    # Five wrong tries an hour, then even a good code waits.
    h.clock.advance(-601)
    good = _code(client, clock, h)
    for n in range(5):
        h.tg.text(OWNER, f"/link {100000000 + n}")
    h.tg.text(OWNER, f"/link {good}")
    h.step()
    assert h.tg.texts(OWNER_TG)[-1] == texts.CODE_TRIES
    assert h.member(OWNER_TG) is None
    # Single use: once linked, the same code does nothing for anyone else.
    h.clock.advance(3600)
    fresh = _code(client, clock, h)
    h.clock.advance(1)
    h.tg.text(OWNER, f"/link {fresh}")
    h.tg.text(user(EVE_TG, "Eve"), f"/link {fresh}")
    h.step()
    assert h.member(OWNER_TG) is not None
    assert h.member(EVE_TG) is None and h.tg.texts(EVE_TG)[-1] == texts.CODE_WRONG


def test_open_dialogs_are_not_data_when_linking(h: Harness, client: TestClient) -> None:
    """Alice's Hub row has weigh-ins; her Telegram row only an open dialog and an action row:
    the Hub row takes the Telegram id, the other row's bookkeeping goes with it."""
    from homehub_fitness.models import BotAction, BotDialog
    from homehub_fitness.services import members

    setup_owner(h, link=False)
    tg_id = add_member(h, OWNER_TG, "Alice")
    now = h.clock.now()
    with h.session() as db:
        db.add(Weight(user_id=1, date=TODAY, kg=Decimal("70.0")))
        db.add(BotDialog(user_id=tg_id, kind="forget", step="1", data={}, updated_at=now))
        db.add(BotAction(user_id=tg_id, kind="x", chat_id=1, message_id=1, payload={},
                         created_at=now))  # fmt: skip
        db.commit()
        assert members.has_data(db, tg_id) is False and members.has_data(db, 1) is True
    h.tg.text(OWNER, f"/link {_code(client)}")
    h.step()
    owner = h.member(OWNER_TG)
    assert owner is not None and owner.id == 1 and owner.role == "owner"
    with h.session() as db:
        old = db.get(Member, tg_id)
        assert old is not None and old.status == "forgotten"
        assert db.scalars(select(BotDialog)).all() == []
        assert db.scalars(select(BotAction)).all() == []
