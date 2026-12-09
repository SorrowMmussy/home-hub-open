"""Tomorrow's workout by email, through the bot.

Synthetic people and made-up addresses on reserved domains. Telegram is the fake one; the mail
goes to a recording fake mailer (or to the real ``SmtpMailer`` over a fake ``smtplib.SMTP``);
the socket guard stays on. The clock starts on Monday 30 Nov 2026, 07:30 UTC; the example
profile trains Monday, Wednesday, Friday and Saturday, so Tuesday 18:00 in Vilnius is the
evening before Lower A.
"""

import logging
import re
import smtplib
from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime, timedelta
from email.message import EmailMessage
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from homehub_fitness.bot import texts
from homehub_fitness.bot.handlers import mailing
from homehub_fitness.bot.runner import Runner
from homehub_fitness.models import Audit, BotOutbox, Email, Notify, PreviewRow
from homehub_fitness.outbound.mail import (
    AUTH,
    AWAY,
    HARD,
    SENT,
    SOFT,
    NullMailer,
    Outgoing,
    SendResult,
    SmtpMailer,
)
from homehub_fitness.services import emails, members
from homehub_fitness.services import preview as svc
from homehub_fitness.services.common import FitnessError
from tests.bot.fake import (
    ANN_TG,
    BEN_TG,
    OWNER_TG,
    FakeClock,
    FakeTelegram,
    Harness,
    make_runtime,
    setup_owner,
    user,
)
from tests.bot.test_preview import TUE_18, at, member, press, say
from tests.bot.test_review import _db_path, _raw_database, _write_lock_free

ANN, BEN, ALICE = user(ANN_TG, "Ann"), user(BEN_TG, "Ben"), user(OWNER_TG, "Alice")
ANN_MAIL = "ann.k@example.org"
AGREE = f"em:a:{emails.EMAIL_CONSENT_VERSION}"  # [I agree] carries the text's version
BEN_MAIL = "ben.b@example.net"
MINUTE = 60.0


class FakeMailer:
    """Records what would go out; ``script`` answers the next sends (default: accepted)."""

    mode = "smtp"

    def __init__(self) -> None:
        self.sent: list[Outgoing] = []
        self.tried: list[Outgoing] = []
        self.script: list[SendResult] = []
        self.batches = 0
        self.probe: Any = None

    def send(self, batch: Sequence[Outgoing]) -> list[SendResult]:
        self.batches += 1
        if self.probe is not None:
            self.probe()
        out = []
        for item in batch:
            self.tried.append(item)
            result = self.script.pop(0) if self.script else SendResult(SENT, 250)
            if result.kind == SENT:
                self.sent.append(item)
            out.append(result)
        return out

    def codes(self, to: str) -> list[str]:
        found = []
        for item in self.sent:
            if item.to == to and item.message["Subject"] == "Your code for the fitness bot":
                body = item.message.get_body(("plain",))
                assert body is not None
                m = re.search(r"Your code: (\d{3}) (\d{3})", str(body.get_content()))
                assert m is not None
                found.append(m.group(1) + m.group(2))
        return found

    def previews(self, to: str) -> list[EmailMessage]:
        return [i.message for i in self.sent if i.to == to and "exercise" in i.message["Subject"]]


def mail_harness(
    factory: sessionmaker[Session], mailer: Any = None, **settings: Any
) -> tuple[Harness, Any]:
    clock = FakeClock()
    tg = FakeTelegram(clock)
    runtime = make_runtime(factory)
    config = replace(
        runtime.config, mail="smtp", mail_host="smtp.example.org", mail_user="fitbot@example.org",
        mail_from="Fitness bot <fitbot@example.org>", **settings,
    )  # fmt: skip
    mailer = mailer if mailer is not None else FakeMailer()
    runner = Runner(
        replace(runtime, config=config), tg.client, clock, poll_timeout=0, mailer=mailer
    )
    assert runner.start(tries=1)
    tg.clear()
    return Harness(runner, tg, clock, factory), mailer


@pytest.fixture
def hm(factory: sessionmaker[Session]) -> tuple[Harness, FakeMailer]:
    return mail_harness(factory)


