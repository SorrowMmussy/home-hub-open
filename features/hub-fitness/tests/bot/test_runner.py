"""The bot process: restart-safe, one instance, back-off, the outbox."""

from datetime import timedelta

import pytest
from alembic import command
from homehub import migrate
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from homehub_fitness import MIGRATIONS
from homehub_fitness.bot import handlers, texts
from homehub_fitness.bot.runner import Runner, health
from homehub_fitness.bot.telegram import parse_update
from homehub_fitness.models import Audit, BotChat, BotOutbox, Member
from homehub_fitness.services import group, members
from tests.bot.fake import (
    ANN_TG,
    GROUP,
    GROUP_ID,
    OWNER_TG,
    FakeClock,
    FakeTelegram,
    Harness,
    add_member,
    make_harness,
    make_runtime,
    setup_owner,
    user,
)

OWNER = user(OWNER_TG, "Alice", "alice")
ANN = user(ANN_TG, "Ann")


def _offset(h: Harness) -> int:
    with h.session() as db:
        row = group.get_state(db, "offset")
        return int(row.value) if row else 0


def _audits(h: Harness, action: str) -> int:
    with h.session() as db:
        return len(db.scalars(select(Audit).where(Audit.action == action)).all())


def test_update_handled_twice_changes_nothing(h: Harness) -> None:
    setup_owner(h)
    h.tg.in_chat[(GROUP_ID, ANN_TG)] = "member"
    for data in ("join:ok", "join:r1"):
        h.tg.press(ANN, data)
    final = h.tg.press(ANN, "join:r1w1")
    h.step()
    # The writes and the offset committed together: nothing is left to replay.
    assert _offset(h) == final["update_id"] + 1
    # Telegram delivers the same update again (our confirmation was lost): skipped, also
    # after a restart, which reads the saved offset.
    h.tg.redeliver = [final]
    h.step()
    restarted = Runner(h.runner.runtime, h.tg.client, h.clock, poll_timeout=0)
    h.runner.release()
    assert restarted.start(tries=1) and restarted.offset == final["update_id"] + 1
    h.tg.redeliver = [final]
    assert restarted.cycle()
    h.runner = restarted
    # The member double-taps: a second update, the same natural key (their Telegram id).
    h.tg.press(ANN, "join:r1w1")
    h.step()
    ann = h.member(ANN_TG)
    assert ann is not None
    assert h.count(Member) == 2 and _audits(h, "consent") == 1 and _audits(h, "pending") == 1
    # The owner approves twice (a slow network): one approval.
    h.tg.press(OWNER, f"approve:{ann.id}")
    h.tg.press(OWNER, f"approve:{ann.id}")
    h.tg.text(OWNER, f"/approve {ann.id}")
    h.step(2)
    assert _audits(h, "approve") == 1
    assert h.tg.texts(ANN_TG).count(texts.NOTICE_TEXT["approved"]) == 1


def test_offset_survives_a_restart(factory: sessionmaker[Session]) -> None:
    h = make_harness(factory)
    setup_owner(h)
    for n in range(3):
        h.tg.text(user(7000 + n, "P"), "hi", GROUP)  # strangers: no write per update
    h.step()
    after = h.tg.next_update
    assert _offset(h) == after  # saved once at the end of the batch
    h.runner.release()
    again = Runner(make_runtime(factory), h.tg.client, h.clock, poll_timeout=0)
    assert again.start(tries=1)
    assert again.offset == after
    h.tg.clear()
    again.cycle()
    assert h.tg.sent("getUpdates")[0]["offset"] == after


