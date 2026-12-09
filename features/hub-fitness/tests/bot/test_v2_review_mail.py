"""Email regressions (M1 to M8 and the texts). Each test failed before its fix.

Made-up addresses on reserved domains; the mailer is the recording fake of ``test_email.py``;
the Hub's own calls (``PUT /notify/email``) run as the service in a session of their own.
"""

import contextlib
import threading
from datetime import datetime
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from homehub_fitness.bot import texts
from homehub_fitness.models import Audit, PreviewRow
from homehub_fitness.outbound.mail import HARD, SendResult
from homehub_fitness.services import emails, group, members
from homehub_fitness.services import preview as svc
from homehub_fitness.services.common import FitnessError
from tests.bot.fake import BEN_TG, Harness
from tests.bot.test_email import (
    AGREE,
    ALICE,
    ANN,
    ANN_MAIL,
    BEN,
    BEN_MAIL,
    activate,
    ask,
    later,
    mail_harness,
    owner_button,
    people,
    row,
    stamp_of,
)
from tests.bot.test_preview import TUE_18, at, member, press, say

VICTIM = "victim@example.net"


def web_ask(h: Harness, member_id: int, address: str) -> None:
    """What the Hub's ``PUT /notify/email`` does, in its own session (another process)."""
    with h.factory() as db:
        ctx = h.runner.runtime.ctx_for(db, member_id, now=h.clock.now)
        emails.ask(ctx, address, emails.EMAIL_CONSENT_VERSION)


def _ctx(h: Harness, db: Any, member_id: int) -> Any:
    return h.runner.runtime.ctx_for(db, member_id, now=h.clock.now)


# --- M1: a preview mail only to an address that is proved, checked when it is claimed -------