def row(h: Harness, member_id: int) -> Email | None:
    with h.factory() as db:
        return db.get(Email, member_id)


def preview_of(h: Harness, member_id: int) -> str | None:
    with h.factory() as db:
        n = db.get(Notify, member_id)
        return n.preview if n is not None else None


def audits(h: Harness, member_id: int) -> list[str]:
    with h.factory() as db:
        found = db.scalars(
            select(Audit.action)
            .where(Audit.subject_id == member_id, Audit.action.startswith("email_"))
            .order_by(Audit.id)
        )
        return list(found)


def later(h: Harness, seconds: float = MINUTE + 1) -> None:
    """Let the mail job's next scan come (it scans at most once a minute)."""
    h.clock.advance(seconds)
    h.step()


def ask(h: Harness, who: dict[str, Any], address: str) -> None:
    """``/email``, [I agree], the address."""
    say(h, who, "/email")
    press(h, who, AGREE)
    say(h, who, address)


def owner_button(h: Harness, verb: str, member_id: int) -> str:
    """The owner's latest ``em:ok`` / ``em:no`` button for that member (with its stamp)."""
    found = [b for b in h.tg.buttons(OWNER_TG) if b.startswith(f"em:{verb}:{member_id}:")]
    assert found, h.tg.buttons(OWNER_TG)
    return found[-1]


def stamp_of(h: Harness, member_id: int) -> int:
    """The waiting request's stamp (what the owner's notice and the Hub's card carry)."""
    r = row(h, member_id)
    assert r is not None
    return emails.stamp(r)


def approve(h: Harness, member_id: int) -> None:
    press(h, ALICE, owner_button(h, "ok", member_id))


def activate(
    h: Harness, mailer: FakeMailer, who: dict[str, Any], member_id: int, address: str
) -> None:
    """The whole way: asked, approved, the code mailed and typed back."""
    ask(h, who, address)
    approve(h, member_id)
    later(h)
    (code,) = mailer.codes(address)[-1:]
    say(h, who, code)
    current = row(h, member_id)
    assert current is not None and current.state == "active"


def people(h: Harness) -> tuple[int, int]:
    owner = setup_owner(h)
    ann = member(h, ANN_TG, "Ann", on=False)
    return owner, ann


# --- the four steps -------------------------------------------------------------------------


def test_email_needs_consent_approval_and_the_code_in_that_order(
    hm: tuple[Harness, FakeMailer],
) -> None:
    h, mailer = hm
    _, ann = people(h)
    say(h, ANN, "/email")
    consent = h.tg.sent("sendMessage", ANN_TG)[-1]
    assert "Google (Gmail)" in consent["text"] and "encrypted" in consent["text"]
    assert h.tg.buttons(ANN_TG) == [AGREE, "em:x"]
    say(h, ANN, ANN_MAIL)  # before [I agree]: not taken as an address
    assert row(h, ann) is None
    press(h, ANN, AGREE)
    assert h.tg.texts(ANN_TG)[-1] == texts.EMAIL_TYPE
    say(h, ANN, ANN_MAIL)
    assert h.tg.texts(ANN_TG)[-1] == texts.EMAIL_ASKED
    r = row(h, ann)
    assert r is not None and r.state == "asked" and r.consent_version == "2026-12c"
    later(h, 3600)
    assert mailer.tried == [] and mailer.batches == 0  # nothing before the owner says yes
    approve(h, ann)
    assert texts.NOTICE_TEXT["email_approved"] in h.tg.texts(ANN_TG)
    later(h)
    (code,) = mailer.codes(ANN_MAIL)
    assert len(mailer.sent) == 1  # the code, and nothing else yet
    say(h, ANN, code)
    assert h.tg.texts(ANN_TG)[-1] == texts.EMAIL_CONFIRMED
    assert h.tg.buttons(ANN_TG) == ["em:ch:telegram", "em:ch:email", "em:ch:both", "em:off"]
    press(h, ANN, "em:ch:email")
    assert preview_of(h, ann) == "email"
    assert audits(h, ann) == [
        "email_consent", "email_ask", "email_approve", "email_code", "email_confirm",
    ]  # fmt: skip
    at(h, TUE_18)
    h.step()
    (mail,) = mailer.previews(ANN_MAIL)
    assert mail["Subject"].startswith("Tomorrow: Lower A · ")
    assert [r.channel for r in _rows(h, ann)] == ["email"] and _rows(h, ann)[0].state == "sent"
    later(h, 3600)
    assert len(mailer.previews(ANN_MAIL)) == 1  # once


