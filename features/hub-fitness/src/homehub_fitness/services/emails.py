"""A member's mail address for tomorrow's workout.

The table is ``fitness_emails``.

Four steps, in this order, each audited (codes and ids only):

1. The member agrees to the email text (:data:`EMAIL_CONSENT`, :data:`EMAIL_CONSENT_VERSION`)
   and types the address: :func:`ask` (``email_consent``, ``email_ask``). It is checked
   (:func:`normalise`), sealed at once (``crypto``, kind ``email``) and masked; state ``asked``;
   the owner hears of it (an ``email_ask`` notice in the outbox: kind and member id only).
2. **The owner approves the member** (:func:`approve`, ``email_approve``) or declines
   (:func:`decline`, ``email_decline``: the row goes). The owner sees the member's name and the
   masked address, never the full one. Nothing is mailed before this. The owner's own address
   skips the step.
3. The bot's mail job mails a 6-digit code (:func:`codes_due`, :func:`make_code`): 30 minutes,
   5 tries, 3 code mails a day. Only its hash is kept.
4. The member types the code back (to the bot, or in the Hub): :func:`confirm`
   (``email_confirm``); state ``active``. Only then may ``fitness_notify.preview`` be ``email``
   or ``both``.

A changed address goes back to step 1's ``asked`` (the owner approves a member, and sees the
new masked address). :func:`off` (``email_off``) deletes the row. A hard bounce, or three soft
failures in a row, stops the mail (:func:`mark_bounced`, ``email_bounce``): the sealed
address is erased, the member hears it in Telegram, and a preview channel that needed the mail
falls back (``email`` → ``off``, ``both`` → ``telegram``).

No hash of the address is kept anywhere. "Is this address in use?" opens the sealed addresses
in memory and compares (:func:`find`); with at most a few dozen members that is cheap.
:func:`open_address` and :func:`find` are the only functions that open an address, besides the
member's own export. No address reaches a log line, an exception message, the audit table or
a notice. Email needs a linked Telegram account: the code, the stop link and the swap links
all open the bot.

The functions a person calls (:func:`ask`, :func:`approve`, :func:`decline`, :func:`confirm`,
:func:`new_code`, :func:`off`) commit; the mail job's helpers flush and leave the commit to it.
Nothing here sends anything.
"""

import hashlib
import re
import secrets
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from homehub_fitness import crypto
from homehub_fitness.models import Audit, Email, Member, Notify
from homehub_fitness.services import group, members
from homehub_fitness.services.common import Ctx, fail, iso, keyring

KIND = "email"  # the sealed kind (crypto.KINDS)
EMAIL_CONSENT_VERSION = "2026-12c"  # new with every change of the text
EMAIL_CONSENT = (
    "Tomorrow's workout by email, as well as or instead of Telegram:\n"
    "• Your address is stored encrypted. The owner approves you first and sees only a masked "
    "form of it in the bot and in the Hub (like a•••@g•••.com).\n"
    "• The mail goes through {provider}: they carry your address and the workout (exercises, "
    "sets, reps and target weights). The bot's own mail account keeps a copy of each mail it "
    "sends, with your address; the owner runs that account.\n"
    "• No tracking: no pixel, no rewritten links. The swap and settings links open this bot; "
    "the video links open YouTube.\n"
    "• I mail you a code once; you type it here to prove the address is yours.\n"
    "• /email off stops it at any time and deletes your address from the bot. Copies already "
    "sent stay in your inbox and in the bot's sent mail."
)
CODE_DIGITS = 6
CODE_TTL = timedelta(minutes=30)
CODE_TRIES = 5  # wrong codes before the try ends (a new code is needed)
CODE_MAILS_A_DAY = 3
ASKS_A_DAY = 3  # addresses typed in 24 hours: each one asks the owner
SOFT_FAILS_MAX = 3  # soft failures in a row before the mail stops
MAX_LENGTH = 254
LIVE = ("asked", "approved", "active")
STOPPED = ("bounced", "complaint")
# What the screens say (traps): five words. No row is "none".
SCREEN = {
    "none": "none",
    "asked": "waiting for approval",
    "approved": "enter the code",
    "active": "active",
    "stopped": "stopped",
}
MAIL_CHANNELS = frozenset({"email", "both"})
_LOCAL = re.compile(r"[A-Za-z0-9!#$%&'*+/=?^_`{|}~.\-]{1,64}")
_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9\-]{0,61}[a-z0-9])?")
_CODE_GAPS = frozenset(map(chr, (0x20, 0x2D, 0x2010, 0x2011, 0x2013)))  # space, dashes
BAD_ADDRESS = "Not an email address (for example name@example.com)"
IN_USE = "That address is in use"


