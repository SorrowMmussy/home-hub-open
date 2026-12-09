"""The system agent token (``HUB_AGENT_TOKEN``): one check for agent routes.

The token is read from the environment on every request, never logged and never returned.
The system agent works for the box, not for a person.
"""

import hmac
import os
from typing import Annotated

from fastapi import Header, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from homehub.core.deps import AppSettings, DbSession
from homehub.core.models import User
from homehub.core.sessions import get_session_user

ENV_VAR = "HUB_AGENT_TOKEN"
_CHALLENGE = {"WWW-Authenticate": "Bearer"}


def _expected() -> str:
    return os.environ.get(ENV_VAR, "").strip()


def agent_token_ok(authorization: str) -> bool:
    """True for ``Bearer <HUB_AGENT_TOKEN>``; always False while the variable is empty."""
    expected = _expected()
    if not expected:
        return False
    scheme, _, token = (authorization or "").strip().partition(" ")
    if scheme.lower() != "bearer":
        return False
    return hmac.compare_digest(token.strip().encode(), expected.encode())


def require_agent(authorization: Annotated[str, Header()] = "") -> None:
    """Dependency: 503 ``agent_not_configured`` without a token on the box, else 401."""
    if not _expected():
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "agent_not_configured")
    if not agent_token_ok(authorization):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated", headers=_CHALLENGE)


def user_or_agent(
    request: Request,
    db: DbSession,
    settings: AppSettings,
    authorization: Annotated[str, Header()] = "",
) -> User | None:
    """The logged-in user; None for a valid agent token; 401 for neither."""
    user = get_session_user(db, request.cookies.get(settings.cookie_name))
    if user is not None:
        return user
    if agent_token_ok(authorization):
        return None
    raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated", headers=_CHALLENGE)


def agent_subject(db: Session, username: str | None) -> User:
    """The person an agent call is about: the named active user, or the owner without a name."""
    if username:
        user = db.scalar(select(User).where(User.username == username))
    else:
        user = db.scalar(select(User).where(User.role == "owner"))
    if user is None or not user.is_active:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no_such_user")
    return user