def _rows(h: Harness, member_id: int) -> list[PreviewRow]:
    with h.factory() as db:
        return list(
            db.scalars(
                select(PreviewRow).where(PreviewRow.user_id == member_id).order_by(PreviewRow.id)
            )
        )


def test_no_mail_before_the_owner_approves(hm: tuple[Harness, FakeMailer]) -> None:
    h, mailer = hm
    _, ann = people(h)
    ask(h, ANN, ANN_MAIL)
    press(h, ANN, "em:ch:email")  # an old button cannot jump the queue
    assert preview_of(h, ann) in (None, "off")
    at(h, TUE_18)
    for _ in range(5):
        later(h)
    assert mailer.batches == 0
    press(h, ALICE, owner_button(h, "no", ann))  # the owner says no: the address goes
    assert row(h, ann) is None
    assert texts.NOTICE_TEXT["email_declined"] in h.tg.texts(ANN_TG)
    later(h)
    assert mailer.batches == 0


def test_owner_sees_only_a_masked_address(hm: tuple[Harness, FakeMailer]) -> None:
    h, _ = hm
    _, ann = people(h)
    ask(h, ANN, ANN_MAIL)
    notice = h.tg.sent("sendMessage", OWNER_TG)[-1]
    assert "a•••@e•••.org" in notice["text"] and ANN_MAIL not in notice["text"]
    assert "ann.k" not in str(h.tg.sent(chat_id=OWNER_TG))
    ok, no = h.tg.buttons(OWNER_TG)
    assert ok.startswith(f"em:ok:{ann}:") and no.startswith(f"em:no:{ann}:")
    approve(h, ann)
    assert h.tg.texts(OWNER_TG)[-1] == f"Approved email for Ann (id {ann})."


def test_an_old_notice_cannot_approve_a_newer_address(hm: tuple[Harness, FakeMailer]) -> None:
    h, _ = hm
    _, ann = people(h)
    ask(h, ANN, ANN_MAIL)
    old = owner_button(h, "ok", ann)
    h.clock.advance(5)
    press(h, ANN, "em:chg")
    say(h, ANN, "ann.second@example.org")
    assert owner_button(h, "ok", ann) != old
    press(h, ALICE, old)
    assert h.tg.texts(OWNER_TG)[-1] == texts.EMAIL_REQUEST_CHANGED
    assert row(h, ann).state == "asked"  # type: ignore[union-attr]
    approve(h, ann)  # the newer notice works
    assert row(h, ann).state == "approved"  # type: ignore[union-attr]


def test_member_cannot_approve_an_address(hm: tuple[Harness, FakeMailer]) -> None:
    h, mailer = hm
    _, ann = people(h)
    ask(h, ANN, ANN_MAIL)
    press(h, ANN, f"em:ok:{ann}")
    assert texts.NOT_YOURS in h.tg.answers()
    r = row(h, ann)
    assert r is not None and r.state == "asked"
    with h.factory() as db:  # the service refuses too, whoever calls it
        ctx = h.runner.runtime.ctx_for(db, ann, now=h.clock.now)
        with pytest.raises(FitnessError) as err:
            emails.approve(ctx, ann, members.get(db, ann), stamp_of(h, ann))
        assert err.value.code == "not_owner"
    later(h)
    assert mailer.batches == 0


def test_the_owners_own_address_skips_the_approval(hm: tuple[Harness, FakeMailer]) -> None:
    h, mailer = hm
    owner, _ = people(h)
    ask(h, ALICE, "alice@example.org")
    assert h.tg.texts(OWNER_TG)[-1] == texts.EMAIL_ASKED_OWNER
    later(h)
    (code,) = mailer.codes("alice@example.org")
    say(h, ALICE, code)
    assert audits(h, owner) == [
        "email_consent", "email_ask", "email_approve", "email_code", "email_confirm",
    ]  # fmt: skip