def test_a_preview_mail_goes_only_to_a_proved_address(
    factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The job checks the address again when it claims the row: one typed in the Hub since the
    mail was built (``asked``: never approved, never proved) must not get the workout."""
    h, mailer = mail_harness(factory)
    _, ann = people(h)
    activate(h, mailer, ANN, ann, ANN_MAIL)
    press(h, ANN, "em:ch:email")
    real = svc.build

    def build_meanwhile(ctx: Any, profile: Any, day: Any) -> Any:
        out = real(ctx, profile, day)
        web_ask(h, ann, VICTIM)  # the Hub, while the bot builds
        return out

    monkeypatch.setattr(svc, "build", build_meanwhile)
    at(h, TUE_18)
    h.step()
    r = row(h, ann)
    assert r is not None and r.state == "asked"
    assert mailer.previews(VICTIM) == [] and mailer.previews(ANN_MAIL) == []
    with h.factory() as db:
        (preview,) = db.scalars(select(PreviewRow).where(PreviewRow.user_id == ann))
        assert (preview.state, preview.reason) == ("skipped", "no_email")


# --- M2: the owner approves the request they saw, not a newer one ---------------------------


def test_an_approval_holds_only_for_the_request_it_was_given(
    factory: sessionmaker[Session],
) -> None:
    """The bot's stamp was whole seconds (a change in the same second passed); the Hub sent no
    stamp at all, so an Approve on an open card approved whatever address came since."""
    h, _ = mail_harness(factory)
    owner, ann = people(h)
    ask(h, ANN, ANN_MAIL)
    old = owner_button(h, "ok", ann)
    seen = stamp_of(h, ann)
    h.clock.advance(0.5)  # the same second
    web_ask(h, ann, "zed@victim.test")
    press(h, ALICE, old)
    r = row(h, ann)
    assert r is not None and (r.state, r.masked) == ("asked", "z•••@v•••.test")
    assert h.tg.answers()[-1] == texts.EMAIL_REQUEST_CHANGED
    with h.factory() as db:  # the Hub's route calls the same service with the card's stamp
        boss = members.get(db, owner)
        for decide in (emails.approve, emails.decline):
            with pytest.raises(FitnessError) as err:
                decide(_ctx(h, db, owner), ann, boss, seen)
            assert err.value.code == "changed"
        emails.approve(_ctx(h, db, owner), ann, boss, stamp_of(h, ann))
    r = row(h, ann)
    assert r is not None and r.state == "approved"


# --- M3: five wrong codes are five, also at the same moment ---------------------------------


def test_wrong_codes_at_the_same_moment_each_count(
    factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The try was counted in Python after a read: eight wrong codes in parallel left one
    try counted, and the right code still worked after them."""
    h, mailer = mail_harness(factory)
    _, ann = people(h)
    ask(h, ANN, ANN_MAIL)
    press(h, ALICE, owner_button(h, "ok", ann))
    later(h)
    (code,) = mailer.codes(ANN_MAIL)
    barrier, real = threading.Barrier(8), emails.row

    def together(db: Any, member_id: int) -> Any:
        found = real(db, member_id)
        barrier.wait(20)  # every request has read the row before any counts
        return found

    def guess(wrong: str) -> None:
        with h.factory() as db, contextlib.suppress(FitnessError):
            emails.confirm(_ctx(h, db, ann), wrong)

    monkeypatch.setattr(emails, "row", together)
    threads = [
        threading.Thread(target=guess, args=(f"{(int(code) + k) % 10**6:06d}",))
        for k in range(1, 9)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    monkeypatch.setattr(emails, "row", real)
    with h.factory() as db:
        with pytest.raises(FitnessError) as err:
            emails.confirm(_ctx(h, db, ann), code)
        assert err.value.code in ("code_tries", "conflict")
    r = row(h, ann)
    assert r is not None and r.state == "approved" and r.code_hash is None


# --- M4: "in use" is not a free oracle --------------------------------------------------------


def test_asking_whose_address_it_is_costs_an_ask(factory: sessionmaker[Session]) -> None:
    """``in_use`` came before the 3-a-day limit and cost nothing: any member could test
    without end whether an address was another member's."""
    h, _ = mail_harness(factory)
    _, ann = people(h)
    member(h, BEN_TG, "Ben", on=False)
    ask(h, BEN, BEN_MAIL)
    answers = set()
    with h.factory() as db:
        for n in range(5):
            try:
                emails.ask(_ctx(h, db, ann), BEN_MAIL, emails.EMAIL_CONSENT_VERSION)
            except FitnessError as exc:
                answers.add(exc.code)
            try:
                free = f"nobody{n}@example.org"
                emails.ask(_ctx(h, db, ann), free, emails.EMAIL_CONSENT_VERSION)
            except FitnessError as exc:
                answers.add(f"free:{exc.code}")
    assert answers == {"in_use", "too_many", "free:too_many"}
    with h.factory() as db:  # each refused ask is an audit row like any other
        asked = db.scalars(
            select(Audit).where(Audit.actor_id == ann, Audit.action == "email_ask")
        ).all()
        assert len(asked) == emails.ASKS_A_DAY
        assert {a.detail for a in asked} <= {None, "in_use"}


# --- M5: a result is the old address's when the address changed meanwhile --------------------


def test_a_bounce_of_the_old_address_leaves_the_new_one(factory: sessionmaker[Session]) -> None:
    h, mailer = mail_harness(factory)
    _, ann = people(h)
    ask(h, ANN, ANN_MAIL)
    press(h, ALICE, owner_button(h, "ok", ann))
    mailer.probe = lambda: web_ask(h, ann, "ann.fixed@example.org")  # while SMTP talks
    mailer.script = [SendResult(HARD, 550)]
    later(h)
    r = row(h, ann)
    assert r is not None and (r.state, r.address is not None) == ("asked", True)
    assert r.masked == "a•••@e•••.org" and texts.NOTICE_TEXT["email_bounced"] not in h.tg.texts()


# --- M6: the day's code mails survive /email off ---------------------------------------------


def test_code_mails_are_counted_after_the_row_is_gone(factory: sessionmaker[Session]) -> None:
    """``/email off`` deletes the row: counts kept on it would let anyone who needs no approval
    mail codes without end to an address nobody proved."""
    h, mailer = mail_harness(factory)
    at(h, datetime(2026, 12, 1, 7, 0))
    people(h)
    for _ in range(3):
        ask(h, ALICE, "anyone@example.net")
        later(h)
        for _ in range(2):
            press(h, ALICE, "em:new")
            later(h)
        say(h, ALICE, "/email off")
    assert len(mailer.codes("anyone@example.net")) == emails.CODE_MAILS_A_DAY
    with h.factory() as db:
        today = h.runner.bot.today()
        assert svc.mails_today(db, h.clock.now(), h.runner.runtime.config.tz, today) == 3


# --- M7: the stored code does not give the code back -----------------------------------------


def test_the_stored_code_cannot_be_worked_out_without_the_key(
    factory: sessionmaker[Session],
) -> None:
    import hashlib

    h, mailer = mail_harness(factory)
    _, ann = people(h)
    ask(h, ANN, ANN_MAIL)
    press(h, ALICE, owner_button(h, "ok", ann))
    later(h)
    (code,) = mailer.codes(ANN_MAIL)
    r = row(h, ann)
    assert r is not None and r.code_hash is not None
    plain = f"homehub-fitness/email-code|{ann}|{code}".encode()
    assert r.code_hash != hashlib.sha256(plain).hexdigest()  # the old, unkeyed form
    assert r.code_hash != hashlib.sha256(f"{ann}|{code}".encode()).hexdigest()
    keys = h.runner.bot.keys()
    assert r.code_hash == emails.hash_code(keys, ann, code)


# --- M8: a member who left can still stop the mail -------------------------------------------


def test_a_member_who_left_can_say_email_off(factory: sessionmaker[Session]) -> None:
    h, mailer = mail_harness(factory)
    _, ann = people(h)
    activate(h, mailer, ANN, ann, ANN_MAIL)
    with h.factory() as db:
        m = members.get(db, ann)
        assert m is not None
        group.mark_left(db, m, h.clock.now(), h.runner.bot.today())
        db.commit()
    h.step()  # the "you left" notice goes first
    say(h, ANN, "/email")
    assert h.tg.texts()[-1] == texts.LIMITED
    say(h, ANN, "/email off")
    assert row(h, ann) is None and h.tg.texts()[-1] == texts.EMAIL_DELETED


# --- texts: the agreed words are the ones on the message; the Hub names the bot's provider ---


def test_agreeing_records_the_words_that_were_shown(factory: sessionmaker[Session]) -> None:
    h, _ = mail_harness(factory)
    _, ann = people(h)
    say(h, ANN, "/email")
    for stale in ("em:a", "em:a:2026-12b"):  # a button under an older text
        press(h, ANN, stale)
        assert AGREE in h.tg.buttons(ANN["id"])  # the current text again, to agree to
    press(h, ANN, AGREE)
    say(h, ANN, ANN_MAIL)
    r = row(h, ann)
    assert r is not None and r.consent_version == emails.EMAIL_CONSENT_VERSION
    with h.factory() as db:
        with pytest.raises(FitnessError) as err:  # the Hub sends the version it showed
            emails.ask(_ctx(h, db, ann), "other@example.org", "2026-12b")
        assert err.value.code == "old_consent"


def test_the_consent_says_what_the_gmail_account_keeps(factory: sessionmaker[Session]) -> None:
    """Mail goes from the bot's own Gmail account, which keeps every sent mail with the whole
    address. The text must not promise that the owner never sees it or that off deletes it."""
    text = emails.consent_text("Google (Gmail)")
    assert "never the whole address" not in text
    assert "keeps a copy of each mail it sends" in text and "YouTube" in text
    h, _ = mail_harness(factory, mail_provider="Example Mail")
    with h.factory() as db:  # the Hub names what the bot published, not its own setting
        assert emails.provider(db, "Google (Gmail)") == "Example Mail"
        group.put_state(db, "outbound", None, h.clock.now())  # a bot that never ran
        assert emails.provider(db, "Google (Gmail)") == "Google (Gmail)"


# --- held, now with a test: no mail to a member who is not active; a code is the member's own --


@pytest.mark.parametrize("status", ["left", "removed", "pending"])
def test_no_preview_mail_to_a_member_who_is_not_active(
    factory: sessionmaker[Session], status: str
) -> None:
    h, mailer = mail_harness(factory)
    _, ann = people(h)
    activate(h, mailer, ANN, ann, ANN_MAIL)
    press(h, ANN, "em:ch:email")
    with h.factory() as db:
        m = members.get(db, ann)
        assert m is not None
        m.status = status
        db.commit()
    at(h, TUE_18)
    h.step()
    assert mailer.previews(ANN_MAIL) == []


def test_a_code_counts_only_in_the_members_own_private_chat(
    factory: sessionmaker[Session],
) -> None:
    from tests.bot.fake import GROUP

    h, mailer = mail_harness(factory)
    _, ann = people(h)
    member(h, BEN_TG, "Ben", on=False)
    ask(h, ANN, ANN_MAIL)
    press(h, ALICE, owner_button(h, "ok", ann))
    later(h)
    (code,) = mailer.codes(ANN_MAIL)
    say(h, ANN, code, GROUP)  # typed in the group: not the code
    say(h, BEN, code)  # Ann's code, typed by Ben: his own row has none
    r = row(h, ann)
    assert r is not None and r.state == "approved" and r.code_tries == 0
    say(h, ANN, code)
    r = row(h, ann)
    assert r is not None and r.state == "active"
