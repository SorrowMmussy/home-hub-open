"""Members: who owns fitness data and the audit log.

A member is one person: a Hub login (``core_user_id``), a Telegram id (``tg_user_id``), or both.
Every ``user_id`` column holds a member id. A Hub user's member id is their core user id, so no
existing row changed; a Telegram-only member's id is above ``TELEGRAM_ID_BASE``. Ids are never
reused: a forgotten Telegram member stays as a tombstone row.

Only :func:`for_core_user` commits (it runs first in every Hub request). Every other function
flushes and leaves the commit to the caller, so a bot handler can write a member change and its
audit row in one transaction.
"""

import re
import unicodedata
from collections.abc import Mapping
from datetime import datetime

from sqlalchemy import func, literal, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from homehub_fitness.models import (
    MEMBER_SETTINGS,
    TELEGRAM_ID_BASE,
    Audit,
    Member,
    default_member_settings,
)
from homehub_fitness.services.common import fail

ROLES = ("owner", "member")
STATUSES = ("pending", "active", "left", "removed", "forgotten")
AUDIT_ACTIONS = frozenset(
    {
        "consent", "pending", "approve", "decline", "remove", "leave", "link", "export",
        "forget", "chat_allowed", "chat_refused", "privacy_change", "owner_set",
        "flood_block", "llm_cap", "swap", "preview_on", "preview_off",
        "email_consent", "email_ask", "email_approve", "email_decline", "email_confirm",
        "email_off", "email_bounce", "email_code", "watch_on", "watch_off", "watch_delete",
    }
)  # fmt: skip
# Bidirectional overrides and isolates can make a name read as someone else's.
_BIDI = re.compile("[؜‎‏‪-‮⁦-⁩]")
_SPACE = re.compile(r"\s+")


class MemberClash(RuntimeError):
    """The id a Hub user must get is held by another row. Never served: it would mix people."""


def clean_name(name: str | None) -> str | None:
    """A display name: control and direction characters out, spaces folded, at most 64 chars."""
    if name is None:
        return None
    kept = "".join(
        " " if unicodedata.category(ch) in ("Cc", "Zl", "Zp") else ch
        for ch in name
        if unicodedata.category(ch) not in ("Cs", "Co", "Cn")
    )
    text = _SPACE.sub(" ", _BIDI.sub("", kept)).strip()
    return text[:64].rstrip() or None


def get(db: Session, member_id: int) -> Member | None:
    return db.get(Member, member_id)


def by_core_user(db: Session, core_user_id: int) -> Member | None:
    return db.scalar(select(Member).where(Member.core_user_id == core_user_id))


def by_telegram(db: Session, tg_user_id: int) -> Member | None:
    return db.scalar(select(Member).where(Member.tg_user_id == tg_user_id))


def owner(db: Session) -> Member | None:
    return db.scalar(select(Member).where(Member.role == "owner"))


def has_data(db: Session, member_id: int) -> bool:
    """Any row in a member table besides ``fitness_members`` itself. The audit log and the bot's
    bookkeeping (an open dialog, action rows) are not data."""
    from homehub_fitness.services.account import BOOKKEEPING, root_tables

    return any(
        db.scalar(select(literal(1)).select_from(t).where(t.c.user_id == member_id).limit(1))
        for t in root_tables()
        if t.name not in BOOKKEEPING
    )


def _new_hub_row(core_user_id: int, now: datetime) -> Member:
    return Member(
        id=core_user_id,
        core_user_id=core_user_id,
        role="member",
        status="active",
        settings=default_member_settings(),
        can_dm=False,
        created_at=now,
        updated_at=now,
    )