# --- the address ----------------------------------------------------------------------------


def test_address_is_sealed_and_never_logged(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture, tmp_path: Path
) -> None:
    caplog.set_level(logging.DEBUG)
    password = tmp_path / "mail-password"
    password.write_text("app-password-for-tests")
    sends: list[str] = []

    class Echoing:  # a server that repeats the address in every refusal
        def __init__(self, host: str, port: int, timeout: float) -> None:
            pass

        def ehlo(self) -> None: ...

        def has_extn(self, name: str) -> bool:
            return True

        def starttls(self, context: Any = None) -> None: ...

        def login(self, user: str, pw: str) -> None: ...

        def send_message(self, msg: Any, from_addr: str, to_addrs: list[str]) -> None:
            sends.append(msg["Subject"])
            if len(sends) > 1:
                raise smtplib.SMTPRecipientsRefused(
                    {to_addrs[0]: (550, f"<{to_addrs[0]}> no".encode())}
                )

        def quit(self) -> None: ...

        def close(self) -> None: ...

    real = SmtpMailer(
        "smtp.example.org", 587, "fitbot@example.org", password, "fitbot@example.org",
        smtp=Echoing,
    )  # fmt: skip
    h, _ = mail_harness(factory, real)
    _, ann = people(h)
    ask(h, ANN, ANN_MAIL)
    approve(h, ann)
    later(h)  # the code mail goes through
    with h.factory() as db:
        e = db.get(Email, ann)
        assert e is not None and e.address is not None and e.code_hash is not None
        assert ANN_MAIL.encode() not in e.address
    assert ANN_MAIL.encode() not in _raw_database(h)
    assert b"ann.k" not in _raw_database(h)
    press(h, ANN, "em:new")  # a second code: this time the server refuses, naming the address
    later(h)
    assert row(h, ann).state == "bounced"  # type: ignore[union-attr]
    assert row(h, ann).address is None  # type: ignore[union-attr]

    class Broken:  # a bug whose message holds the address
        mode = "smtp"

        def send(self, batch: Sequence[Outgoing]) -> list[SendResult]:
            raise RuntimeError(f"cannot send to {batch[0].to}")

    h.runner.mailer = Broken()
    ask(h, ANN, ANN_MAIL)  # a new address after a bounce: back to the owner
    approve(h, ann)
    later(h)
    text = caplog.text + "".join(str(r.args) for r in caplog.records)
    assert ANN_MAIL not in text and "ann.k" not in text
    assert ANN_MAIL not in str(h.tg.calls) and "ann.k" not in str(h.tg.calls)
    with h.factory() as db:
        details = [a.detail or "" for a in db.scalars(select(Audit))]
        assert not any("@" in d for d in details)
        assert not any("ann" in str(o.payload) for o in db.scalars(select(BotOutbox)))
        assert not any("@" in str(p.reason) for p in db.scalars(select(PreviewRow)))


def test_bad_address_is_refused_and_not_echoed(hm: tuple[Harness, FakeMailer]) -> None:
    h, _ = hm
    _, ann = people(h)
    say(h, ANN, "/email")
    press(h, ANN, AGREE)
    for bad in ("ann@@example.org", "ann@localhost", "an n@example.org", "@example.org"):
        say(h, ANN, bad)
        assert h.tg.texts(ANN_TG)[-1] == emails.BAD_ADDRESS + "."
    assert row(h, ann) is None
    say(h, ANN, "bench 100x5")  # no @: a log, not the dialog's
    assert "Bench" in h.tg.texts(ANN_TG)[-1] or "bench" in h.tg.texts(ANN_TG)[-1].lower()
    say(h, ANN, " Ann.K@Example.ORG ")  # still waiting; trimmed, the domain lower-cased
    with h.factory() as db:
        ctx = h.runner.runtime.ctx_for(db, ann, now=h.clock.now)
        assert emails.open_address(ctx, "asked")[0] == "Ann.K@example.org"