# --- the address ------------------------------------------------------------------------------


def normalise(text: str) -> str | None:
    """A typed address as stored: trimmed, the domain lower-cased; None when it is not one
    (at most 254 characters, ASCII, no spaces or control characters, exactly one ``@``, a dot
    in the domain). Nothing of the text is echoed in an error."""
    s = text.strip()
    if not s or len(s) > MAX_LENGTH or not s.isascii() or s.count("@") != 1:
        return None
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in s):
        return None
    local, domain = s.split("@")
    domain = domain.lower()
    if _LOCAL.fullmatch(local) is None or local.startswith(".") or local.endswith("."):
        return None
    if ".." in local or "." not in domain:
        return None
    labels = domain.split(".")
    if any(_LABEL.fullmatch(label) is None for label in labels) or labels[-1].isdigit():
        return None
    return f"{local}@{domain}"


def mask(address: str) -> str:
    """``ann.k@g.example.com`` → ``a•••@g•••.com``: the first letter of the name and of the domain,
    and the domain's last part. What the owner and the screens show (40 characters at most)."""
    local, _, domain = address.partition("@")
    labels = domain.split(".")
    shown = f"{local[:1]}•••@{labels[0][:1]}•••.{labels[-1]}"
    return shown[:40]


def _same(a: str, b: str) -> bool:
    return a.lower() == b.lower()


def _open(keys: crypto.Keyring, row: Email) -> str | None:
    if row.address is None:
        return None
    try:
        return keys.open(row.user_id, KIND, row.address).decode()
    except (crypto.DecryptError, UnicodeDecodeError):
        return None  # sealed with a key that is gone: as if it were erased


def find(db: Session, keys: crypto.Keyring, address: str) -> Email | None:
    """The row whose sealed address is ``address`` (any case), or None. Every sealed address
    is opened in memory and compared, then forgotten; nothing is written."""
    for row in db.scalars(select(Email).where(Email.address.is_not(None)).order_by(Email.user_id)):
        opened = _open(keys, row)
        if opened is not None and _same(opened, address):
            return row
    return None


def open_address(ctx: Ctx, state: str) -> tuple[str, bytes]:
    """The member's own address, opened in memory for a send, and its sealed blob (the mail
    job settles a result only while the row still holds that blob). Only in ``state``: a code
    goes to an ``approved`` address, a preview to an ``active`` one (an address
    changed in the Hub between the job's check and its claim was mailed while ``asked``).
    404 ``not_found`` otherwise (or when it does not open)."""
    row = ctx.db.get(Email, ctx.user_id)
    if row is None or row.state != state or row.address is None:
        fail(404, "not_found", "No email address")
    opened = _open(keyring(ctx), row)
    if opened is None:
        fail(404, "not_found", "No email address")
    return opened, row.address


def holds(db: Session, member_id: int, sealed: bytes | None) -> bool:
    """Does the member's row still hold that sealed address? (bytes compared, nothing opened)"""
    r = row(db, member_id)
    return sealed is not None and r is not None and r.address == sealed


# --- reading ----------------------------------------------------------------------------------


def row(db: Session, member_id: int) -> Email | None:
    return db.get(Email, member_id)


def screen_state(r: Email | None) -> str:
    if r is None:
        return "none"
    return "stopped" if r.state in STOPPED else r.state


def screen(r: Email | None) -> dict[str, Any]:
    """``{state, label, masked}`` for the member's own screens (``GET /notify``)."""
    state = screen_state(r)
    return {
        "state": state,
        "label": SCREEN[state],
        "masked": r.masked if r is not None else None,
    }


def consent_text(provider: str) -> str:
    return EMAIL_CONSENT.format(provider=provider)


def available(db: Session) -> bool:
    """Is mail switched on in the bot? The web process cannot see the bot's switches; the bot
    writes them to ``fitness_bot_state["outbound"]``."""
    state = group.get_state(db, "outbound")
    value = state.value if state is not None and isinstance(state.value, dict) else {}
    mail = value.get("mail")
    return isinstance(mail, dict) and mail.get("mode") == "smtp"


