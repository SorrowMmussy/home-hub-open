"""Spaces for requests: the ``PersonalScope`` and ``SpaceScope`` dependencies and the guard.

A module that holds a person's data makes its models inherit :class:`SpaceScoped` and puts one
of the dependencies on its router::

    router = APIRouter(dependencies=[Depends(space_scope)])

Handlers keep ``db: DbSession``: FastAPI resolves ``get_db`` once per request, so the session
the handler gets is the one the dependency bound to the space.
"""

import re
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request, status
from sqlalchemy.orm import Session

from homehub.core import spaces
from homehub.core.deps import CurrentUser, DbSession
from homehub.core.guard import (
    KEY,
    UNSCOPED,
    USER,
    WRITE,
    ScopeError,
    SpaceScoped,
    bind_space,
    bind_unscoped,
    scoped_session,
    space_id_of,
    unscoped_session,
)
from homehub.core.models import Space, User

__all__ = [
    "KEY",
    "UNSCOPED",
    "USER",
    "WRITE",
    "PersonalScope",
    "Scope",
    "ScopeError",
    "SpaceScope",
    "SpaceScoped",
    "bind_space",
    "bind_unscoped",
    "personal_scope",
    "scoped_session",
    "space_id_of",
    "space_scope",
    "unscoped_session",
]

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
WRITE_ROLES = frozenset({"manager", "editor"})
_SPACE_ID = re.compile(r"^[0-9]{1,18}$")


@dataclass(frozen=True)
class Scope:
    """Who is asking, in which space, and whether they may write there."""

    user: User
    space_id: int
    kind: str  # "personal" | "shared"
    role: str  # "manager" | "editor" | "viewer"
    can_write: bool
    db: Session


def _space_not_found() -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, "space_not_found")


def personal_scope(request: Request, db: DbSession, user: CurrentUser) -> Scope:
    """The person's private space, writable. Ignores ``X-Hub-Space``."""
    space = spaces.ensure_personal_space(db, user)
    bind_space(db, space.id, user_id=user.id, can_write=True)
    return Scope(
        user=user, space_id=space.id, kind="personal", role="manager", can_write=True, db=db
    )


def space_scope(
    request: Request,
    db: DbSession,
    user: CurrentUser,
    x_hub_space: Annotated[str | None, Header()] = None,
) -> Scope:
    """The space named by ``X-Hub-Space``, or the private space without the header.

    A space that does not exist, is archived, or where the person is not an active member is the
    same 404 ``space_not_found``. A write on a read-only membership is 403 ``read_only``.
    """
    if x_hub_space is None:
        return personal_scope(request, db, user)
    value = x_hub_space.strip()
    if not _SPACE_ID.fullmatch(value):
        raise _space_not_found()
    space = db.get(Space, int(value))
    member = spaces.membership(db, int(value), user.id) if space is not None else None
    if space is None or space.archived_at is not None or member is None:
        raise _space_not_found()
    if member.status != "active":
        raise _space_not_found()
    can_write = member.role in WRITE_ROLES
    if request.method.upper() not in SAFE_METHODS and not can_write:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "read_only")
    bind_space(db, space.id, user_id=user.id, can_write=can_write)
    return Scope(
        user=user,
        space_id=space.id,
        kind=space.kind,
        role=member.role,
        can_write=can_write,
        db=db,
    )


PersonalScope = Annotated[Scope, Depends(personal_scope)]
SpaceScope = Annotated[Scope, Depends(space_scope)]