def test_an_address_in_use_is_refused_without_saying_whose(
    hm: tuple[Harness, FakeMailer],
) -> None:
    h, _ = hm
    people(h)
    ben = member(h, BEN_TG, "Ben", on=False)
    ask(h, ANN, ANN_MAIL)
    ask(h, BEN, ANN_MAIL.upper())
    assert h.tg.texts(BEN_TG)[-1] == emails.IN_USE + "."
    assert "Ann" not in h.tg.texts(BEN_TG)[-1]
    assert row(h, ben) is None
    columns = set(Email.__table__.c.keys())  # no hash of the address is kept anywhere
    assert not {c for c in columns if "hash" in c} - {"code_hash"}


def test_a_changed_address_goes_back_to_the_owner(hm: tuple[Harness, FakeMailer]) -> None:
    h, mailer = hm
    _, ann = people(h)
    activate(h, mailer, ANN, ann, ANN_MAIL)
    press(h, ANN, "em:ch:both")
    press(h, ANN, "em:chg")
    say(h, ANN, "ann.other@example.org")
    r = row(h, ann)
    assert r is not None and (r.state, r.masked) == ("asked", "a•••@e•••.org")
    assert preview_of(h, ann) == "telegram"  # the mail needs a proved address again
    ok, _ = h.tg.buttons(OWNER_TG)
    assert ok.startswith(f"em:ok:{ann}:")


# --- the code -------------------------------------------------------------------------------


def test_wrong_code_five_times_ends_the_try(hm: tuple[Harness, FakeMailer]) -> None:
    h, mailer = hm
    _, ann = people(h)
    ask(h, ANN, ANN_MAIL)
    approve(h, ann)
    later(h)
    (code,) = mailer.codes(ANN_MAIL)
    wrong = f"{(int(code) + 1) % 10**6:06d}"
    for _ in range(4):
        say(h, ANN, wrong)
        assert h.tg.texts(ANN_TG)[-1] == "That code is wrong."
    say(h, ANN, f"/email {wrong}")
    assert h.tg.texts(ANN_TG)[-1].startswith("Five wrong codes")
    assert h.tg.buttons(ANN_TG) == ["em:new"]
    say(h, ANN, code)  # the right one is void now; six digits are not taken as a code
    assert row(h, ann).state == "approved"  # type: ignore[union-attr]
    press(h, ANN, "em:new")
    later(h)
    assert len(mailer.codes(ANN_MAIL)) == 2
    say(h, ANN, mailer.codes(ANN_MAIL)[-1])
    assert row(h, ann).state == "active"  # type: ignore[union-attr]


def test_code_expires(hm: tuple[Harness, FakeMailer]) -> None:
    h, mailer = hm
    _, ann = people(h)
    ask(h, ANN, ANN_MAIL)
    approve(h, ann)
    later(h)
    (code,) = mailer.codes(ANN_MAIL)
    h.clock.advance(31 * MINUTE)
    say(h, ANN, code)
    assert h.tg.texts(ANN_TG)[-1].startswith("That code is older than 30 minutes")
    assert row(h, ann).state == "approved"  # type: ignore[union-attr]


def test_code_is_never_stored_plain(hm: tuple[Harness, FakeMailer]) -> None:
    h, mailer = hm
    _, ann = people(h)
    ask(h, ANN, ANN_MAIL)
    approve(h, ann)
    later(h)
    (code,) = mailer.codes(ANN_MAIL)
    with h.factory() as db:
        e = db.get(Email, ann)
        keys = h.runner.bot.keys()
        assert e is not None and e.code_hash == emails.hash_code(keys, ann, code)
        values = [getattr(e, c) for c in Email.__table__.c.keys()]  # noqa: SIM118
        assert code not in [str(v) for v in values]
        assert not any(code in str(o.payload) for o in db.scalars(select(BotOutbox)))


