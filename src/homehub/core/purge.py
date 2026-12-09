"""Deleting for real: a space's data, or a person and everything kept for them. CLI only.

Each function runs on one unscoped session inside one database transaction: it deletes
everything or nothing. Before anything is deleted, every loaded module that keeps data in spaces
must have a ``purge_space`` hook; otherwise the purge is refused.
"""

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, sessionmaker

from homehub.core import spaces
from homehub.core.guard import bind_unscoped
from homehub.core.models import (
    HomeLayout,
    Invite,
    ModuleGrant,
    Space,
    SpaceMember,
    User,
    UserSession,
)
from homehub.core.security import utcnow
from homehub.modules import LoadedModule


class PurgeError(RuntimeError):
    """A purge was refused; nothing was deleted."""


def _require_hooks(modules: Sequence[LoadedModule]) -> None:
    for module in modules:
        if module.spec.spaces != "none" and module.spec.purge_space is None:
            raise PurgeError(f"module {module.name} cannot purge; nothing was deleted")


@contextmanager
def _transaction(factory: sessionmaker[Session]) -> Iterator[Session]:
    """One unscoped session on one connection transaction.

    The session joins the connection's transaction, so a ``commit()`` inside a service function
    (``spaces.remove_member`` commits) only ends the session's part; the deletes become final
    together when the block ends, and any error rolls every one of them back.
    """
    engine = factory.kw["bind"]
    with (
        engine.connect() as connection,
        connection.begin(),
        factory(bind=connection, join_transaction_mode="rollback_only") as db,
    ):
        bind_unscoped(db)
        yield db
        db.commit()  # ends the session's part only; the connection commits as the block ends


def _purge_space(db: Session, modules: Sequence[LoadedModule], space: Space) -> None:
    for module in modules:
        if module.spec.purge_space is not None:
            module.spec.purge_space(db, space.id)
    db.execute(
        delete(SpaceMember)
        .where(SpaceMember.space_id == space.id)
        .execution_options(synchronize_session=False)
    )
    spaces.audit(
        db,
        "space_purged",
        actor_id=None,
        space_id=space.id,
        detail=space.name if space.kind == "shared" else None,
    )
    db.delete(space)
    db.flush()


def purge_space(
    factory: sessionmaker[Session], modules: Sequence[LoadedModule], space_id: int
) -> None:
    """Every module's rows of this space, then its members, then the space itself."""
    _require_hooks(modules)
    with _transaction(factory) as db:
        space = db.get(Space, space_id)
        if space is None:
            raise PurgeError(f"no space {space_id}; nothing was deleted")
        _purge_space(db, modules, space)


def check_user(db: Session, username: str) -> User:
    """The person ``purge_user`` may delete: existing, inactive and not the owner."""
    user = db.scalar(select(User).where(User.username == username))
    if user is None:
        raise PurgeError(f"no user {username!r}; nothing was deleted")
    if user.role == "owner":
        raise PurgeError("the owner cannot be purged; nothing was deleted")
    if user.is_active:
        raise PurgeError(f"user {username!r} is active; deactivate them first; nothing was deleted")
    return user


def shared_memberships(db: Session, user_id: int) -> list[tuple[Space, SpaceMember]]:
    """Every shared space the person is in (any status, archived ones too)."""
    rows = db.execute(
        select(Space, SpaceMember)
        .join(SpaceMember, SpaceMember.space_id == Space.id)
        .where(SpaceMember.user_id == user_id, Space.kind == "shared")
        .order_by(Space.id)
    ).all()
    return [(space, member) for space, member in rows]


def purge_user(
    factory: sessionmaker[Session], modules: Sequence[LoadedModule], username: str
) -> None:
    """Delete an inactive person and everything kept for them.

    Shared spaces keep their data: the person leaves them (a manager hands over as usual).
    """
    _require_hooks(modules)
    with _transaction(factory) as db:
        user = check_user(db, username)
        uid = user.id
        for module in modules:
            if module.spec.purge_user is not None:
                module.spec.purge_user(db, uid)
        private = db.scalar(
            select(Space).where(Space.kind == "personal", Space.owner_user_id == uid)
        )
        if private is not None:
            _purge_space(db, modules, private)
        for space, member in shared_memberships(db, uid):
            if space.archived_at is None:
                spaces.remove_member(db, space, user, uid)
            else:
                db.delete(member)
        for model in (Invite, ModuleGrant, UserSession, HomeLayout):
            db.execute(
                delete(model)
                .where(model.user_id == uid)
                .execution_options(synchronize_session=False)
            )
        spaces.audit(db, "person_purged", actor_id=None, subject_user_id=uid, detail=username)
        db.delete(user)


def purge_due(
    factory: sessionmaker[Session],
    modules: Sequence[LoadedModule],
    older_than: timedelta = timedelta(days=30),
) -> int:
    """Purge shared spaces archived longer than ``older_than`` ago; returns how many."""
    _require_hooks(modules)
    cutoff = utcnow() - older_than
    with _transaction(factory) as db:
        due = list(
            db.scalars(
                select(Space)
                .where(
                    Space.kind == "shared",
                    Space.archived_at.is_not(None),
                    Space.archived_at < cutoff,
                )
                .order_by(Space.id)
            )
        )
        for space in due:
            _purge_space(db, modules, space)
        return len(due)