def provider(db: Session, fallback: str) -> str:
    """The mail provider the bot names (``fitness_bot_state["outbound"]["mail"]["provider"]``):
    the Hub shows the bot's words, not its own config's; ``fallback`` before the
    bot wrote it."""
    state = group.get_state(db, "outbound")
    value = state.value if state is not None and isinstance(state.value, dict) else {}
    mail = value.get("mail")
    named = mail.get("provider") if isinstance(mail, dict) else None
    return named if isinstance(named, str) and named else fallback


def requests(db: Session) -> list[dict[str, Any]]:
    """What waits for the owner: ``[{member_id, name, masked, asked_at, stamp}]``; never an
    address. ``stamp`` goes back with the owner's decision."""
    rows = db.execute(
        select(Email, Member)
        .join(Member, Member.id == Email.user_id)
        .where(Email.state == "asked", Member.status == "active")
        .order_by(Email.asked_at, Email.user_id)
    ).all()
    return [
        {
            "member_id": m.id,
            "name": m.display_name,
            "masked": e.masked,
            "asked_at": iso(e.asked_at),
            "stamp": stamp(e),
        }
        for e, m in rows
    ]


def stamp(r: Email) -> int:
    """The request the owner saw, as a number: 48 bits of a digest of its sealed address. Each
    ask seals with a fresh nonce, so every request differs, even two in one clock tick, and the
    number tells nothing of the address. The bot's buttons and the Hub's card send it back;
    :func:`approve` and :func:`decline` refuse another (the ask's time in whole
    seconds let a change in the same second through, and the Hub sent none)."""
    digest = hashlib.sha256(b"homehub-fitness/email-request\x00" + (r.address or b"")).digest()
    return int.from_bytes(digest[:6], "big")


def stopped_count(db: Session) -> int:
    return int(
        db.scalar(select(func.count()).select_from(Email).where(Email.state.in_(STOPPED))) or 0
    )


# --- step 1: the member asks ------------------------------------------------------------------


def _member(ctx: Ctx) -> Member:
    m = members.get(ctx.db, ctx.user_id)
    if m is None or m.status != "active":
        fail(409, "conflict", "Only an active member can set up email")
    if m.tg_user_id is None:
        fail(409, "no_telegram", "Link Telegram first: the code and the mail's links use the bot")
    return m


def _asks_today(ctx: Ctx, now: datetime) -> int:
    q = select(func.count()).where(
        Audit.action == "email_ask", Audit.actor_id == ctx.user_id, Audit.at > now - timedelta(1)
    )
    return int(ctx.db.scalar(q) or 0)


def ask(ctx: Ctx, address: str, consent_version: str) -> dict[str, Any]:
    """The member agreed to the email text of ``consent_version`` and typed ``address``.
    Sealed at once; state ``asked`` (the owner's own: ``approved``, a code follows). The same
    address again changes nothing. Commits. Errors: 422 ``old_consent``, ``bad_address``;
    409 ``conflict``, ``no_telegram``, ``in_use``; 429 ``too_many``; 503 ``locked``."""
    m = _member(ctx)
    if consent_version != EMAIL_CONSENT_VERSION:
        fail(422, "old_consent", "Read and agree to the current email text first")
    found = normalise(address)
    if found is None:
        fail(422, "bad_address", BAD_ADDRESS)
    keys = keyring(ctx)
    now = ctx.now()
    r = row(ctx.db, ctx.user_id)
    current = _open(keys, r) if r is not None and r.state in LIVE else None
    if current is not None and _same(current, found):
        return screen(r)
    # The limit comes first and a refused ask counts too: else "in use" answers
    # without end whether an address is another member's.
    if _asks_today(ctx, now) >= ASKS_A_DAY:
        fail(429, "too_many", "Three addresses a day at most. Try again tomorrow")
    other = find(ctx.db, keys, found)
    if other is not None and other.user_id != ctx.user_id:
        members.audit(ctx.db, "email_ask", now, actor_id=m.id, subject_id=m.id, detail="in_use")
        ctx.db.commit()
        fail(409, "in_use", IN_USE)
    was_active = r is not None and r.state == "active"
    if r is None:
        r = Email(user_id=ctx.user_id, code_tries=0, code_mails=0, soft_fails=0)
        ctx.db.add(r)
    owner = m.role == "owner"
    r.address = keys.seal(ctx.user_id, KIND, found.encode())
    r.key_id = keys.current_id
    r.masked = mask(found)
    r.state = "approved" if owner else "asked"
    r.consent_at, r.consent_version, r.asked_at = now, consent_version, now
    r.approved_at, r.approved_by = (now, m.id) if owner else (None, None)
    _clear_code(r)
    r.code_due = owner
    r.soft_fails, r.updated_at = 0, now
    ctx.db.flush()
    me = m.id
    members.audit(ctx.db, "email_consent", now, actor_id=me, subject_id=me, detail=consent_version)
    members.audit(ctx.db, "email_ask", now, actor_id=me, subject_id=me)
    if owner:
        members.audit(ctx.db, "email_approve", now, actor_id=me, subject_id=me)
    else:
        group.ask_owner(ctx.db, m, "email_ask", now)
    if was_active:
        drop_channel(ctx.db, m.id, now)
    ctx.db.commit()
    return screen(r)


