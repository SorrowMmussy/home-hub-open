"""FastAPI dependencies. Modules can import these to protect their routes."""

from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session, sessionmaker

from homehub.core.config import Settings
from homehub.core.models import User
from homehub.core.sessions import get_session_user


def get_settings_dep(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def get_db(request: Request) -> Iterator[Session]:
    factory: sessionmaker[Session] = request.app.state.session_factory
    with factory() as session:
        yield session


def current_user(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings_dep)],
) -> User:
    user = get_session_user(db, request.cookies.get(settings.cookie_name))
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated")
    return user


DbSession = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[User, Depends(current_user)]
AppSettings = Annotated[Settings, Depends(get_settings_dep)]


def require_owner(user: CurrentUser) -> User:
    """The logged-in owner; anyone else is 403 ``owner_only`` (never 401: they are logged in)."""
    if user.role != "owner":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "owner_only")
    return user


Owner = Annotated[User, Depends(require_owner)]