def test_code_is_mailed_by_the_bot_after_a_hub_approval(hm: tuple[Harness, FakeMailer]) -> None:
    h, mailer = hm
    owner, ann = people(h)
    ask(h, ANN, ANN_MAIL)
    with h.factory() as db:  # what POST /group/members/{id}/email/approve does
        ctx = h.runner.runtime.ctx_for(db, owner, now=h.clock.now)
        emails.approve(ctx, ann, members.get(db, owner), stamp_of(h, ann))
    assert mailer.batches == 0  # the web process never sends
    later(h)
    assert len(mailer.codes(ANN_MAIL)) == 1
    assert texts.NOTICE_TEXT["email_approved"] in h.tg.texts(ANN_TG)


# --- results of a send ----------------------------------------------------------------------


def _evening(h: Harness, mailer: FakeMailer, channel: str = "email") -> int:
    _, ann = people(h)
    activate(h, mailer, ANN, ann, ANN_MAIL)
    press(h, ANN, f"em:ch:{channel}")
    return ann


def test_hard_bounce_stops_mail_and_tells_the_member(hm: tuple[Harness, FakeMailer]) -> None:
    h, mailer = hm
    ann = _evening(h, mailer, "both")
    mailer.script = [SendResult(HARD, 550)]
    at(h, TUE_18)
    h.step()
    h.step()  # the notice waits one cycle in the outbox
    r = row(h, ann)
    assert r is not None and (r.state, r.address) == ("bounced", None)
    assert preview_of(h, ann) == "telegram"  # Telegram stays; the mail stops
    assert texts.NOTICE_TEXT["email_bounced"] in h.tg.texts(ANN_TG)
    mail = [x for x in _rows(h, ann) if x.channel == "email"]
    assert [(x.state, x.reason) for x in mail] == [("skipped", "bounced")]
    assert "email_bounce" in audits(h, ann)
    say(h, ANN, "/email")
    assert h.tg.texts(ANN_TG)[-1] == texts.email_stopped("a•••@e•••.org")
    with h.factory() as db:
        assert (
            svc.outbound(db, h.runner.runtime.catalog, "Europe/Vilnius", h.clock.now())["mail"][
                "bounced"
            ]
            == 1
        )


def test_three_soft_failures_stop_mail(hm: tuple[Harness, FakeMailer]) -> None:
    h, mailer = hm
    ann = _evening(h, mailer, "email")
    mailer.script = [SendResult(SOFT, 451)] * 3
    at(h, TUE_18)
    h.step()
    assert row(h, ann).soft_fails == 1  # type: ignore[union-attr]
    later(h, 10 * MINUTE)
    later(h, 10 * MINUTE)
    r = row(h, ann)
    assert r is not None and r.state == "bounced"
    assert preview_of(h, ann) == "off"
    (mail,) = [x for x in _rows(h, ann) if x.channel == "email"]
    assert (mail.state, mail.reason, mail.attempts) == ("failed", "error:smtp451", 3)


def test_a_server_that_is_away_counts_against_nobody(hm: tuple[Harness, FakeMailer]) -> None:
    h, mailer = hm
    ann = _evening(h, mailer, "email")
    mailer.script = [SendResult(AWAY)] * 2
    at(h, TUE_18)
    h.step()
    batches = mailer.batches
    later(h)  # the job waits 10 minutes after the server was away
    assert mailer.batches == batches
    later(h, 11 * MINUTE)
    later(h, 11 * MINUTE)
    r = row(h, ann)
    assert r is not None and (r.state, r.soft_fails) == ("active", 0)
    assert len(mailer.previews(ANN_MAIL)) == 1  # the third attempt went


