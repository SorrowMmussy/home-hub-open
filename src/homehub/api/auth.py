"""Login, logout, who am I, my profile and password, and the public join / reset links.

Only a missing or ended session is ever answered 401: the web SDK treats 401 as "logged out".
"""

import ipaddress
import unicodedata
from datetime import datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import AfterValidator, BaseModel, ConfigDict, Field
from sqlalchemy import delete, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from homehub.api.spaces import SpaceInviteOut, SpaceOut, invites_out, spaces_out
from homehub.core import gate, invites, spaces
from homehub.core.config import Settings
from homehub.core.deps import AppSettings, CurrentUser, DbSession
from homehub.core.models import AuditEvent, Invite, User, UserSession
from homehub.core.ratelimit import RateLimiter
from homehub.core.security import hash_password, password_needs_rehash, verify_password
from homehub.core.sessions import _digest as session_digest
from homehub.core.sessions import create_session, delete_session
from homehub.modules import LoadedModule

router = APIRouter(prefix="/api/auth", tags=["auth"])

USERNAME_PATTERN = r"^[a-z0-9][a-z0-9._-]{1,31}$"
SECURITY_LOG_SIZE = 50


def clean_display_name(value: str) -> str:
    """1 to 64 characters after strip, no control characters."""
    cleaned = value.strip()
    if not 1 <= len(cleaned) <= 64:
        raise ValueError("display name must be 1 to 64 characters")
    if any(unicodedata.category(c) == "Cc" for c in cleaned):
        raise ValueError("display name must not contain control characters")
    return cleaned


DisplayName = Annotated[str, Field(max_length=256), AfterValidator(clean_display_name)]
# Upper bound keeps Argon2 work (and memory) predictable for hostile input.
NewPassword = Annotated[str, Field(min_length=12, max_length=1024)]


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=1024)


class ModuleOut(BaseModel):
    name: str
    spaces: str


class MeOut(BaseModel):
    id: int
    username: str
    display_name: str
    role: str
    modules: list[ModuleOut]
    spaces: list[SpaceOut]
    space_invites: list[SpaceInviteOut]


def build_me(db: Session, user: User, modules: list[LoadedModule]) -> MeOut:
    allowed = sorted(gate.allowed_modules(db, user, modules), key=lambda m: m.name)
    return MeOut(
        id=user.id,
        username=user.username,
        display_name=user.display_name or user.username,
        role=user.role,
        modules=[ModuleOut(name=m.name, spaces=m.spec.spaces) for m in allowed],
        spaces=spaces_out(db, user),
        space_invites=invites_out(db, user),
    )


def _me(request: Request, db: Session, user: User) -> MeOut:
    return build_me(db, user, getattr(request.app.state, "modules", []))


def _is_trusted(host: str, trusted: list[str]) -> bool:
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        return False
    for entry in trusted:
        try:
            if addr in ipaddress.ip_network(entry, strict=False):
                return True
        except ValueError:
            continue
    return False


def client_ip(request: Request, trusted_proxies: list[str]) -> str:
    """Client address for rate limiting.

    X-Forwarded-For is used only when the direct peer is a trusted proxy. The chain is read
    right to left and trusted hops are skipped: the left side is client-controlled and spoofable.
    """
    peer = request.client.host if request.client else "unknown"
    forwarded = request.headers.get("x-forwarded-for")
    if not forwarded or not _is_trusted(peer, trusted_proxies):
        return peer
    for hop in reversed([h.strip() for h in forwarded.split(",")]):
        try:
            ipaddress.ip_address(hop)
        except ValueError:
            return peer  # malformed chain: do not guess
        if not _is_trusted(hop, trusted_proxies):
            return hop
    return peer


def _check_rate(request: Request, settings: Settings, detail: str) -> None:
    limiter: RateLimiter = request.app.state.login_limiter
    ip = client_ip(request, settings.trusted_proxies)
    if not limiter.allow(ip):
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            detail,
            headers={"Retry-After": str(limiter.retry_after(ip))},
        )


def rate_limited(request: Request, settings: AppSettings) -> None:
    """The login's limiter (per client IP), as a dependency: it runs before the body is read."""
    _check_rate(request, settings, "too_many_attempts")


RateLimited = Depends(rate_limited)


def _start_session(db: Session, response: Response, settings: Settings, user: User) -> None:
    ttl = timedelta(minutes=settings.session_ttl_minutes)
    token = create_session(db, user.id, ttl)
    response.set_cookie(
        settings.cookie_name,
        token,
        max_age=int(ttl.total_seconds()),
        httponly=True,
        samesite="strict",
        secure=settings.cookie_secure,
        path="/",
    )


@router.post("/login", response_model=MeOut)
def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    db: DbSession,
    settings: AppSettings,
) -> MeOut:
    _check_rate(request, settings, "Too many login attempts")

    user = db.scalar(select(User).where(User.username == body.username))
    valid = verify_password(user.password_hash if user else None, body.password)
    if user is None or not user.is_active or not valid:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid credentials")

    if password_needs_rehash(user.password_hash):
        user.password_hash = hash_password(body.password)
        db.commit()

    _start_session(db, response, settings, user)
    return _me(request, db, user)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(request: Request, response: Response, db: DbSession, settings: AppSettings) -> None:
    delete_session(db, request.cookies.get(settings.cookie_name))
    response.delete_cookie(
        settings.cookie_name,
        httponly=True,
        samesite="strict",
        secure=settings.cookie_secure,
        path="/",
    )


@router.get("/me", response_model=MeOut)
def me(request: Request, user: CurrentUser, db: DbSession) -> MeOut:
    return _me(request, db, user)


class ProfileIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: DisplayName


