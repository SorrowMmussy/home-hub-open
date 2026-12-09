"""The SMTP sender: results as codes, never the server's text.

``smtplib.SMTP`` is replaced by a scripted fake; nothing opens a socket (the session guard
stays on). Addresses are made up, on reserved domains.
"""

import logging
import smtplib
from collections.abc import Callable
from email.message import EmailMessage
from pathlib import Path
from typing import Any, ClassVar

import pytest

from homehub_fitness.config import FitnessConfig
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
    mailer_for,
)

ANN = "ann.k@example.org"
BEN = "ben@example.net"
ECHO = f"5.1.1 <{ANN}>: Recipient address rejected".encode()  # servers repeat the address


class FakeSMTP:
    """Records every step; ``fail`` maps a step (or ``send:<address>``) to what it raises."""

    instances: ClassVar[list["FakeSMTP"]] = []

    def __init__(
        self,
        host: str,
        port: int,
        timeout: float,
        *,
        fail: dict[str, BaseException] | None = None,
        tls: bool = True,
    ) -> None:
        self.calls: list[str] = [f"connect {host}:{port} {timeout:g}"]
        self.fail = fail or {}
        self.tls = tls
        self.sent: list[tuple[str, list[str]]] = []
        FakeSMTP.instances.append(self)

    def _step(self, name: str) -> None:
        self.calls.append(name)
        if name in self.fail:
            raise self.fail[name]

    def ehlo(self) -> None:
        self._step("ehlo")

    def has_extn(self, name: str) -> bool:
        return self.tls and name == "starttls"

    def starttls(self, context: Any = None) -> None:
        assert context is not None
        self._step("starttls")

    def login(self, user: str, password: str) -> None:
        assert password == "app-password-for-tests"
        self._step("login")

    def send_message(
        self, msg: EmailMessage, from_addr: str, to_addrs: list[str]
    ) -> dict[str, Any]:
        self._step(f"send:{to_addrs[0]}")
        self.sent.append((from_addr, to_addrs))
        return {}

    def quit(self) -> None:
        self.calls.append("quit")

    def close(self) -> None:
        self.calls.append("close")


def factory(**kw: Any) -> Callable[..., FakeSMTP]:
    def make(host: str, port: int, timeout: float) -> FakeSMTP:
        return FakeSMTP(host, port, timeout, **kw)

    return make


@pytest.fixture
def password(tmp_path: Path) -> Path:
    path = tmp_path / "mail-password"
    path.write_text("app-password-for-tests\n")
    return path


def mailer(password: Path, **kw: Any) -> SmtpMailer:
    FakeSMTP.instances.clear()
    return SmtpMailer(
        "smtp.example.org", 587, "fitbot@example.org", password,
        "Fitness bot <fitbot@example.org>", smtp=factory(**kw),
    )  # fmt: skip


def batch(*to: str) -> list[Outgoing]:
    out = []
    for address in to:
        msg = EmailMessage()
        msg["Subject"] = "Tomorrow: Upper A"
        msg.set_content("x")
        out.append(Outgoing(msg, address))
    return out


def test_one_connection_starttls_then_the_login_then_every_mail(password: Path) -> None:
    results = mailer(password).send(batch(ANN, BEN))
    assert results == [SendResult(SENT, 250), SendResult(SENT, 250)]
    (conn,) = FakeSMTP.instances
    assert conn.calls == [
        "connect smtp.example.org:587 20", "ehlo", "starttls", "ehlo", "login",
        f"send:{ANN}", f"send:{BEN}", "quit",
    ]  # fmt: skip
    assert conn.sent[0] == ("fitbot@example.org", [ANN])  # the envelope is the account


def test_no_starttls_means_no_login_and_no_mail(password: Path) -> None:
    results = mailer(password, tls=False).send(batch(ANN))
    assert results == [SendResult(AUTH)]
    assert "login" not in FakeSMTP.instances[0].calls
    assert FakeSMTP.instances[0].sent == []


def test_a_refused_address_is_hard_and_keeps_only_the_code(password: Path) -> None:
    refused = smtplib.SMTPRecipientsRefused({ANN: (550, ECHO)})
    results = mailer(password, fail={f"send:{ANN}": refused}).send(batch(ANN, BEN))
    assert results == [SendResult(HARD, 550), SendResult(SENT, 250)]
    assert ANN not in repr(results)


def test_a_4xx_or_a_refused_message_is_soft(password: Path) -> None:
    later = smtplib.SMTPRecipientsRefused({ANN: (450, ECHO)})
    data = smtplib.SMTPDataError(552, ECHO)
    m = mailer(password, fail={f"send:{ANN}": later, f"send:{BEN}": data})
    assert m.send(batch(ANN, BEN)) == [SendResult(SOFT, 450), SendResult(SOFT, 552)]


