"""The gate and the threat table's bot rows."""

import logging
from contextlib import contextmanager

import pytest
from sqlalchemy import select

from homehub_fitness.bot import handlers, texts
from homehub_fitness.bot.runner import RedactFilter
from homehub_fitness.bot.telegram import parse_update
from homehub_fitness.models import Audit, BotChat, Member
from tests.bot.fake import (
    ANN_TG,
    BEN_TG,
    BOT_NAME,
    EVE_TG,
    GROUP,
    GROUP_ID,
    OWNER_TG,
    TOKEN,
    Harness,
    add_member,
    private,
    setup_owner,
    statements,
    user,
)

OWNER = user(OWNER_TG, "Alice", "alice")
ANN = user(ANN_TG, "Ann")
OTHER_ID = -1009999999999
OTHER_GROUP = {"id": OTHER_ID, "type": "supergroup", "title": "Somewhere else"}


def _only_polls(h: Harness) -> bool:
    return {c.method for c in h.tg.calls} <= {"getUpdates"}


def test_bot_leaves_a_foreign_group(h: Harness) -> None:
    setup_owner(h)
    h.tg.bot_added(user(EVE_TG, "Eve"), OTHER_GROUP)
    h.step()
    assert [c.method for c in h.tg.calls if c.method != "getUpdates"] == ["leaveChat"]
    assert h.tg.sent("leaveChat") == [{"chat_id": OTHER_ID}]
    with h.session() as db:
        refused = db.scalars(select(Audit).where(Audit.action == "chat_refused")).all()
        assert [(a.chat_id, a.detail) for a in refused] == [(OTHER_ID, None)]
        assert db.get(BotChat, OTHER_ID) is None
    # Added by the owner: it stays and waits for /here, and answers nobody until then.
    h.tg.clear()
    h.tg.bot_added(OWNER, OTHER_GROUP)
    h.tg.text(ANN, "/help", OTHER_GROUP)
    h.step()
    assert h.tg.texts(OTHER_ID) == [texts.ADDED_BY_OWNER]
    h.tg.text(OWNER, "/here", OTHER_GROUP)
    h.step()
    assert h.tg.texts(OTHER_ID)[-1] == texts.HERE_DONE
    with h.session() as db:
        row = db.get(BotChat, OTHER_ID)
        assert row is not None and row.allowed and row.title == "Somewhere else"
        assert db.scalar(select(Audit.action).where(Audit.chat_id == OTHER_ID,
                                                    Audit.action == "chat_allowed"))  # fmt: skip


def test_foreign_chat_gets_no_reply(h: Harness) -> None:
    setup_owner(h)
    add_member(h, ANN_TG, "Ann")
    for text in ("/start", "/help", "/export", "hello", "bench 100x5", f"/here@{BOT_NAME}"):
        h.tg.text(ANN, text, OTHER_GROUP)
    h.tg.text(user(EVE_TG, "Eve"), "/here", OTHER_GROUP)  # not the owner
    h.tg.press(ANN, "priv:announce_prs", OTHER_GROUP)
    h.step()
    assert {c.method for c in h.tg.calls} <= {"getUpdates", "answerCallbackQuery"}
    assert h.tg.answers() == [None]  # the press is answered, with nothing
    with h.session() as db:
        assert db.get(BotChat, OTHER_ID) is None


def test_names_are_escaped(h: Harness) -> None:
    setup_owner(h)
    evil = user(6100, "<b>Boss</b> & <a href='x'>@all</a>", "evil")
    h.tg.in_chat[(GROUP_ID, 6100)] = "member"
    h.tg.text(evil, "hi", GROUP)
    for data in ("join:ok", "join:r0", "join:r0w0"):
        h.tg.press(evil, data)
    h.tg.text(OWNER, "/members")
    h.step(2)
    sent = h.tg.texts()
    assert any("&lt;b&gt;Boss&lt;/b&gt; &amp; &lt;a href='x'&gt;@all&lt;/a&gt;" in t for t in sent)
    assert not any("<b>Boss" in t or "<a href" in t for t in sent)
    assert all(c.body.get("parse_mode") == "HTML" for c in h.tg.calls if c.method == "sendMessage")


def test_flood_is_dropped_quietly(h: Harness) -> None:
    setup_owner(h)
    add_member(h, ANN_TG, "Ann")
    for _ in range(30):
        h.tg.text(ANN, "/help")
    h.step()
    replies = h.tg.texts(ANN_TG)
    assert replies.count(texts.help_text("active", False)) == 20
    assert replies.count(texts.SLOW_DOWN) == 1
    assert len(replies) == 21  # the other 9 are dropped without a word
    with h.session() as db:
        assert len(db.scalars(select(Audit).where(Audit.action == "flood_block")).all()) == 1
    h.clock.advance(61)
    h.tg.text(ANN, "/help")
    h.step()
    assert h.tg.texts(ANN_TG)[-1] == texts.help_text("active", False)


def test_strangers_cost_no_query(h: Harness) -> None:
    setup_owner(h)
    h.step()  # the directory is loaded
    eve = user(EVE_TG, "Eve")
    raw = [
        h.tg.text(eve, "hello", GROUP),
        h.tg.text(eve, "bench 100x5", GROUP),
        h.tg.text(eve, "anything"),
        h.tg.text(eve, "/help"),
        h.tg.text(eve, "/start"),  # asks Telegram (getChatMember), not the database
        h.tg.text(user(EVE_TG + 1, "Bot", "x") | {"is_bot": True}, "spam", GROUP),
        h.tg.text(eve, "ignored", OTHER_GROUP),
        h.tg.press(eve, "priv:announce_prs"),
    ] + [h.tg.text(user(7000 + n, f"P{n}"), "hi", GROUP) for n in range(40)]
    updates = [u for u in map(parse_update, raw) if u is not None]
    with contextmanager(statements)(h.factory) as seen:
        for update in updates:
            h.runner.handle(update)
    assert seen == []
    assert texts.NOT_IN_GROUP in h.tg.texts(EVE_TG)


