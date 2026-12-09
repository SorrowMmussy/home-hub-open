"""/export sends all of a member's data; /forget deletes it after two presses."""

import json

import pytest
from sqlalchemy import select

from homehub_fitness.bot import texts
from homehub_fitness.models import TELEGRAM_ID_BASE, Audit, Base, BotOutbox, Member
from homehub_fitness.services import account, group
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
from tests.conftest import TODAY
from tests.members_data import fill_member

ANN = user(ANN_TG, "Ann")
OWNER = user(OWNER_TG, "Alice", "alice")


@pytest.fixture(autouse=True)
def _fast(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HUB_FITNESS_PLAN_ITERATIONS", "30")


def _filled(h: Harness, tg_id: int, name: str) -> int:
    member_id = add_member(h, tg_id, name)
    with h.session() as db:
        fill_member(db, member_id, TODAY)
    return member_id


def test_export_document_holds_every_table(h: Harness) -> None:
    setup_owner(h)
    ann = _filled(h, ANN_TG, "Ann")
    _filled(h, BEN_TG, "Ben")
    h.tg.text(ANN, "/export")
    h.step()
    (call,) = [c for c in h.tg.calls if c.method == "sendDocument"]
    assert int(call.body["chat_id"]) == ANN_TG
    assert call.filenames == {"document": "fitness-export-2026-11-30.json"}
    data = json.loads(call.files["document"])
    tables = data["tables"]
    assert set(tables) == set(Base.metadata.tables) - account.GLOBAL_TABLES
    assert all(tables[t] for t in account.scopes()), [t for t in tables if not tables[t]]
    assert all(r["user_id"] == ann for t in account.root_tables() for r in tables[t.name])
    assert [m["id"] for m in tables["fitness_members"]] == [ann]
    with h.session() as db:
        assert db.scalar(select(Audit.subject_id).where(Audit.action == "export")) == ann
    # Private chat only, and two a day.
    h.tg.text(ANN, "/export", GROUP)
    h.tg.text(ANN, "/export")
    h.tg.text(ANN, "/export")
    h.step()
    assert len([c for c in h.tg.calls if c.method == "sendDocument"]) == 2
    assert h.tg.texts(ANN_TG)[-1] == texts.EXPORT_LIMIT
    assert texts.PRIVATE_ONLY in h.tg.texts(GROUP_ID)


def test_forget_needs_two_confirms_and_leaves_a_tombstone(h: Harness) -> None:
    setup_owner(h)
    ann = _filled(h, ANN_TG, "Ann")
    ben = _filled(h, BEN_TG, "Ben")
    with h.session() as db:
        group.enqueue(db, ANN_TG, "sendMessage", {"text": "waiting for Ann"}, h.clock.now())
        db.commit()
        ben_before = account.export(h.runner.runtime.ctx_for(db, ben, today=TODAY))["tables"]
    h.tg.fail("sendMessage", 0)  # keep the outbox row waiting this cycle
    h.tg.text(ANN, "/forget")
    h.tg.press(ANN, "forget:2")  # skipping the first press does nothing
    h.step()
    assert h.tg.answers()[-1] == texts.EXPIRED_BUTTON
    assert h.member(ANN_TG) is not None
    h.tg.text(ANN, "/forget")
    h.tg.press(ANN, "forget:x")  # cancel
    h.tg.press(ANN, "forget:1")  # the dialog is gone: expired
    h.step()
    assert texts.FORGET_CANCELLED in h.tg.texts(ANN_TG)
    assert h.tg.answers()[-1] == texts.EXPIRED_BUTTON
    h.tg.text(ANN, "/forget")
    h.tg.press(ANN, "forget:1")
    h.tg.press(ANN, "forget:2")
    h.step()
    assert h.tg.texts(ANN_TG)[-1] == texts.FORGOTTEN
    with h.session() as db:
        row = db.get(Member, ann)
        assert row is not None and row.id > TELEGRAM_ID_BASE and row.status == "forgotten"
        assert (row.tg_user_id, row.display_name, row.consent_at) == (None, None, None)
        after = account.export(h.runner.runtime.ctx_for(db, ann, today=TODAY))["tables"]
        assert all(after[t] == [] for t in account.scopes())
        assert db.scalars(select(BotOutbox).where(BotOutbox.chat_id == ANN_TG)).all() == []
        forget = db.scalars(select(Audit).where(Audit.action == "forget")).one()
        assert (forget.actor_id, forget.subject_id) == (ann, ann)
        ben_after = account.export(h.runner.runtime.ctx_for(db, ben, today=TODAY))["tables"]
        assert ben_after == ben_before  # every row of the other member, unchanged
    # From now on Ann is a stranger, and a new join would get a new id.
    h.tg.text(ANN, "/privacy")
    h.step()
    assert h.tg.texts(ANN_TG)[-1] == texts.HINT_STRANGER


def test_the_owner_forgets_in_the_hub(h: Harness) -> None:
    setup_owner(h)
    h.tg.text(OWNER, "/forget")
    h.step()
    assert h.tg.texts(OWNER_TG) == [texts.OWNER_FORGETS_IN_HUB]
    assert h.member(OWNER_TG) is not None


def test_privacy_switches(h: Harness) -> None:
    setup_owner(h)
    ann = add_member(h, ANN_TG, "Ann")
    h.tg.text(ANN, "/privacy")
    h.step()
    assert "Records announced: no" in h.tg.texts(ANN_TG)[-1]
    assert "AI reading: off on this bot" in h.tg.texts(ANN_TG)[-1]
    # the two sharing switches, and the watch switch (tests/bot/test_devices.py)
    assert h.tg.buttons(ANN_TG) == ["priv:announce_prs", "priv:weekly_summary", "priv:watch"]
    h.tg.press(ANN, "priv:announce_prs")
    h.tg.press(ANN, "priv:nonsense")
    h.step()
    row = h.member(ANN_TG)
    assert row is not None and row.settings["announce_prs"] is True
    assert "Records announced: yes" in h.tg.texts(ANN_TG)[-1]
    with h.session() as db:
        detail = db.scalar(select(Audit.detail).where(Audit.action == "privacy_change"))
        assert detail == "announce_prs:on"
        assert db.scalar(select(Audit.subject_id).where(Audit.action == "privacy_change")) == ann


def test_audit_log_of_the_group(h: Harness) -> None:
    """Joins, approvals, removals, exports and deletions leave codes and ids only."""
    setup_owner(h)
    h.tg.in_chat[(GROUP_ID, ANN_TG)] = "member"
    for data in ("join:ok", "join:r0", "join:r0w0"):
        h.tg.press(ANN, data)
    h.step()
    ann = h.member(ANN_TG)
    assert ann is not None
    h.tg.text(OWNER, f"/approve {ann.id}")
    h.tg.text(ANN, "/export")
    h.tg.text(OWNER, f"/remove {ann.id}")
    h.tg.text(ANN, "/forget")
    h.tg.press(ANN, "forget:1")
    h.tg.press(ANN, "forget:2")
    h.step(2)
    with h.session() as db:
        rows = db.scalars(select(Audit).where(Audit.subject_id == ann.id).order_by(Audit.id))
        log = [(a.action, a.detail) for a in rows]
    assert log == [
        ("consent", "v:2026-12"), ("pending", None), ("approve", "was:pending"),
        ("export", None), ("remove", None), ("forget", None),
    ]  # fmt: skip