def test_a_lost_connection_is_away_for_the_rest(password: Path) -> None:
    gone = smtplib.SMTPServerDisconnected(f"lost while sending to {ANN}")
    m = mailer(password, fail={f"send:{ANN}": gone})
    assert m.send(batch(ANN, BEN)) == [SendResult(AWAY), SendResult(AWAY)]
    assert FakeSMTP.instances[0].sent == []


def test_no_answer_at_all_is_away(password: Path) -> None:
    def down(host: str, port: int, timeout: float) -> FakeSMTP:
        raise TimeoutError("timed out")

    m = SmtpMailer("smtp.example.org", 587, "u", password, "u@example.org", smtp=down)
    assert m.send(batch(ANN)) == [SendResult(AWAY)]


def test_a_refused_login_is_auth_for_the_whole_batch(password: Path) -> None:
    refused = smtplib.SMTPAuthenticationError(535, b"5.7.8 Username and Password not accepted")
    m = mailer(password, fail={"login": refused})
    assert m.send(batch(ANN, BEN)) == [SendResult(AUTH, 535), SendResult(AUTH, 535)]
    assert FakeSMTP.instances[0].sent == []


def test_a_refused_sender_stops_the_batch(password: Path) -> None:
    limit = smtplib.SMTPSenderRefused(550, b"5.4.5 Daily user sending limit exceeded", "x")
    m = mailer(password, fail={f"send:{ANN}": limit})
    assert m.send(batch(ANN, BEN)) == [SendResult(AUTH, 550), SendResult(AUTH)]
    assert f"send:{BEN}" not in FakeSMTP.instances[0].calls


def test_no_password_connects_nothing(tmp_path: Path) -> None:
    FakeSMTP.instances.clear()
    m = SmtpMailer(
        "smtp.example.org", 587, "u", tmp_path / "missing", "u@example.org", smtp=factory()
    )
    assert m.send(batch(ANN)) == [SendResult(AUTH)]
    assert FakeSMTP.instances == []
    assert m.send([]) == []


def test_nothing_of_the_reply_reaches_a_log(
    password: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    refused = smtplib.SMTPRecipientsRefused({ANN: (550, ECHO)})
    results = mailer(password, fail={f"send:{ANN}": refused}).send(batch(ANN))
    assert results == [SendResult(HARD, 550)]
    assert ANN not in caplog.text and "rejected" not in caplog.text


def test_outgoing_hides_the_address() -> None:
    (item,) = batch(ANN)
    assert ANN not in repr(item) and ANN not in str(item)


def test_mailer_for_the_switch(password: Path) -> None:
    assert isinstance(mailer_for(FitnessConfig()), NullMailer)
    assert NullMailer().send(batch(ANN)) == [SendResult(AWAY)]
    config = FitnessConfig.from_env(
        {
            "HUB_FITNESS_MAIL": "smtp",
            "HUB_FITNESS_MAIL_HOST": "smtp.gmail.com",
            "HUB_FITNESS_MAIL_USER": "fitbot@example.org",
            "HUB_FITNESS_MAIL_FROM": "Fitness bot <fitbot@example.org>",
            "HUB_FITNESS_MAIL_PASSWORD_FILE": str(password),
        }
    )
    made = mailer_for(config)
    assert isinstance(made, SmtpMailer)
    assert (made.host, made.port, made.envelope_from) == (
        "smtp.gmail.com", 587, "fitbot@example.org",
    )  # fmt: skip


@pytest.mark.parametrize(
    "env",
    [
        {"HUB_FITNESS_MAIL": "brevo"},
        {"HUB_FITNESS_MAIL": "smtp"},  # no host, user or sender
        {"HUB_FITNESS_MAIL": "smtp", "HUB_FITNESS_MAIL_HOST": "h", "HUB_FITNESS_MAIL_USER": "u"},
        {"HUB_FITNESS_MAIL_IMAGES": "url"},  # no media address
        {"HUB_FITNESS_MEDIA_URL": "http://pictures.example.org"},  # not https
        {"HUB_FITNESS_MAIL_IMAGES": "inline"},
        {"HUB_FITNESS_MAIL_PORT": "0"},
        {"HUB_FITNESS_MAIL_DAILY_CAP": "-1"},
    ],
)
def test_bad_mail_settings_fail_at_start(env: dict[str, str]) -> None:
    with pytest.raises(ValueError):
        FitnessConfig.from_env(env)


def test_mail_settings_default_off() -> None:
    config = FitnessConfig.from_env({})
    assert (config.mail, config.mail_images, config.mail_daily_cap) == ("off", "off", 40)
    assert config.mail_provider == "Google (Gmail)"
    assert config.mail_password_file == Path("/run/secrets/fitness-mail-password")
