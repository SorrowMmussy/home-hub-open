"""Sending mail (switch ``HUB_FITNESS_MAIL``, off by default).

Made for a Gmail account of the bot's own, SMTP on port 587 with STARTTLS and an
app password; the ``From`` is that account. Changing provider is settings, not code.

- :class:`Mailer` is the protocol the bot's mail job sends through: :class:`SmtpMailer`,
  :class:`NullMailer` (the default: it opens nothing and sends nothing) and the tests'
  recording fake. :func:`mailer_for` picks one from the config.
- One connection per batch, 20 s timeout, STARTTLS with the system's certificate check before
  the login (a server without STARTTLS is never sent to in the clear). The password is read
  from its file for each batch and kept nowhere else.
- Each message gets a :class:`SendResult`: ``sent``; ``hard`` (the server refused the address:
  5xx at RCPT); ``soft`` (this message got a 4xx, or the message itself was refused: counted
  against the address, 3 in a row stop it); ``away`` (the server could not be reached, or the
  connection was lost: tried again later, never counted against anyone); ``auth`` (the account
  cannot send: login refused, sender refused, no STARTTLS, no password; the batch stops).
  It carries the SMTP status code and never text: ``smtplib``'s exceptions hold the server's
  reply, which often repeats the address, so they are caught here and only the number
  leaves.

The recipient's address is opened by the job, travels in :class:`Outgoing` (whose ``repr``
hides it) and is never logged. Only this module imports ``smtplib`` (a test checks).
"""

import smtplib
import ssl
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from email.message import EmailMessage
from email.utils import parseaddr
from pathlib import Path
from typing import Any, Protocol

from homehub_fitness.config import FitnessConfig

SENT, HARD, SOFT, AWAY, AUTH = "sent", "hard", "soft", "away", "auth"
TIMEOUT = 20.0


@dataclass(frozen=True)
class SendResult:
    kind: str  # sent | hard | soft | away | auth
    code: int | None = None  # the SMTP status code, when the server gave one


@dataclass(frozen=True)
class Outgoing:
    """One message and its recipient. ``to`` is the opened address: in memory for the send
    only, never in a log line or a ``repr``."""

    message: EmailMessage
    to: str = field(repr=False)

    def __repr__(self) -> str:
        return "Outgoing(to=[hidden])"


class Mailer(Protocol):
    mode: str

    def send(self, batch: Sequence[Outgoing]) -> list[SendResult]:
        """One result per message, in order (one connection for the whole batch)."""
        ...


class NullMailer:
    """``HUB_FITNESS_MAIL=off``: nothing is opened, nothing is sent (each message: ``away``)."""

    mode = "off"

    def send(self, batch: Sequence[Outgoing]) -> list[SendResult]:
        return [SendResult(AWAY) for _ in batch]


def _code(exc: BaseException) -> int | None:
    value = getattr(exc, "smtp_code", None)
    return value if isinstance(value, int) else None


def _refused_code(exc: smtplib.SMTPRecipientsRefused) -> int | None:
    for answer in exc.recipients.values():
        if isinstance(answer, tuple) and answer and isinstance(answer[0], int):
            return answer[0]
    return None


class SmtpMailer:
    """SMTP with STARTTLS and a login (Gmail: ``smtp.gmail.com:587``, the app password)."""

    mode = "smtp"

    def __init__(
        self,
        host: str,
        port: int,
        user: str,
        password_file: Path,
        sender: str,
        *,
        smtp: Callable[..., Any] = smtplib.SMTP,
        tls: Callable[[], ssl.SSLContext] = ssl.create_default_context,
        timeout: float = TIMEOUT,
    ) -> None:
        self.host, self.port, self.user = host, port, user
        self.password_file = password_file
        self.envelope_from = parseaddr(sender)[1] or user
        self._smtp, self._tls, self.timeout = smtp, tls, timeout

    def _password(self) -> str | None:
        try:
            text = self.password_file.read_text(encoding="utf-8").strip()
        except (OSError, UnicodeDecodeError):
            return None
        return text or None

    def send(self, batch: Sequence[Outgoing]) -> list[SendResult]:
        if not batch:
            return []
        password = self._password()
        if password is None:
            return [SendResult(AUTH) for _ in batch]
        try:
            conn = self._smtp(self.host, self.port, timeout=self.timeout)
        except (OSError, smtplib.SMTPException) as exc:
            return [SendResult(AWAY, _code(exc)) for _ in batch]
        try:
            stop = self._login(conn, password)
            if stop is not None:
                return [stop for _ in batch]
            return self._each(conn, batch)
        finally:
            try:
                conn.quit()
            except (OSError, smtplib.SMTPException):
                conn.close()

    def _login(self, conn: Any, password: str) -> SendResult | None:
        """STARTTLS, then the login; a result for every message when the batch cannot go."""
        try:
            conn.ehlo()
            if not conn.has_extn("starttls"):
                return SendResult(AUTH)  # never the password, never mail, in the clear
            conn.starttls(context=self._tls())
            conn.ehlo()
            conn.login(self.user, password)
        except smtplib.SMTPAuthenticationError as exc:
            return SendResult(AUTH, _code(exc))
        except smtplib.SMTPNotSupportedError:
            return SendResult(AUTH)
        except smtplib.SMTPResponseException as exc:
            return SendResult(AWAY, _code(exc))
        except (OSError, smtplib.SMTPException):  # a lost connection, a certificate refused
            return SendResult(AWAY)
        return None

    def _each(self, conn: Any, batch: Sequence[Outgoing]) -> list[SendResult]:
        out: list[SendResult] = []
        for item in batch:
            try:
                conn.send_message(item.message, from_addr=self.envelope_from, to_addrs=[item.to])
            except smtplib.SMTPRecipientsRefused as exc:
                code = _refused_code(exc)
                out.append(SendResult(HARD if code and 500 <= code < 600 else SOFT, code))
                continue
            except smtplib.SMTPSenderRefused as exc:  # the account may not send (a daily limit)
                out.append(SendResult(AUTH, _code(exc)))
                break
            except smtplib.SMTPResponseException as exc:  # the message itself was refused
                out.append(SendResult(SOFT, _code(exc)))
                continue
            except (OSError, smtplib.SMTPException):  # the connection is gone
                out.append(SendResult(AWAY))
                break
            out.append(SendResult(SENT, 250))
        kind = AUTH if out and out[-1].kind == AUTH else AWAY
        out.extend(SendResult(kind) for _ in range(len(batch) - len(out)))
        return out


def mailer_for(config: FitnessConfig) -> Mailer:
    """The mailer of ``HUB_FITNESS_MAIL``: ``smtp`` sends, anything else opens nothing."""
    if config.mail != "smtp":
        return NullMailer()
    return SmtpMailer(
        config.mail_host,
        config.mail_port,
        config.mail_user,
        config.mail_password_file,
        config.mail_from,
    )