def test_login_refused_stops_the_batch_and_is_reported(hm: tuple[Harness, FakeMailer]) -> None:
    h, mailer = hm
    _, ann = people(h)
    ben = member(h, BEN_TG, "Ben", on=False)
    activate(h, mailer, ANN, ann, ANN_MAIL)
    activate(h, mailer, BEN, ben, BEN_MAIL)
    press(h, ANN, "em:ch:email")
    press(h, BEN, "em:ch:email")
    mailer.script = [SendResult(AUTH, 535), SendResult(AUTH)]
    at(h, TUE_18)
    h.step()
    h.step()  # the owner's line waits one cycle in the outbox
    reasons = [x.reason for m in (ann, ben) for x in _rows(h, m) if x.channel == "email"]
    assert reasons == ["error:auth", "error:auth"]
    assert h.tg.texts(OWNER_TG).count(texts.MAIL_AUTH_FAILED) == 1
    with h.factory() as db:
        mail = svc.outbound(db, h.runner.runtime.catalog, "Europe/Vilnius", h.clock.now())["mail"]
    assert (mail["mode"], mail["state"]) == ("smtp", "auth_failed")
    batches = mailer.batches
    for _ in range(3):
        later(h, 10 * MINUTE)
    assert mailer.batches == batches  # paused: no hammering of the login
    assert row(h, ann).state == "active"  # type: ignore[union-attr]  # nobody's fault


def test_mail_caps(factory: sessionmaker[Session]) -> None:
    h, mailer = mail_harness(factory, mail_daily_cap=6)
    at(h, datetime(2026, 12, 1, 7, 0))  # Tuesday morning: every mail below is of one day
    _, ann = people(h)
    ben = member(h, BEN_TG, "Ben", on=False)
    ask(h, ANN, ANN_MAIL)
    approve(h, ann)
    later(h)
    for _ in range(2):  # 3 code mails a member a day
        press(h, ANN, "em:new")
        later(h)
    assert len(mailer.codes(ANN_MAIL)) == 3
    press(h, ANN, "em:new")
    assert "Three codes a day at most" in str(h.tg.answers()[-1])
    say(h, ANN, mailer.codes(ANN_MAIL)[-1])
    activate(h, mailer, BEN, ben, BEN_MAIL)  # 4 mails today so far
    press(h, ANN, "em:ch:email")
    press(h, BEN, "em:ch:email")
    with h.factory() as db:  # two earlier previews by mail today use up the cap of 6
        for n in range(2):
            db.add(
                PreviewRow(
                    user_id=ann, for_date=h.runner.bot.today() - timedelta(days=n + 1),
                    channel="email", state="sent", attempts=1, claimed_at=h.clock.now(),
                    sent_at=h.clock.now(),
                )
            )  # fmt: skip
        db.commit()
    at(h, TUE_18)
    h.step()
    tue = [(x.user_id, x.state, x.reason) for x in _rows(h, ann) + _rows(h, ben)]
    assert (ann, "skipped", "cap") in tue and (ben, "skipped", "cap") in tue
    assert mailer.previews(ANN_MAIL) == [] and mailer.previews(BEN_MAIL) == []


def test_mail_off_opens_no_socket(h: Harness) -> None:
    """The default bot: ``HUB_FITNESS_MAIL=off``, the NullMailer. Rows that would be due with
    mail on stay as they are; ``/email`` collects nothing."""
    assert isinstance(h.runner.mailer, NullMailer)
    _, ann = people(h)
    say(h, ANN, "/email")
    assert h.tg.texts(ANN_TG)[-1] == texts.EMAIL_OFF_HERE
    with h.factory() as db:  # an approved code and an active address, as if mail was on before
        keys = h.runner.bot.keys()
        at_ = h.clock.now()
        db.add(
            Email(
                user_id=ann, address=keys.seal(ann, "email", ANN_MAIL.encode()), masked="a",
                key_id=keys.current_id, state="active", code_tries=0, code_due=True,
                code_mails=0, consent_at=at_, consent_version="2026-12b", asked_at=at_,
                soft_fails=0, updated_at=at_,
            )
        )  # fmt: skip
        db.add(Notify(user_id=ann, preview="email", preview_time="18:00", updated_at=at_))
        db.commit()
    used: list[int] = []

    class Tripwire:
        mode = "smtp"

        def send(self, batch: Sequence[Outgoing]) -> list[SendResult]:
            used.append(len(batch))
            return []

    h.runner.mailer = Tripwire()
    at(h, TUE_18)
    for _ in range(3):
        later(h)
    assert used == [] and [x.channel for x in _rows(h, ann)] == []
    r = row(h, ann)
    assert r is not None and (r.code_hash, r.code_due) == (None, True)  # untouched
    say(h, ANN, "/email off")  # stopping still works, and deletes
    assert row(h, ann) is None and h.tg.texts(ANN_TG)[-1] == texts.EMAIL_DELETED


