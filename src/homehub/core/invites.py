"""One-time links the owner makes: join the household, or reset a forgotten password.

A token is ``secrets.token_urlsafe(32)`` (256 bits). Only its SHA-256 is stored; the plain token is
returned once, to whoever made the link, and is never logged or written to the audit log.
"""

import hashlib
import re
import secrets
from datetime import timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from homehub.core import spaces
from homehub.core.models import Invite, User
from homehub.core.security import utcnow

# A token from ``token_urlsafe(32)`` is 43 characters; anything much longer is not ours.
MAX_TOKEN_LENGTH = 128

# Tokens travel in the path (``/join/<token>``, ``/api/auth/invites/<token>``).
_LINK_TOKEN = re.compile(r"(/join/|/api/auth/invites/)[^/?#\s\"]+")


def redact_link_tokens(text: str) -> str:
    """The text with every link token in a path replaced by ``***`` (for logs)."""
    return _LINK_TOKEN.sub(r"\1***", text)


def digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def link_path(token: str) -> str:
    """The page that opens a link (join and reset alike; the page asks which kind it is)."""
    return f"/join/{token}"


def _make(db: Session, owner: User, ttl: timedelta, **fields: object) -> tuple[Invite, str]:
    token = secrets.token_urlsafe(32)
    now = utcnow()
    invite = Invite(
        token_hash=digest(token),
        created_by=owner.id,
        created_at=now,
        expires_at=now + ttl,
        **fields,
    )
    db.add(invite)
    db.flush()
    return invite, token


def make_join(db: Session, owner: User, ttl: timedelta) -> tuple[Invite, str]:
    """A link that makes one new ``adult``. Audited as ``invite_made``; the caller commits."""
    invite, token = _make(db, owner, ttl, kind="join", role="adult")
    spaces.audit(db, "invite_made", actor_id=owner.id)
    return invite, token


def make_reset(db: Session, owner: User, target: User, ttl: timedelta) -> tuple[Invite, str]:
    """A password-reset link for ``target``; their older open reset links are revoked first.

    Audited as ``reset_link_made`` with the target as subject; the caller commits.
    """
    now = utcnow()
    db.execute(
        update(Invite)
        .where(
            Invite.kind == "reset",
            Invite.user_id == target.id,
            Invite.used_at.is_(None),
            Invite.revoked_at.is_(None),
        )
        .values(revoked_at=now)
        .execution_options(synchronize_session=False)
    )
    invite, token = _make(db, owner, ttl, kind="reset", user_id=target.id)
    spaces.audit(db, "reset_link_made", actor_id=owner.id, subject_user_id=target.id)
    return invite, token


def find_open(db: Session, token: str) -> Invite | None:
    """The link for ``token`` when it is not used, not revoked and not expired."""
    if not token or len(token) > MAX_TOKEN_LENGTH:
        return None
    invite = db.scalar(select(Invite).where(Invite.token_hash == digest(token)))
    if invite is None or invite.used_at is not None or invite.revoked_at is not None:
        return None
    if invite.expires_at <= utcnow():
        return None
    return invite


def consume(db: Session, invite: Invite) -> bool:
    """Mark the link used. True when this call used it (one winner when two race)."""
    now = utcnow()
    result = db.execute(
        update(Invite)
        .where(Invite.id == invite.id, Invite.used_at.is_(None), Invite.revoked_at.is_(None))
        .values(used_at=now)
        .execution_options(synchronize_session=False)
    )
    changed = getattr(result, "rowcount", 0) == 1
    if changed:
        db.expire(invite, ["used_at"])  # reload from the row on next access
    return changed