# --- step 2: the owner ------------------------------------------------------------------------


REQUEST_CHANGED = "The member changed the address since: look at the new request"


def _waiting(db: Session, member_id: int, asked: int) -> tuple[Member, Email]:
    """The member's waiting request, and only the one the owner saw (``asked``: its
    :func:`stamp`); 409 ``changed`` for a newer one."""
    target = group.get_member(db, member_id)
    r = row(db, member_id)
    if r is None or r.state != "asked":
        fail(409, "conflict", "No email waits for approval")
    if stamp(r) != asked:
        fail(409, "changed", REQUEST_CHANGED)
    return target, r


def approve(ctx: Ctx, member_id: int, actor: Member | None, asked: int) -> dict[str, Any]:
    """The owner approves the member's email request of ``asked`` (its :func:`stamp`): the bot
    mails a code next. Commits."""
    boss = group.require_owner(actor)
    target, r = _waiting(ctx.db, member_id, asked)
    now = ctx.now()
    r.state, r.approved_at, r.approved_by = "approved", now, boss.id
    _clear_code(r)
    r.code_due, r.updated_at = True, now
    ctx.db.flush()
    members.audit(ctx.db, "email_approve", now, actor_id=boss.id, subject_id=target.id)
    group.notice(ctx.db, target, "email_approved", now)
    ctx.db.commit()
    return screen(r)


def decline(ctx: Ctx, member_id: int, actor: Member | None, asked: int) -> dict[str, Any]:
    """The owner declines the request of ``asked``: the row (and the sealed address) goes; the
    member hears it."""
    boss = group.require_owner(actor)
    target, r = _waiting(ctx.db, member_id, asked)
    now = ctx.now()
    ctx.db.delete(r)
    ctx.db.flush()
    members.audit(ctx.db, "email_decline", now, actor_id=boss.id, subject_id=target.id)
    group.notice(ctx.db, target, "email_declined", now)
    ctx.db.commit()
    return screen(None)


# --- step 3: the code -------------------------------------------------------------------------


CODE_MAC = "email-code"  # the keyring's purpose (crypto.Keyring.mac)


def _code_data(member_id: int, code: str) -> bytes:
    return f"{member_id}|{code}".encode()


def hash_code(keys: crypto.Keyring, member_id: int, code: str) -> str:
    """The stored form of a code: an HMAC with a key made from the data key. A plain hash of six
    digits gave the code back to anyone with a copy of the database."""
    return keys.mac(CODE_MAC, _code_data(member_id, code))


def normal_code(text: str) -> str | None:
    """``482913``, ``482 913`` or ``482-913``: the 6 digits, else None."""
    digits = "".join(ch for ch in text.strip() if ch not in _CODE_GAPS)
    if len(digits) != CODE_DIGITS or not digits.isascii() or not digits.isdigit():
        return None
    return digits


def show_code(code: str) -> str:
    return f"{code[:3]} {code[3:]}"


def _clear_code(r: Email) -> None:
    r.code_hash, r.code_expires_at, r.code_tries = None, None, 0


