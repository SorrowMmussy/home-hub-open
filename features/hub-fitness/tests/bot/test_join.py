"""Joining: consent first, nothing stored before the last answer, the owner approves."""

from datetime import timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select

from homehub_fitness.bot import texts
from homehub_fitness.models import Audit, BotOutbox, Member
from tests.bot.fake import (
    ANN_TG,
    BEN_TG,
    GROUP,
    GROUP_ID,
    OWNER_TG,
    Harness,
    add_member,
    setup_owner,
    user,
)

ANN = user(ANN_TG, "Ann", "ann_lifts")
OWNER = user(OWNER_TG, "Alice", "alice")


def _tables(h: Harness) -> tuple[int, int, int]:
    return h.count(Member), h.count(Audit), h.count(BotOutbox)


def test_nothing_is_stored_before_i_agree(h: Harness) -> None:
    setup_owner(h)
    h.tg.in_chat[(GROUP_ID, ANN_TG)] = "member"
    before = _tables(h)
    h.tg.text(ANN, "hello all", GROUP)  # first words in the group: one greeting, nothing kept
    h.tg.text(ANN, "anyone training today?", GROUP)
    h.step()
    greetings = [t for t in h.tg.texts(GROUP_ID) if t.startswith("Hi Ann")]
    assert len(greetings) == 1
    assert h.tg.buttons(GROUP_ID) == [f"https://t.me/{'example_fit_bot'}?start=join"]
    h.tg.text(ANN, "/start join")
    h.step()
    assert h.tg.texts(ANN_TG)[-1] == texts.CONSENT
    assert h.tg.buttons(ANN_TG) == ["join:ok", "join:no"]
    h.tg.press(ANN, "join:ok")
    h.step()
    assert h.tg.buttons(ANN_TG) == ["join:r1", "join:r0"]  # no answer chosen in advance
    h.tg.press(ANN, "join:r1")
    h.step()
    assert h.tg.buttons(ANN_TG) == ["join:r1w1", "join:r1w0"]
    assert _tables(h) == before  # agreed and answered one question: still nothing stored
    h.tg.press(ANN, "join:no")
    h.step()
    assert h.tg.texts(ANN_TG)[-1] == texts.NO_THANKS
    assert _tables(h) == before


def test_consent_then_pending_then_approved(h: Harness) -> None:
    owner_id = setup_owner(h)
    h.tg.in_chat[(GROUP_ID, ANN_TG)] = "member"
    for data in ("join:ok", "join:r1", "join:r1w0"):
        h.tg.press(ANN, data)
    h.tg.text(ANN, "/start")
    h.step(2)
    ann = h.member(ANN_TG)
    assert ann is not None and ann.status == "pending"
    assert ann.consent_version == texts.CONSENT_VERSION and ann.consent_at is not None
    assert ann.settings["announce_prs"] is True and ann.settings["weekly_summary"] is False
    assert ann.id > 1_000_000
    assert h.tg.texts(ANN_TG)[-1] == texts.WAITING
    # The owner is asked in private, with buttons for this member id only.
    assert any("wants to join" in t for t in h.tg.texts(OWNER_TG))
    assert h.tg.buttons(OWNER_TG) == [f"approve:{ann.id}", f"decline:{ann.id}"]
    h.tg.press(OWNER, f"approve:{ann.id}")
    h.step(2)
    ann = h.member(ANN_TG)
    assert ann is not None and ann.status == "active" and ann.approved_by == owner_id
    assert texts.NOTICE_TEXT["approved"] in h.tg.texts(ANN_TG)
    with h.session() as db:
        actions = [a.action for a in db.scalars(select(Audit).where(Audit.subject_id == ann.id))]
    assert actions == ["consent", "pending", "approve"]


def test_not_in_the_group_cannot_join(h: Harness) -> None:
    setup_owner(h)
    h.tg.text(ANN, "/start")
    h.tg.press(ANN, "join:r1w1")  # an old consent message: membership is checked again
    h.step()
    assert texts.NOT_IN_GROUP in h.tg.texts(ANN_TG)
    assert h.member(ANN_TG) is None


def _pending(h: Harness, tg_id: int, name: str) -> int:
    who = user(tg_id, name)
    h.tg.in_chat[(GROUP_ID, tg_id)] = "member"
    for data in ("join:ok", "join:r0", "join:r0w1"):
        h.tg.press(who, data)
    h.step()
    row = h.member(tg_id)
    assert row is not None and row.status == "pending"
    return row.id


