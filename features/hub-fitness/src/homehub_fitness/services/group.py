"""The Telegram group, the part the Hub and the bot share.

Approving, declining and removing members, leaving, forgetting, the chat allowlist, one-time
link codes, the outbox and the bot's state rows. Nothing here talks to Telegram: the web API
writes outbox rows and the bot sends them. A member notice in the outbox holds a kind and ids
only (``{"kind": "approved", "member_id": 1000001}``); the bot renders the words when it sends.

Every function flushes and leaves the commit to the caller, so a change and its audit row land
in one transaction. Errors are :class:`~homehub_fitness.services.common.FitnessError`:
403 ``not_owner``, 404 ``not_found``, 409 ``conflict`` (wrong state).
"""

import hashlib
import secrets
from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, literal, select
from sqlalchemy.orm import Session

from homehub_fitness.models import (
    BotChat,
    BotLinkCode,
    BotOutbox,
    BotPost,
    BotState,
    Member,
    Profile,
)
from homehub_fitness.services import account, members
from homehub_fitness.services.common import Ctx, fail, iso

LINK_CODE_DIGITS = 9
LINK_CODE_TTL = timedelta(minutes=10)
KEEP_DAYS_AFTER_LEAVING = 30  # as the consent text says
HEARTBEAT_FRESH = timedelta(seconds=90)
OUTBOX_MAX_ATTEMPTS = 5
PREVIEWS_KEPT_DAYS = 60  # fitness_previews: what was sent or decided, per member and day
NOTICES = frozenset(
    {
        "approved", "declined", "removed", "left", "pending", "back",
        # email (to the owner: one asks; to the member: approved, declined, bounced)
        "email_ask", "email_approved", "email_declined", "email_bounced",
    }
)  # fmt: skip
CHAT_FIELDS = ("allowed", "announce_prs", "weekly_summary")
_CODE_GAPS = frozenset(map(chr, (0x20, 0x2D, 0x2010, 0x2011, 0x2013)))  # space, dashes
LLM_CAPS_EUR = {"off": 0.0, "read": 5.0, "coach": 30.0}  # EUR a month


# --- state rows -----------------------------------------------------------------------------


def get_state(db: Session, key: str) -> BotState | None:
    return db.get(BotState, key)


def put_state(db: Session, key: str, value: Any, now: datetime) -> BotState:
    row = db.get(BotState, key)
    if row is None:
        row = BotState(key=key, value=value, updated_at=now)
        db.add(row)
    else:
        row.value = value
        row.updated_at = now
    db.flush()
    return row


def bot_username(db: Session) -> str | None:
    me = get_state(db, "me")
    if me is None or not isinstance(me.value, dict):
        return None
    name = me.value.get("username")
    return name if isinstance(name, str) else None


def heartbeat_at(db: Session) -> datetime | None:
    row = get_state(db, "heartbeat")
    return None if row is None else row.updated_at


def is_running(db: Session, now: datetime) -> bool:
    at = heartbeat_at(db)
    return at is not None and now - at < HEARTBEAT_FRESH


# --- owner ----------------------------------------------------------------------------------


def require_owner(member: Member | None) -> Member:
    if member is None or member.role != "owner":
        fail(403, "not_owner", "Only the owner can do this")
    return member


def get_member(db: Session, member_id: int) -> Member:
    row = db.get(Member, member_id)
    if row is None or row.status == "forgotten":
        fail(404, "not_found", "Member not found")
    return row


# --- the outbox -----------------------------------------------------------------------------


def enqueue(
    db: Session, chat_id: int, method: str, payload: Mapping[str, Any], now: datetime
) -> BotOutbox:
    row = BotOutbox(chat_id=chat_id, method=method, payload=dict(payload), created_at=now)
    db.add(row)
    db.flush()
    return row


def notice(db: Session, member: Member, kind: str, now: datetime, to: Member | None = None) -> None:
    """A notice about ``member`` for the private chat of ``to`` (default: the member)."""
    if kind not in NOTICES:
        raise ValueError(f"unknown notice {kind!r}")
    reader = to if to is not None else member
    if reader.tg_user_id is None:
        return
    enqueue(db, reader.tg_user_id, "notice", {"kind": kind, "member_id": member.id}, now)


def outbox_waiting(db: Session) -> int:
    waiting = select(func.count()).where(
        BotOutbox.sent_at.is_(None), BotOutbox.attempts < OUTBOX_MAX_ATTEMPTS
    )
    return int(db.scalar(waiting) or 0)


# --- members --------------------------------------------------------------------------------


def _touch(member: Member, now: datetime) -> None:
    member.updated_at = now