def code_mails(db: Session, today: date, member_id: int | None = None) -> dict[int, int]:
    """Code mails of ``today`` by member, from the ``email_code`` audit rows (detail: the day).
    The row's own count went with the row (``/email off``, a decline), which reset the caps;
    the audit rows stay."""
    q = (
        select(Audit.subject_id, func.count())
        .where(Audit.action == "email_code", Audit.detail == today.isoformat())
        .group_by(Audit.subject_id)
    )
    if member_id is not None:
        q = q.where(Audit.subject_id == member_id)
    return {int(m): int(n) for m, n in db.execute(q).all() if m is not None}


def _mails_today(db: Session, member_id: int, today: date) -> int:
    return code_mails(db, today, member_id).get(member_id, 0)


def codes_due(db: Session, today: date) -> list[int]:
    """Members whose code the bot mails next: approved, a code wanted, under 3 code mails today,
    an active member with Telegram. By member id."""
    rows = db.scalars(
        select(Email)
        .join(Member, Member.id == Email.user_id)
        .where(
            Email.state == "approved",
            Email.code_due.is_(True),
            Email.address.is_not(None),
            Member.status == "active",
            Member.tg_user_id.is_not(None),
        )
        .order_by(Email.user_id)
    ).all()
    sent = code_mails(db, today)
    return [r.user_id for r in rows if sent.get(r.user_id, 0) < CODE_MAILS_A_DAY]


def make_code(db: Session, keys: crypto.Keyring, member_id: int, now: datetime) -> str | None:
    """A fresh code for that member: its keyed hash and expiry are stored, the code is returned
    for the mail and never kept. None when no code is due (any more). Flushes."""
    r = row(db, member_id)
    if r is None or r.state != "approved" or not r.code_due:
        return None
    code = f"{secrets.randbelow(10**CODE_DIGITS):0{CODE_DIGITS}d}"
    r.code_hash, r.code_expires_at = hash_code(keys, member_id, code), now + CODE_TTL
    r.code_tries, r.code_due, r.updated_at = 0, False, now
    db.flush()
    return code


def code_mailed(db: Session, member_id: int, now: datetime, today: date, *, ok: bool) -> None:
    """A code mail reached the server (``ok``) or failed softly (the code is mailed again
    next, also counted: 3 a day in all, in an ``email_code`` audit row). Flushes."""
    count_code_mail(db, member_id, now, today)
    r = row(db, member_id)
    if r is None:
        return
    r.code_mails = (r.code_mails if r.code_day == today else 0) + 1
    r.code_day = today
    if ok:
        r.last_sent_at, r.soft_fails = now, 0
    else:
        _clear_code(r)
        r.code_due = True
    r.updated_at = now
    db.flush()


def count_code_mail(db: Session, member_id: int, now: datetime, today: date) -> None:
    """One code mail of ``today`` (the audit row the caps count; ids and the day only)."""
    members.audit(
        db, "email_code", now, actor_id=None, subject_id=member_id, detail=today.isoformat()
    )


def code_unsent(db: Session, member_id: int, now: datetime) -> None:
    """The mail never left (the login was refused): the code is made again later, uncounted."""
    r = row(db, member_id)
    if r is not None and r.state == "approved":
        _clear_code(r)
        r.code_due, r.updated_at = True, now
        db.flush()


def new_code(ctx: Ctx) -> dict[str, Any]:
    """The member asks for a new code (the old one expired, or five were wrong). Commits.
    Errors: 409 ``conflict`` (no code is waited for); 429 ``too_many``."""
    r = row(ctx.db, ctx.user_id)
    if r is None or r.state != "approved":
        fail(409, "conflict", "No code is waited for")
    if _mails_today(ctx.db, ctx.user_id, ctx.today) >= CODE_MAILS_A_DAY:
        fail(429, "too_many", "Three codes a day at most. Try again tomorrow")
    _clear_code(r)
    r.code_due, r.updated_at = True, ctx.now()
    ctx.db.commit()
    return screen(r)


# --- step 4: the member types it back ---------------------------------------------------------