def test_pending_and_left_members_are_limited(h: Harness) -> None:
    setup_owner(h)
    add_member(h, ANN_TG, "Ann", status="pending")
    add_member(h, BEN_TG, "Ben", status="left")
    ann, ben = ANN, user(BEN_TG, "Ben")
    for cmd in ("/privacy", "/export", "/members", "hello"):
        h.tg.text(ann, cmd)
    h.tg.text(ann, "/forget")
    h.step()
    ann_texts = h.tg.texts(ANN_TG)
    assert ann_texts[:4] == [texts.WAITING] * 4
    assert ann_texts[4].startswith("Delete everything")  # /forget is allowed
    h.tg.clear()
    for cmd in ("/privacy", "/start", "/link 123456789"):
        h.tg.text(ben, cmd)
    h.tg.text(ben, "/export", GROUP)  # private only, and silent in the group
    h.tg.text(ben, "/export")
    h.step()
    assert h.tg.texts(BEN_TG)[:3] == [texts.LIMITED] * 3
    assert len(h.tg.sent("sendDocument", BEN_TG)) == 1
    assert h.tg.texts(GROUP_ID) == []


def test_forwarded_and_old_messages_are_never_commands(h: Harness) -> None:
    setup_owner(h)
    add_member(h, ANN_TG, "Ann")
    h.tg.text(ANN, "/export", forward_origin={"type": "user", "date": 1})
    h.tg.text(ANN, "/export", via_bot={"id": 1, "is_bot": True, "first_name": "x"})
    h.tg.text(ANN, "/export", ago=25 * 3600)
    h.step()
    assert _only_polls(h)


def test_button_pressed_by_someone_else(h: Harness) -> None:
    setup_owner(h)
    add_member(h, ANN_TG, "Ann")
    add_member(h, BEN_TG, "Ben")
    h.tg.text(ANN, "/forget")
    h.tg.press(ANN, "forget:1")
    h.step()
    # Ben presses "Delete for good" (crafted, or on a message forwarded to him): his own
    # account has no open /forget, so nothing happens to anyone.
    h.tg.press(user(BEN_TG, "Ben"), "forget:2")
    h.tg.press(user(BEN_TG, "Ben"), "forget:2", private(ANN_TG))
    h.step()
    assert h.tg.answers()[-2:] == [texts.EXPIRED_BUTTON, texts.EXPIRED_BUTTON]
    assert h.member(ANN_TG) is not None and h.member(BEN_TG) is not None
    # An old button (over 24 h) is answered and does nothing.
    h.tg.press(ANN, "forget:2", ago=25 * 3600)
    h.step()
    assert h.tg.answers()[-1] == texts.EXPIRED_BUTTON
    assert h.member(ANN_TG) is not None


def test_no_secret_or_text_in_logs(
    h: Harness, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    caplog.set_level(logging.DEBUG)
    setup_owner(h)
    add_member(h, ANN_TG, "Zebulonia")
    secret = "my secret note 82.4 kg Zebulonia"
    h.tg.text(user(ANN_TG, "Zebulonia", "zeb_user"), secret)
    h.tg.text(user(EVE_TG, "Zebulonia"), secret, GROUP)
    h.tg.fail("sendMessage", 0)  # a network error while replying
    h.tg.fail("getUpdates", 409, description=f"Conflict for {TOKEN}")
    h.step(2)

    def boom(turn: object, msg: object, member: object, args: str) -> None:
        raise ValueError(f"handler broke on {secret} with {TOKEN}")

    monkeypatch.setitem(handlers.COMMANDS, "help", handlers.Command(boom))
    h.tg.text(user(ANN_TG, "Zebulonia"), "/help " + secret)
    h.step()
    assert "That did not work" in h.tg.texts(ANN_TG)[-1]
    logged = caplog.text
    assert "update" in logged and "ValueError" in logged  # ids and outcomes are logged
    for needle in (TOKEN, "Zebulonia", "zeb_user", "secret", "82.4", "api.telegram.org"):
        assert needle not in logged, needle
    with h.session() as db:
        details = " ".join(a.detail or "" for a in db.scalars(select(Audit)))
        assert "Zebulonia" not in details and "82.4" not in details
    # The handler's filter blanks anything shaped like a token, whatever logs it.
    record = logging.LogRecord("x", logging.INFO, "f", 1, "url /bot%s/getMe", (TOKEN,), None)
    RedactFilter().filter(record)
    assert TOKEN not in record.getMessage() and "[token]" in record.getMessage()


def test_member_rows_are_the_truth_not_the_directory(h: Harness) -> None:
    """The Hub removes a member; the bot's memory is a minute old: the row decides."""
    setup_owner(h)
    ann_id = add_member(h, ANN_TG, "Ann")
    h.step()
    with h.session() as db:
        row = db.get(Member, ann_id)
        assert row is not None
        row.status = "removed"
        db.commit()
    h.tg.text(ANN, "/privacy")
    h.step()
    assert h.tg.texts(ANN_TG) == [texts.LIMITED]