def ask_owner(db: Session, member: Member, kind: str, now: datetime) -> None:
    """Tell the owner (in private, if linked) that ``member`` waits: ``pending`` or ``back``."""
    boss = members.owner(db)
    if boss is not None and boss.id != member.id:
        notice(db, member, kind, now, to=boss)


def approve(db: Session, member: Member, actor: Member, now: datetime) -> Member:
    """``pending`` (or ``left``/``removed``, to take someone back) becomes ``active``."""
    require_owner(actor)
    if member.status not in ("pending", "left", "removed"):
        fail(409, "conflict", "This member is not waiting for approval")
    was = member.status
    member.status = "active"
    member.approved_at = now
    member.approved_by = actor.id
    member.left_at = None
    member.delete_after = None
    _touch(member, now)
    db.flush()
    members.audit(db, "approve", now, actor_id=actor.id, subject_id=member.id, detail=f"was:{was}")
    notice(db, member, "approved", now)
    return member


def decline(ctx: Ctx, member: Member, actor: Member) -> None:
    """A ``pending`` member is turned down: their row is forgotten (they hold no data yet).
    ``ctx`` may be the owner's (a Hub request): only ``member``'s rows are touched."""
    require_owner(actor)
    if member.status != "pending":
        fail(409, "conflict", "This member is not waiting for approval")
    now, tg, member_id = ctx.now(), member.tg_user_id, member.id
    members.audit(ctx.db, "decline", now, actor_id=actor.id, subject_id=member_id)
    _wipe(ctx, member)
    if tg is not None:  # after the wipe, which clears what was waiting for that chat
        enqueue(ctx.db, tg, "notice", {"kind": "declined", "member_id": member_id}, now)


def remove(db: Session, member: Member, actor: Member, now: datetime, today: date) -> Member:
    """The owner takes someone out: ``removed``; Telegram-only data goes after 30 days."""
    require_owner(actor)
    if member.role == "owner":
        fail(409, "conflict", "The owner cannot be removed")
    if member.status not in ("active", "left"):
        fail(409, "conflict", "Only an active member can be removed; decline a waiting one")
    member.status = "removed"
    member.left_at = member.left_at or now
    member.delete_after = _delete_after(member, today)
    _touch(member, now)
    db.flush()
    members.audit(db, "remove", now, actor_id=actor.id, subject_id=member.id)
    notice(db, member, "removed", now)
    return member


def mark_left(db: Session, member: Member, now: datetime, today: date) -> bool:
    """The member is in no allowed group any more: ``left``. False when nothing changed."""
    if member.role == "owner" or member.status not in ("active", "pending"):
        return False
    member.status = "left"
    member.left_at = now
    member.delete_after = _delete_after(member, today)
    _touch(member, now)
    db.flush()
    members.audit(db, "leave", now, actor_id=member.id, subject_id=member.id)
    notice(db, member, "left", now)
    return True


def _delete_after(member: Member, today: date) -> date | None:
    """Telegram-only data goes 30 days after leaving. A Hub login's data stays in the Hub."""
    if member.core_user_id is not None:
        return None
    return today + timedelta(days=KEEP_DAYS_AFTER_LEAVING)


def forget(ctx: Ctx, member: Member, actor_id: int | None, detail: str | None = None) -> int:
    """Delete everything the member owns, then the member row itself (tombstone). Returns rows.

    Only ``member``'s rows go, whoever ``ctx`` belongs to. The owner's data is not deleted here
    (3.5).
    """
    if member.role == "owner":
        fail(409, "conflict", "The owner's data is deleted in the Hub")
    now = ctx.now()
    members.audit(ctx.db, "forget", now, actor_id=actor_id, subject_id=member.id, detail=detail)
    return _wipe(ctx, member)


def _wipe(ctx: Ctx, member: Member) -> int:
    # account.delete_all deletes the rows of ctx.user_id. A Hub request's ctx is the owner's, so
    # the wipe is scoped to the member here, never to the caller: a Decline in the Hub would
    # otherwise delete the rows of the person who pressed it.
    ctx = replace(ctx, user_id=member.id)
    tg = member.tg_user_id
    counts = account.delete_all(ctx)
    if tg is not None:  # what the bot was still to send them, and what it sent
        ctx.db.execute(delete(BotOutbox).where(BotOutbox.chat_id == tg))
    ctx.db.execute(delete(BotPost).where(BotPost.key.startswith(f"pr:{member.id}:")))
    members.tombstone(ctx.db, member, ctx.now())
    return sum(counts.values())


def is_due(member: Member, today: date) -> bool:
    """Left or removed, and the 30 days are over (:func:`due_for_deletion` for one row)."""
    return (
        member.status in ("left", "removed")
        and member.delete_after is not None
        and member.delete_after <= today
    )