# --- channels and settings ------------------------------------------------------------------


def test_both_channels_and_one_tap_stops_telegram_only(hm: tuple[Harness, FakeMailer]) -> None:
    h, mailer = hm
    ann = _evening(h, mailer, "both")
    at(h, TUE_18)
    h.step()
    assert len(mailer.previews(ANN_MAIL)) == 1
    tg = [x for x in _rows(h, ann) if x.channel == "telegram"]
    assert [x.state for x in tg] == ["sent"]
    press(h, ANN, "pv:off", message_id=int((tg[0].message_ids or {})["summary"]))
    assert h.tg.texts(ANN_TG)[-1] == texts.TOMORROW_STOPPED_TG
    assert preview_of(h, ann) == "email"
    say(h, ANN, "/tomorrow 19:30")  # a new time keeps the channel as it is
    assert preview_of(h, ann) == "email"
    say(h, ANN, "/tomorrow on")
    assert preview_of(h, ann) == "both"
    say(h, ANN, "/tomorrow")
    assert "By email too" in h.tg.texts(ANN_TG)[-1]
    say(h, ANN, "/tomorrow off")
    assert preview_of(h, ann) == "off"


def test_start_mail_and_email_off(hm: tuple[Harness, FakeMailer]) -> None:
    h, mailer = hm
    ann = _evening(h, mailer, "email")
    say(h, ANN, "/start mail")  # the footer link of every mail
    assert h.tg.texts(ANN_TG)[-1] == texts.email_active("a•••@e•••.org", "email")
    say(h, ANN, "/start credits")
    assert "Pictures" in h.tg.texts(ANN_TG)[-1] or "CC BY-SA" in h.tg.texts(ANN_TG)[-1]
    press(h, ANN, "em:off")
    assert row(h, ann) is None and preview_of(h, ann) == "off"
    assert h.tg.texts(ANN_TG)[-1] == texts.EMAIL_DELETED
    assert audits(h, ann)[-1] == "email_off"
    say(h, ANN, "/email off")
    assert h.tg.texts(ANN_TG)[-1] == texts.EMAIL_NOTHING


def test_email_is_private_only(hm: tuple[Harness, FakeMailer]) -> None:
    from tests.bot.fake import GROUP

    h, _ = hm
    people(h)
    say(h, ANN, "/email", GROUP)
    assert h.tg.texts()[-1] == texts.PRIVATE_ONLY
    assert row(h, members_id(h, ANN_TG)) is None


def members_id(h: Harness, tg: int) -> int:
    m = h.member(tg)
    assert m is not None
    return m.id


def test_no_write_is_open_while_the_mail_is_sent(hm: tuple[Harness, FakeMailer]) -> None:
    h, mailer = hm
    ann = _evening(h, mailer, "email")
    path = _db_path(h)
    held: list[bool] = []
    mailer.probe = lambda: held.append(_write_lock_free(path))
    press(h, ANN, "em:chg")
    say(h, ANN, "ann.new@example.org")
    approve(h, ann)
    later(h)  # a code mail
    say(h, ANN, mailer.codes("ann.new@example.org")[-1])
    press(h, ANN, "em:ch:email")
    at(h, TUE_18)
    h.step()  # a preview mail
    assert held == [True, True]


def test_the_job_scans_at_most_once_a_minute(
    hm: tuple[Harness, FakeMailer], monkeypatch: pytest.MonkeyPatch
) -> None:
    h, _ = hm
    people(h)
    calls: list[int] = []
    real = emails.codes_due

    def counting(db: Any, today: Any) -> list[int]:
        calls.append(1)
        return real(db, today)

    monkeypatch.setattr(emails, "codes_due", counting)
    later(h)
    h.step()
    h.clock.advance(30)
    h.step()
    assert len(calls) == 1
    later(h, 31)
    assert len(calls) == 2
    assert mailing.SCAN_EVERY == 60.0
