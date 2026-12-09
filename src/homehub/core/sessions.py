"""Server-side sessions stored in the database."""

import hashlib
import secrets
from datetime import timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from homehub.core.models import User, UserSession
from homehub.core.security import utcnow


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_session(db: Session, user_id: int, ttl: timedelta) -> str:
    """Store a new session and return the raw token for the cookie."""
    token = secrets.token_urlsafe(32)
    db.add(UserSession(token_hash=_digest(token), user_id=user_id, expires_at=utcnow() + ttl))
    db.commit()
    return token


def get_session_user(db: Session, token: str | None) -> User | None:
    """Return the active user for a token, or ``None`` if unknown or expired."""
    if not token:
        return None
    row = db.scalar(select(UserSession).where(UserSession.token_hash == _digest(token)))
    if row is None:
        return None
    if row.expires_at <= utcnow():
        db.delete(row)
        db.commit()
        return None
    user = db.get(User, row.user_id)
    return user if user is not None and user.is_active else None


def delete_session(db: Session, token: str | None) -> None:
    if token:
        db.execute(delete(UserSession).where(UserSession.token_hash == _digest(token)))
        db.commit()