@router.patch("/profile", response_model=MeOut)
def profile(body: ProfileIn, request: Request, user: CurrentUser, db: DbSession) -> MeOut:
    if body.display_name != user.display_name:
        user.display_name = body.display_name
        spaces.audit(
            db,
            "person_renamed",
            actor_id=user.id,
            subject_user_id=user.id,
            detail=body.display_name,
        )
        db.commit()
    return _me(request, db, user)


class PasswordIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    current_password: Annotated[str, Field(min_length=1, max_length=1024)]
    new_password: NewPassword


@router.post("/password", status_code=status.HTTP_204_NO_CONTENT, dependencies=[RateLimited])
def change_password(
    body: PasswordIn, request: Request, user: CurrentUser, db: DbSession, settings: AppSettings
) -> None:
    if not verify_password(user.password_hash, body.current_password):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "bad_password")
    user.password_hash = hash_password(body.new_password)
    keep = session_digest(request.cookies.get(settings.cookie_name) or "")
    db.execute(
        delete(UserSession)
        .where(UserSession.user_id == user.id, UserSession.token_hash != keep)
        .execution_options(synchronize_session=False)
    )
    spaces.audit(db, "password_changed", actor_id=user.id, subject_user_id=user.id)
    db.commit()


class SecurityLine(BaseModel):
    at: datetime
    action: str
    actor: str
    detail: str | None


def actor_name(db: Session, user_id: int | None) -> str:
    """Display name of whoever did it; "system" for the box itself (CLI, timers)."""
    user = db.get(User, user_id) if user_id is not None else None
    if user is None:
        return "system"
    return user.display_name or user.username


@router.get("/security-log", response_model=list[SecurityLine])
def security_log(user: CurrentUser, db: DbSession) -> list[SecurityLine]:
    rows = db.scalars(
        select(AuditEvent)
        .where(or_(AuditEvent.subject_user_id == user.id, AuditEvent.actor_user_id == user.id))
        .order_by(AuditEvent.id.desc())
        .limit(SECURITY_LOG_SIZE)
    )
    return [
        SecurityLine(
            at=r.at, action=r.action, actor=actor_name(db, r.actor_user_id), detail=r.detail
        )
        for r in rows
    ]


# --- public: join and reset links -------------------------------------------------------------

LINK_NOT_FOUND = "invite_not_found"


class LinkOut(BaseModel):
    kind: Literal["join", "reset"]
    username: str | None


class JoinIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: Annotated[str, Field(pattern=USERNAME_PATTERN)]
    password: NewPassword
    display_name: DisplayName | None = None


class ResetIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    password: NewPassword


def _not_found() -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, LINK_NOT_FOUND)


def _open_link(db: Session, token: str) -> tuple[Invite, User | None]:
    """An open link and, for a reset, its active person. Everything else is the same 404."""
    invite = invites.find_open(db, token)
    if invite is None:
        raise _not_found()
    if invite.kind == "join":
        return invite, None
    target = db.get(User, invite.user_id) if invite.user_id is not None else None
    if invite.kind != "reset" or target is None or not target.is_active:
        raise _not_found()
    return invite, target


@router.get("/invites/{token}", response_model=LinkOut, dependencies=[RateLimited])
def read_link(token: str, db: DbSession) -> LinkOut:
    invite, target = _open_link(db, token)
    kind: Literal["join", "reset"] = "join" if invite.kind == "join" else "reset"
    return LinkOut(kind=kind, username=target.username if target else None)


def _join(db: Session, invite: Invite, body: JoinIn) -> User:
    if db.scalar(select(User.id).where(User.username == body.username)) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "username_taken")
    password_hash = hash_password(body.password)  # before the write: keep the lock short
    if not invites.consume(db, invite):
        db.rollback()
        raise _not_found()
    user = User(
        username=body.username,
        password_hash=password_hash,
        display_name=body.display_name,
        role=invite.role or "adult",
    )
    db.add(user)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()  # the name was taken a moment ago; the link was not used
        raise HTTPException(status.HTTP_409_CONFLICT, "username_taken") from None
    invite.user_id = user.id  # who used it (the owner's invite list shows the name)
    spaces.audit(db, "person_joined", actor_id=user.id, subject_user_id=user.id)
    spaces.ensure_personal_space(db, user)  # commits all of the above in one transaction
    return user


def _reset(db: Session, invite: Invite, target: User, body: ResetIn) -> User:
    password_hash = hash_password(body.password)
    if not invites.consume(db, invite):
        db.rollback()
        raise _not_found()
    target.password_hash = password_hash
    db.execute(
        delete(UserSession)
        .where(UserSession.user_id == target.id)
        .execution_options(synchronize_session=False)
    )
    spaces.audit(db, "password_reset_used", actor_id=None, subject_user_id=target.id)
    db.commit()
    return target


@router.post(
    "/invites/{token}/accept",
    response_model=MeOut,
    dependencies=[RateLimited],
    responses={201: {"model": MeOut, "description": "Joined (join link)"}},
)
def accept_link(
    token: str,
    body: JoinIn | ResetIn,
    request: Request,
    response: Response,
    db: DbSession,
    settings: AppSettings,
) -> MeOut:
    """Join (``{username, password, display_name?}``, 201) or reset (``{password}``, 200)."""
    invite, target = _open_link(db, token)
    if invite.kind == "join":
        if not isinstance(body, JoinIn):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "join_needs_username")
        user = _join(db, invite, body)
        response.status_code = status.HTTP_201_CREATED
    else:
        if not isinstance(body, ResetIn) or target is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "reset_takes_password")
        user = _reset(db, invite, target, body)
    _start_session(db, response, settings, user)
    return _me(request, db, user)