def for_core_user(db: Session, core_user_id: int, now: datetime) -> Member:
    """The member of a Hub login; created on first use with ``id = core_user_id``. Commits.

    Safe against two first requests at once: the loser's insert hits the unique keys, it rolls
    back and reads the winner's row. A row that holds this id for someone else raises
    :class:`MemberClash` (a 500), never a Ctx for the wrong person. Hub use never checks the
    status: the Hub behaves as before.
    """
    found = by_core_user(db, core_user_id)
    if found is not None:
        return found
    row = _new_hub_row(core_user_id, now)
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        found = by_core_user(db, core_user_id)
        if found is None:
            raise MemberClash(f"member id {core_user_id} is held by another row") from None
        return found
    return row


def create_telegram(
    db: Session,
    *,
    tg_user_id: int,
    display_name: str | None,
    now: datetime,
    tg_username: str | None = None,
    status: str = "pending",
    consent_version: str | None = None,
    settings: Mapping[str, bool] | None = None,
) -> Member:
    """A new Telegram-only member with the next id above every id ever used. Flushes."""
    if status not in STATUSES or status == "forgotten":
        raise ValueError(f"bad status {status!r}")
    chosen = dict(settings or {})
    if not set(chosen) <= set(MEMBER_SETTINGS):
        raise ValueError(f"unknown settings {sorted(set(chosen) - set(MEMBER_SETTINGS))}")
    if by_telegram(db, tg_user_id) is not None:
        fail(409, "conflict", "This Telegram account is already a member")
    top = db.scalar(select(func.max(Member.id))) or 0
    row = Member(
        id=max(TELEGRAM_ID_BASE, top) + 1,
        tg_user_id=tg_user_id,
        tg_username=clean_name(tg_username),
        display_name=clean_name(display_name),
        role="member",
        status=status,
        consent_at=now if consent_version else None,
        consent_version=consent_version,
        settings=default_member_settings() | {k: bool(v) for k, v in chosen.items()},
        can_dm=False,
        created_at=now,
        updated_at=now,
    )
    db.add(row)
    db.flush()
    return row


# Columns a tombstone keeps NULL: everything that says who the person was or what they chose.
_PERSONAL = (
    "core_user_id", "tg_user_id", "tg_username", "display_name", "consent_at", "consent_version",
    "approved_at", "approved_by", "left_at", "delete_after", "last_seen_at",
)  # fmt: skip


def tombstone(db: Session, member: Member, now: datetime) -> None:
    """Forget the member row itself; delete their data first (``account.delete_all``). Flushes.

    An id handed out here (above ``TELEGRAM_ID_BASE``) is never reused: the row stays with
    ``status='forgotten'`` and every personal column NULL. A Hub id is the core's user id (at or
    below the base, or the row's own ``core_user_id`` should the core ever count past it): the
    row is deleted, and that Hub login gets a fresh row on its next request. A tombstone there
    would hold the id for good and lock that login out.
    """
    if member.id <= TELEGRAM_ID_BASE or member.id == member.core_user_id:
        db.delete(member)
        db.flush()
        return
    for column in _PERSONAL:
        setattr(member, column, None)
    member.role = "member"
    member.status = "forgotten"
    member.settings = default_member_settings()
    member.can_dm = False
    member.updated_at = now
    db.flush()


# What a Telegram row hands to the Hub row it is folded into (link).
_CARRIED = (
    "tg_username", "display_name", "consent_at", "consent_version", "approved_at", "approved_by",
    "settings", "can_dm", "last_seen_at",
)  # fmt: skip


