"""Core tables. They use the ``core_`` prefix; modules use their own prefix."""

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    event,
    inspect,
    select,
    text,
)
from sqlalchemy.orm import Mapped, Session, UOWTransaction, mapped_column

from homehub.core.db import Base
from homehub.core.security import utcnow

# Allowed values are checked in the application, not by CHECK constraints, so a later value
# needs no table rebuild.
ROLES = ("owner", "adult")  # "child" is planned
SPACE_KINDS = ("personal", "shared")
MEMBER_ROLES = ("manager", "editor", "viewer")
MEMBER_STATUSES = ("invited", "active")
INVITE_KINDS = ("join", "reset")


class User(Base):
    __tablename__ = "core_users"
    # Exactly one owner: a partial unique index on the owner rows only.
    __table_args__ = (
        Index(
            "uq_core_users_owner",
            "role",
            unique=True,
            sqlite_where=text("role = 'owner'"),
            postgresql_where=text("role = 'owner'"),
        ),
        # Never hand out the id of a purged person again (core0004).
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    display_name: Mapped[str | None] = mapped_column(String(64), default=None)
    # Left unset, the first user while there is no owner becomes the owner, the others adults
    # (see ``_first_user_is_owner``). Set it explicitly to skip that rule.
    role: Mapped[str] = mapped_column(String(16), default="adult", server_default="adult")


class UserSession(Base):
    __tablename__ = "core_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # Only the SHA-256 of the cookie token is stored, so a database leak is not a login.
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("core_users.id", ondelete="CASCADE"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime)


class HomeLayout(Base):
    """The widgets one user put on Home, in order. No row means an empty Home."""

    __tablename__ = "core_home_layouts"

    user_id: Mapped[int] = mapped_column(
        ForeignKey("core_users.id", ondelete="CASCADE"), primary_key=True
    )
    # A list of ``{"id": "<feature>:<widget>"}`` objects (see ``homehub.api.home``).
    widgets: Mapped[list[dict[str, Any]]] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class Space(Base):
    """Where rows of per-person modules live: one ``personal`` space per user, or ``shared``."""

    __tablename__ = "core_spaces"
    __table_args__ = (
        Index(
            "uq_core_spaces_personal",
            "owner_user_id",
            unique=True,
            sqlite_where=text("kind = 'personal'"),
            postgresql_where=text("kind = 'personal'"),
        ),
        # Never hand out the id of a purged space again (core0004).
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(8))
    name: Mapped[str] = mapped_column(String(64), default="")
    # Set for ``personal`` spaces only.
    owner_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("core_users.id", ondelete="CASCADE"), default=None
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class SpaceMember(Base):
    __tablename__ = "core_space_members"

    space_id: Mapped[int] = mapped_column(
        ForeignKey("core_spaces.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("core_users.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    role: Mapped[str] = mapped_column(String(8))
    status: Mapped[str] = mapped_column(String(8))
    invited_by: Mapped[int | None] = mapped_column(Integer, default=None)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Invite(Base):
    """A one-time join or password-reset link. Only the SHA-256 of the token is stored."""

    __tablename__ = "core_invites"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(8))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    role: Mapped[str | None] = mapped_column(String(16), default=None)
    user_id: Mapped[int | None] = mapped_column(
        ForeignKey("core_users.id", ondelete="CASCADE"), default=None
    )
    created_by: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    used_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class ModuleGrant(Base):
    """The owner opened a ``grant`` module to this person."""

    __tablename__ = "core_module_grants"

    user_id: Mapped[int] = mapped_column(
        ForeignKey("core_users.id", ondelete="CASCADE"), primary_key=True
    )
    module: Mapped[str] = mapped_column(String(64), primary_key=True)
    granted_by: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class AuditEvent(Base):
    """The security log. ``detail`` never holds module data, tokens or secrets."""

    __tablename__ = "core_audit"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    actor_user_id: Mapped[int | None] = mapped_column(Integer, default=None)
    action: Mapped[str] = mapped_column(String(40))
    subject_user_id: Mapped[int | None] = mapped_column(Integer, default=None)
    space_id: Mapped[int | None] = mapped_column(Integer, default=None)
    detail: Mapped[str | None] = mapped_column(String(200), default=None)


@event.listens_for(Session, "before_flush")
def _first_user_is_owner(session: Session, _ctx: UOWTransaction, _instances: object) -> None:
    """A new user whose role was not set becomes the owner when the Hub has none yet.

    The same rule as ``homehub create-user`` ("the first user ever is the owner"), applied to
    every insert, so code that builds ``User(username=..., password_hash=...)`` gets the
    single-owner Hub it always had. A role set explicitly is never changed.
    """
    new = sorted(
        (o for o in session.new if isinstance(o, User) and o.role is None),
        key=lambda o: inspect(o).insert_order or 0,
    )
    if not new:
        return
    pending_owner = any(
        isinstance(o, User) and o.role == "owner" for o in (*session.new, *session.dirty)
    )
    if not pending_owner and session.scalar(select(User.id).where(User.role == "owner")) is None:
        new[0].role = "owner"