def test_second_instance_exits(factory: sessionmaker[Session]) -> None:
    h = make_harness(factory)
    h.step()
    tg2 = FakeTelegram(h.clock)
    second = Runner(make_runtime(factory), tg2.client, h.clock, poll_timeout=0)
    # While the first one beats, the second waits (every 10 s) and never polls.
    assert second.claim(tries=3) is False
    assert h.clock.slept[-2:] == [10.0, 10.0]
    assert tg2.sent("getUpdates") == []
    h.step()  # the first one still runs
    # The first one hangs for two minutes: the second takes over, the first exits in one cycle.
    h.clock.advance(120)
    assert second.claim(tries=1) is True
    assert h.runner.cycle() is False
    assert second.cycle() is True
    assert len(tg2.sent("getUpdates")) == 1
    assert h.runner.run(cycles=5) == 0  # run() too stops at once rather than loop


def test_409_backs_off_without_crashing(h: Harness) -> None:
    h.tg.fail("getUpdates", 409, description="Conflict: terminated by other getUpdates request")
    assert h.runner.cycle() is True
    assert h.clock.slept == [30.0]
    h.tg.text(user(7000, "P"), "hi")
    h.step()
    assert h.tg.texts(7000) == [texts.HINT_STRANGER]


def test_network_errors_back_off_and_recover(h: Harness) -> None:
    for _ in range(3):
        h.tg.fail("getUpdates", 0)
    h.tg.fail("getUpdates", 502)
    h.step(5)
    assert h.clock.slept == [1.0, 2.0, 4.0, 8.0]
    h.tg.fail("getUpdates", 0)
    h.step()
    assert h.clock.slept[-1] == 1.0  # a good poll resets the back-off


def test_429_waits_retry_after(h: Harness) -> None:
    h.tg.fail("sendMessage", 429, description="Too Many Requests", parameters={"retry_after": 7})
    h.tg.text(user(7000, "P"), "hi")
    h.step()
    assert 7.0 in h.clock.slept
    assert len(h.tg.sent("sendMessage", 7000)) == 2  # refused once, then sent
    h.tg.fail("getUpdates", 429, parameters={"retry_after": 12})
    h.step()
    assert h.clock.slept[-1] == 12.0


def test_outbox_is_sent_once_and_rate_limited(h: Harness) -> None:
    owner_id = setup_owner(h)
    now = h.clock.now()
    with h.session() as db:
        for n in range(3):
            group.enqueue(db, OWNER_TG, "sendMessage", {"text": f"note {n}"}, now)
        for n in range(20):
            group.enqueue(db, GROUP_ID, "sendMessage", {"text": f"group {n}"}, now)
        db.commit()
    h.step()
    assert h.tg.texts(OWNER_TG) == ["note 0", "note 1", "note 2"]
    assert len(h.tg.texts(GROUP_ID)) == 20
    assert sum(h.clock.slept) >= 60.0  # 18 a minute in a group, then a wait
    assert all(s <= 60.0 for s in h.clock.slept)
    with h.session() as db:
        rows = db.scalars(select(BotOutbox)).all()
        assert all(r.sent_at is not None and r.attempts == 1 for r in rows)
    h.tg.clear()
    h.step(2)
    assert h.tg.texts() == []  # sent once
    # A member who blocked the bot: the notice fails for good and can_dm goes off.
    ann = add_member(h, ANN_TG, "Ann", status="pending")
    with h.session() as db:
        target, actor = db.get(Member, ann), db.get(Member, owner_id)
        assert target is not None and actor is not None
        group.approve(db, target, actor, now)
        db.commit()
    h.tg.fail("sendMessage", 403, description="Forbidden: bot was blocked by the user")
    h.step(2)
    row = h.member(ANN_TG)
    assert row is not None and row.can_dm is False
    with h.session() as db:
        failed = db.scalars(select(BotOutbox).where(BotOutbox.error.is_not(None))).all()
        assert [(f.error, f.attempts) for f in failed] == [("telegram 403", 5)]