def due_for_deletion(db: Session, today: date) -> list[Member]:
    return list(
        db.scalars(
            select(Member)
            .where(
                Member.status.in_(("left", "removed")),
                Member.delete_after.is_not(None),
                Member.delete_after <= today,
            )
            .order_by(Member.id)
        )
    )


def has_profile(db: Session, member_id: int) -> bool:
    found = db.scalar(select(literal(1)).where(Profile.user_id == member_id).limit(1))
    return found is not None


def member_out(db: Session, m: Member) -> dict[str, Any]:
    """What the owner's panel shows of a member: names, status and dates, no health values."""
    return {
        "id": m.id,
        "name": m.display_name,
        "username": m.tg_username,
        "status": m.status,
        "role": m.role,
        "hub": m.core_user_id is not None,
        "telegram": m.tg_user_id is not None,
        "joined_at": iso(m.consent_at or m.created_at),
        "approved_at": iso(m.approved_at),
        "last_seen_at": iso(m.last_seen_at),
        "delete_after": iso(m.delete_after),
        "has_profile": has_profile(db, m.id),
    }


def listed_members(db: Session) -> list[Member]:
    rows = db.scalars(select(Member).where(Member.status != "forgotten").order_by(Member.id))
    return list(rows)


# --- chats ----------------------------------------------------------------------------------


def chat_out(c: BotChat) -> dict[str, Any]:
    return {
        "chat_id": c.chat_id,
        "title": c.title,
        "kind": c.kind,
        "allowed": c.allowed,
        "announce_prs": c.announce_prs,
        "weekly_summary": c.weekly_summary,
        "added_at": iso(c.added_at),
        "left_at": iso(c.left_at),
    }


def chats(db: Session) -> list[BotChat]:
    return list(db.scalars(select(BotChat).order_by(BotChat.added_at, BotChat.chat_id)))


def seen_chat(
    db: Session,
    chat_id: int,
    *,
    title: str | None,
    kind: str,
    added_by: int | None,
    now: datetime,
) -> BotChat:
    """The bot is in this group (added by the owner): a row, not yet allowed until ``/here``."""
    row = db.get(BotChat, chat_id)
    if row is None:
        row = BotChat(chat_id=chat_id, kind=kind, allowed=False, added_by=added_by, added_at=now)
        db.add(row)
    row.title = members.clean_name(title)
    row.kind = kind
    row.left_at = None
    db.flush()
    return row


def allow_chat(
    db: Session, chat_id: int, *, title: str | None, kind: str, actor: Member, now: datetime
) -> BotChat:
    """The owner's ``/here``: the bot answers in this group from now on."""
    require_owner(actor)
    row = seen_chat(db, chat_id, title=title, kind=kind, added_by=actor.id, now=now)
    if not row.allowed:
        row.allowed = True
        db.flush()
        members.audit(db, "chat_allowed", now, actor_id=actor.id, chat_id=chat_id)
    return row


def update_chat(
    db: Session, chat_id: int, changes: Mapping[str, bool], actor: Member, now: datetime
) -> BotChat:
    require_owner(actor)
    row = db.get(BotChat, chat_id)
    if row is None:
        fail(404, "not_found", "Chat not found")
    for key, value in changes.items():
        if key not in CHAT_FIELDS:
            raise ValueError(f"unknown chat field {key!r}")
        if key == "allowed" and value != row.allowed:
            detail = None if value else "off"
            members.audit(
                db, "chat_allowed", now, actor_id=actor.id, chat_id=chat_id, detail=detail
            )
        setattr(row, key, bool(value))
    db.flush()
    return row


def chat_left(db: Session, chat_id: int, now: datetime) -> None:
    """The bot was removed from the group: it stops answering there until ``/here`` again."""
    row = db.get(BotChat, chat_id)
    if row is not None:
        row.allowed = False
        row.left_at = now
        db.flush()


def migrate_chat(db: Session, old_id: int, new_id: int) -> BotChat | None:
    """A basic group became a supergroup: same row, the new chat id (traps)."""
    old = db.get(BotChat, old_id)
    if old is None or db.get(BotChat, new_id) is not None:
        return db.get(BotChat, new_id)
    moved = BotChat(
        chat_id=new_id,
        title=old.title,
        kind="supergroup",
        allowed=old.allowed,
        announce_prs=old.announce_prs,
        weekly_summary=old.weekly_summary,
        added_by=old.added_by,
        added_at=old.added_at,
        left_at=old.left_at,
    )
    db.delete(old)
    db.flush()
    db.add(moved)
    db.flush()
    return moved


# --- link codes -----------------------------------------------------------------------------