def link(
    db: Session,
    *,
    core_user_id: int,
    tg_user_id: int,
    now: datetime,
    display_name: str | None = None,
    tg_username: str | None = None,
) -> Member:
    """Join a Hub login and a Telegram id into one member row. Flushes; returns the row.

    - Only the Hub row has data, neither has, or there is no Telegram row: the Hub row gets the
      Telegram id (and the Telegram row's consent and switches); an empty Telegram row becomes
      a tombstone.
    - Only the Telegram row has data: it gets ``core_user_id`` and keeps its id; the empty Hub
      row is deleted, so the Hub finds the Telegram row from then on.
    - Both have data: refused (409 ``link_refused``). Nothing is merged.
    """
    hub = by_core_user(db, core_user_id)
    tg = by_telegram(db, tg_user_id)
    if hub is not None and tg is not None and hub.id == tg.id:
        return hub
    if tg is not None and tg.core_user_id is not None:
        fail(409, "link_refused", "This Telegram account is linked to another Hub login")
    if hub is not None and hub.tg_user_id is not None:
        fail(409, "link_refused", "This Hub login is linked to another Telegram account")
    hub_data = hub is not None and has_data(db, hub.id)
    tg_data = tg is not None and has_data(db, tg.id)
    if hub_data and tg_data:
        fail(409, "link_refused", "Both the Hub and Telegram hold fitness data; nothing is merged")
    if tg is not None and tg_data:
        detail = None
        if hub is not None:
            was_owner, detail = hub.role == "owner", f"deleted:{hub.id}"
            db.delete(hub)
            db.flush()  # frees core_user_id and the one owner place
            if was_owner:
                tg.role = "owner"
        tg.core_user_id = core_user_id
        tg.updated_at = now
        db.flush()
        audit(db, "link", now, actor_id=tg.id, subject_id=tg.id, detail=detail)
        return tg
    if hub is None:
        taken = db.get(Member, core_user_id)
        if taken is not None:
            raise MemberClash(f"member id {core_user_id} is held by member row {taken.id}")
        hub = _new_hub_row(core_user_id, now)
        db.add(hub)
    target = hub
    detail = None
    if tg is not None:  # the Telegram side's facts and choices move to the Hub row
        from homehub_fitness.services.account import delete_bookkeeping

        carried = {c: getattr(tg, c) for c in _CARRIED if getattr(tg, c) is not None}
        # The watch switch belongs to the data it allows: the Hub row's own yes is not lost
        # to the Telegram row's switches.
        watch = bool((target.settings or {}).get("watch"))
        detail = f"tombstone:{tg.id}"
        delete_bookkeeping(db, tg.id)
        tombstone(db, tg, now)
        for column, value in carried.items():
            setattr(target, column, value)
        if watch and "settings" in carried:
            target.settings = dict(carried["settings"]) | {"watch": True}
    target.tg_user_id = tg_user_id
    target.tg_username = clean_name(tg_username) or target.tg_username
    target.display_name = clean_name(display_name) or target.display_name
    target.updated_at = now
    db.flush()
    audit(db, "link", now, actor_id=target.id, subject_id=target.id, detail=detail)
    return target


def set_owner(db: Session, member: Member, now: datetime, actor_id: int | None = None) -> Member:
    """Make ``member`` the one owner; the previous owner becomes a member. Flushes."""
    current = owner(db)
    if current is not None and current.id == member.id:
        return member
    if current is not None:
        current.role = "member"
        current.updated_at = now
        db.flush()  # the partial unique index allows one owner at a time
    member.role = "owner"
    member.updated_at = now
    db.flush()
    was = f"was:{current.id}" if current is not None else None
    audit(db, "owner_set", now, actor_id=actor_id, subject_id=member.id, detail=was)
    return member


def audit(
    db: Session,
    action: str,
    at: datetime,
    *,
    actor_id: int | None = None,
    subject_id: int | None = None,
    chat_id: int | None = None,
    detail: str | None = None,
) -> Audit:
    """One audit row. Codes and ids only: never message text, names or health values."""
    if action not in AUDIT_ACTIONS:
        raise ValueError(f"unknown audit action {action!r}")
    if detail is not None and len(detail) > 120:
        raise ValueError("audit detail is at most 120 characters")
    row = Audit(
        at=at,
        actor_id=actor_id,
        action=action,
        subject_id=subject_id,
        chat_id=chat_id,
        detail=detail,
    )
    db.add(row)
    db.flush()
    return row