def test_group_upgrade_moves_the_chat_id(h: Harness) -> None:
    setup_owner(h)
    add_member(h, ANN_TG, "Ann")
    new_id = -1005550000001
    h.tg.service(OWNER, GROUP, migrate_to_chat_id=new_id)
    h.tg.service(OWNER, GROUP | {"id": new_id}, migrate_from_chat_id=GROUP_ID)
    h.tg.text(ANN, "/help", GROUP | {"id": new_id})
    h.tg.text(ANN, "/help", GROUP)  # the old id is not answered any more
    h.step()
    with h.session() as db:
        assert db.get(BotChat, GROUP_ID) is None
        moved = db.get(BotChat, new_id)
        assert moved is not None and moved.allowed and moved.kind == "supergroup"
    assert len(h.tg.texts(new_id)) == 1 and h.tg.texts(GROUP_ID) == []


def test_a_failing_handler_rolls_back_and_says_so(
    h: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup_owner(h)
    add_member(h, ANN_TG, "Ann")

    def half_done(turn: object, msg: object, member: Member | None, args: str) -> None:
        members.audit(turn.db, "export", turn.now, subject_id=1)  # type: ignore[attr-defined]
        raise RuntimeError("boom")

    monkeypatch.setitem(handlers.COMMANDS, "help", handlers.Command(half_done))
    msg = h.tg.text(ANN, "/help")
    h.tg.text(ANN, "/privacy")
    h.step()
    assert h.tg.texts(ANN_TG)[0] == texts.FAILED
    assert h.tg.texts(ANN_TG)[1].startswith("<b>What I share")  # the loop went on
    assert _audits(h, "export") == 0  # the half-done write is gone
    assert _offset(h) > msg["update_id"]


def test_the_bot_waits_for_the_migration(factory: sessionmaker[Session]) -> None:
    engine = factory.kw["bind"]
    command.downgrade(migrate.make_config(engine, {"fitness": MIGRATIONS}), "fitness0003")
    clock = FakeClock()
    runner = Runner(make_runtime(factory), FakeTelegram(clock).client, clock, poll_timeout=0)
    assert runner.start(tries=3) is False
    assert clock.slept == [10.0, 10.0]
    migrate.upgrade(engine, {"fitness": MIGRATIONS})
    assert runner.start(tries=1) is True


def test_health_follows_the_heartbeat(h: Harness) -> None:
    h.step()
    assert health(h.factory, h.clock.now()) is True
    assert health(h.factory, h.clock.now() + timedelta(seconds=91)) is False


def test_daily_job_purges_old_bot_rows(h: Harness) -> None:
    now = h.clock.now()
    with h.session() as db:
        group.enqueue(db, 1, "sendMessage", {"text": "old"}, now - timedelta(days=8)).sent_at = now
        code, _ = group.new_link_code(db, 1, now - timedelta(hours=1))
        members.audit(db, "export", now - timedelta(days=800), subject_id=1)
        db.commit()
    h.step()  # the first cycle of the day runs the job
    with h.session() as db:
        assert db.scalars(select(BotOutbox)).all() == []
        assert group.redeem_link_code(db, code, now) is None
        assert db.scalars(select(Audit)).all() == []


def test_unknown_updates_move_the_offset_on(h: Harness) -> None:
    h.tg.push("channel_post", {"message_id": 1, "chat": {"id": -5, "type": "channel"}})
    h.tg.push("message", {"broken": True})
    h.step()
    assert _offset(h) == h.tg.next_update
    assert parse_update({"update_id": 1, "poll": {}}) is None


def test_a_database_error_never_stops_the_loop(h: Harness, monkeypatch: pytest.MonkeyPatch) -> None:
    from sqlalchemy.exc import OperationalError

    real = h.runner.beat
    calls = {"n": 0}

    def flaky() -> bool:
        calls["n"] += 1
        if calls["n"] == 1:
            raise OperationalError("UPDATE fitness_bot_state", {}, Exception("database is locked"))
        return real()

    monkeypatch.setattr(h.runner, "beat", flaky)
    assert h.runner.run(cycles=3) == 0
    assert h.clock.slept == [5.0] and calls["n"] == 3