def _end_state(h: Harness, member_id: int) -> tuple[object, ...]:
    with h.session() as db:
        m = db.get(Member, member_id)
        assert m is not None
        actions = [a.action for a in db.scalars(select(Audit).where(Audit.subject_id == m.id))]
        return (m.status, m.approved_by, m.delete_after, tuple(actions))


def test_owner_approves_in_group_private_and_hub(h: Harness, client: TestClient) -> None:
    """Three paths, same end state: a private button, /approve in the group, the Hub."""
    owner_id = setup_owner(h)
    a = _pending(h, 6001, "Aa")
    b = _pending(h, 6002, "Bb")
    c = _pending(h, 6003, "Cc")
    h.tg.press(OWNER, f"approve:{a}")
    reply = {"message_id": 77, "from": user(6002, "Bb"), "chat": GROUP, "date": h.clock.ts()}
    h.tg.text(OWNER, "/approve", GROUP, reply_to_message=reply)
    h.step()
    assert client.post(f"/api/fitness/group/members/{c}/approve").status_code == 200
    h.step()  # the bot sends the Hub's notice
    states = {_end_state(h, m) for m in (a, b, c)}
    assert states == {("active", owner_id, None, ("consent", "pending", "approve"))}
    for tg in (6001, 6002, 6003):
        assert texts.NOTICE_TEXT["approved"] in h.tg.texts(tg)
    assert "Approved Bb" in " ".join(h.tg.texts(GROUP_ID))
    # Pressing an old Approve button again changes nothing and is still answered.
    h.tg.press(OWNER, f"approve:{a}")
    h.step()
    assert h.tg.answers()[-1] == "This member is not waiting for approval"
    assert _end_state(h, a) == ("active", owner_id, None, ("consent", "pending", "approve"))


def test_owner_declines_and_the_row_is_forgotten(h: Harness) -> None:
    setup_owner(h)
    a = _pending(h, 6001, "Aa")
    h.tg.text(OWNER, f"/decline {a}")
    h.step(2)
    with h.session() as db:
        row = db.get(Member, a)
        assert row is not None and row.status == "forgotten" and row.tg_user_id is None
    assert texts.NOTICE_TEXT["declined"] in h.tg.texts(6001)
    assert h.member(6001) is None


def test_member_cannot_approve(h: Harness) -> None:
    setup_owner(h)
    ben = add_member(h, BEN_TG, "Ben")
    a = _pending(h, 6001, "Aa")
    h.tg.press(user(BEN_TG, "Ben"), f"approve:{a}")
    h.tg.text(user(BEN_TG, "Ben"), f"/approve {a}")
    h.tg.text(user(BEN_TG, "Ben"), f"/approve {a}", GROUP)
    h.tg.text(user(BEN_TG, "Ben"), f"/remove {ben}", GROUP)
    h.step()
    row = h.member(6001)
    assert row is not None and row.status == "pending"
    assert h.tg.answers()[-1] == texts.NOT_YOURS
    assert texts.OWNER_ONLY in h.tg.texts(BEN_TG)
    assert not [t for t in h.tg.texts(GROUP_ID) if "Approved" in t or "Removed" in t]
    ben_row = h.member(BEN_TG)
    assert ben_row is not None and ben_row.status == "active"


def test_leaving_the_group_starts_the_30_days(h: Harness) -> None:
    setup_owner(h)
    ann = add_member(h, ANN_TG, "Ann")
    h.tg.in_chat[(GROUP_ID, ANN_TG)] = "left"
    h.tg.service(ANN, GROUP, left_chat_member=ANN)
    h.step(2)
    row = h.member(ANN_TG)
    assert row is not None and row.status == "left"
    assert row.delete_after == h.runner.bot.today() + timedelta(days=30)
    assert texts.NOTICE_TEXT["left"] in h.tg.texts(ANN_TG)
    # Back in the group: the owner is asked again; nothing changes by itself.
    h.tg.in_chat[(GROUP_ID, ANN_TG)] = "member"
    h.tg.service(OWNER, GROUP, new_chat_members=[ANN])
    h.step(2)
    assert any("is back in the group" in t for t in h.tg.texts(OWNER_TG))
    assert h.tg.buttons(OWNER_TG) == [f"approve:{ann}", f"decline:{ann}"]
    # 30 days later the daily job deletes what is left.
    h.clock.advance(31 * 86_400)
    h.step()
    with h.session() as db:
        gone = db.get(Member, ann)
        assert gone is not None and gone.status == "forgotten" and gone.tg_user_id is None
        assert db.scalar(select(Audit.detail).where(Audit.action == "forget")) == "expired"