def confirm(ctx: Ctx, code: str) -> dict[str, Any]:
    """The code from the mail: right, and the address is ``active``. A wrong code counts (and
    is committed before the error, so a refused try is never lost); the fifth ends the try.
    Errors: 409 ``conflict`` (no code waits), ``code_expired``, ``code_tries``; 422
    ``code_wrong``."""
    r = row(ctx.db, ctx.user_id)
    if r is None or r.state != "approved" or r.code_hash is None or r.code_expires_at is None:
        fail(409, "conflict", "No code waits. /email shows where you are")
    now = ctx.now()
    if r.code_expires_at <= now:
        fail(409, "code_expired", "That code is older than 30 minutes. Ask for a new one")
    keys = keyring(ctx)
    # The try is counted in the database first, in one statement that takes the write lock:
    # a value counted in Python lost the tries of requests at the same moment.
    counted = ctx.db.execute(
        update(Email)
        .where(
            Email.user_id == ctx.user_id,
            Email.code_hash == r.code_hash,
            Email.code_tries < CODE_TRIES,
        )
        .values(code_tries=Email.code_tries + 1, updated_at=now)
        .execution_options(synchronize_session=False)
    )
    ctx.db.refresh(r)
    if not getattr(counted, "rowcount", 0):  # five were wrong meanwhile, or a new code came
        ctx.db.commit()
        fail(409, "code_tries", "Five wrong codes: that code is void. Ask for a new one")
    digits = normal_code(code)
    stored = r.code_hash
    right = (
        digits is not None
        and stored is not None
        and keys.mac_matches(CODE_MAC, _code_data(ctx.user_id, digits), stored)
    )
    if not right:
        ended = r.code_tries >= CODE_TRIES
        if ended:
            _clear_code(r)
        ctx.db.commit()
        if ended:
            fail(409, "code_tries", "Five wrong codes: that code is void. Ask for a new one")
        fail(422, "code_wrong", "That code is wrong")
    _clear_code(r)
    r.state, r.soft_fails, r.updated_at = "active", 0, now
    ctx.db.flush()
    members.audit(ctx.db, "email_confirm", now, actor_id=ctx.user_id, subject_id=ctx.user_id)
    ctx.db.commit()
    return screen(r)


# --- stopping ---------------------------------------------------------------------------------


def drop_channel(db: Session, member_id: int, now: datetime) -> None:
    """The mail stopped: a preview channel that needed it falls back (``email`` → ``off``,
    ``both`` → ``telegram``). Flushes."""
    n = db.get(Notify, member_id)
    if n is None or n.preview not in MAIL_CHANNELS:
        return
    n.preview = "off" if n.preview == "email" else "telegram"
    n.updated_at = now
    db.flush()
    if n.preview == "off":
        members.audit(db, "preview_off", now, actor_id=member_id, subject_id=member_id)


def off(ctx: Ctx) -> dict[str, Any]:
    """The member stops email: the row and the sealed address are deleted. Commits."""
    now = ctx.now()
    gone = ctx.db.execute(delete(Email).where(Email.user_id == ctx.user_id))
    if getattr(gone, "rowcount", 0):
        members.audit(ctx.db, "email_off", now, actor_id=ctx.user_id, subject_id=ctx.user_id)
        drop_channel(ctx.db, ctx.user_id, now)
    ctx.db.commit()
    return screen(None)


def mark_bounced(db: Session, member_id: int, now: datetime, *, complaint: bool = False) -> None:
    """The address does not take mail: stopped, the sealed address erased, the member told in
    Telegram (an ``email_bounced`` notice), the preview channel falls back. Flushes."""
    r = row(db, member_id)
    if r is None or r.state in STOPPED:
        return
    r.state = "complaint" if complaint else "bounced"
    r.address = None
    _clear_code(r)
    r.code_due, r.updated_at = False, now
    db.flush()
    members.audit(db, "email_bounce", now, actor_id=None, subject_id=member_id)
    drop_channel(db, member_id, now)
    m = members.get(db, member_id)
    if m is not None:
        group.notice(db, m, "email_bounced", now)


def mail_sent(db: Session, member_id: int, now: datetime) -> None:
    """A preview mail was accepted: the run of soft failures is over. Flushes."""
    r = row(db, member_id)
    if r is not None:
        r.soft_fails, r.last_sent_at, r.updated_at = 0, now, now
        db.flush()


def soft_failed(db: Session, member_id: int, now: datetime) -> bool:
    """One more soft failure in a row; the third stops the mail (True). Flushes."""
    r = row(db, member_id)
    if r is None or r.state in STOPPED:
        return False
    r.soft_fails += 1
    r.updated_at = now
    db.flush()
    if r.soft_fails >= SOFT_FAILS_MAX:
        mark_bounced(db, member_id, now)
        return True
    return False