def hash_code(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


def normal_code(text: str) -> str | None:
    """``482-913-774``, ``482 913 774`` or ``482913774``: the 9 digits, else None."""
    digits = "".join(ch for ch in text if ch not in _CODE_GAPS)
    if len(digits) != LINK_CODE_DIGITS or not digits.isascii() or not digits.isdigit():
        return None
    return digits


def show_code(code: str) -> str:
    return f"{code[:3]}-{code[3:6]}-{code[6:]}"


def new_link_code(db: Session, core_user_id: int, now: datetime) -> tuple[str, datetime]:
    """A fresh one-time code for this Hub login; its earlier codes die. Stored hashed."""
    db.execute(delete(BotLinkCode).where(BotLinkCode.core_user_id == core_user_id))
    while True:
        code = f"{secrets.randbelow(10**LINK_CODE_DIGITS):0{LINK_CODE_DIGITS}d}"
        if db.get(BotLinkCode, hash_code(code)) is None:
            break
    expires = now + LINK_CODE_TTL
    db.add(BotLinkCode(code_hash=hash_code(code), core_user_id=core_user_id, expires_at=expires))
    db.flush()
    return code, expires


def redeem_link_code(db: Session, code: str, now: datetime) -> int | None:
    """The Hub login of a live code, which is used up now; None for a wrong, used or old one."""
    row = db.get(BotLinkCode, hash_code(code))
    if row is None or row.used_at is not None or row.expires_at <= now:
        return None
    row.used_at = now
    db.flush()
    return row.core_user_id


def burn_link_code(db: Session, code: str, now: datetime) -> None:
    """A code posted where others can read it is void at once."""
    row = db.get(BotLinkCode, hash_code(code))
    if row is not None and row.used_at is None:
        row.used_at = now
        db.flush()


def link_with_code(
    db: Session,
    code: str,
    *,
    tg_user_id: int,
    display_name: str | None,
    tg_username: str | None,
    now: datetime,
    consent_version: Callable[[Member], str],
) -> Member | None:
    """Join this Telegram id to the Hub login the code belongs to (members.link, 3.1).

    None for a wrong, used or expired code. A Hub login is trusted: a waiting row becomes
    active. Raises 409 ``link_refused`` when both sides hold data (the code is still used up).
    ``consent_version`` names the text the linked row read; it is stored only on a row with no
    consent yet (a recorded consent is never rewritten).
    """
    core_user_id = redeem_link_code(db, code, now)
    if core_user_id is None:
        return None
    row = members.link(
        db,
        core_user_id=core_user_id,
        tg_user_id=tg_user_id,
        now=now,
        display_name=display_name,
        tg_username=tg_username,
    )
    if row.status == "pending":
        row.status = "active"
    if row.consent_version is None:
        row.consent_at, row.consent_version = now, consent_version(row)
    row.can_dm = True
    db.flush()
    return row


def purge(db: Session, now: datetime) -> dict[str, int]:
    """The daily clean-up of the bot's own rows (actions 30 days, audit 2 years; posts
    30 days: a PR key is per day, a summary key per week). A photo offer nobody answered goes
    after 24 h: its Telegram file id could fetch the photo again; the same for a
    watch file that waits for the "keep watch data?" answer. The history of sent previews goes
    after 60 days."""
    from homehub_fitness.models import (
        FILE_OFFERS,
        PHOTO_OFFER_TTL,
        Audit,
        BotAction,
        BotDialog,
        PreviewRow,
    )

    out: dict[str, int] = {}
    jobs = {
        "actions": delete(BotAction).where(BotAction.created_at < now - timedelta(days=30)),
        "photo_offers": delete(BotAction).where(
            BotAction.kind.in_(FILE_OFFERS), BotAction.created_at < now - PHOTO_OFFER_TTL
        ),
        "audit": delete(Audit).where(Audit.at < now - timedelta(days=730)),
        "dialogs": delete(BotDialog).where(BotDialog.updated_at < now - timedelta(hours=24)),
        "link_codes": delete(BotLinkCode).where(
            (BotLinkCode.expires_at < now) | BotLinkCode.used_at.is_not(None)
        ),
        "posts": delete(BotPost).where(BotPost.at < now - timedelta(days=30)),
        "outbox": delete(BotOutbox).where(
            BotOutbox.created_at < now - timedelta(days=7),
            BotOutbox.sent_at.is_not(None) | (BotOutbox.attempts >= OUTBOX_MAX_ATTEMPTS),
        ),
        "previews": delete(PreviewRow).where(
            PreviewRow.claimed_at < now - timedelta(days=PREVIEWS_KEPT_DAYS)
        ),
    }
    for name, statement in jobs.items():
        out[name] = int(getattr(db.execute(statement), "rowcount", 0) or 0)
    db.flush()
    return out


def status_counts(db: Session) -> dict[str, int]:
    rows = db.execute(
        select(Member.status, func.count())
        .where(Member.id > 0, Member.status != "forgotten")
        .group_by(Member.status)
    )
    return {str(status): int(n) for status, n in rows}
