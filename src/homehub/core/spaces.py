"""Spaces: one private space per person, and shared spaces with members.

Plain functions on a session; the HTTP routes are separate. None of these tables is
space-scoped. Every change writes an audit line; ``detail`` never holds module data.
"""

from collections.abc import Sequence

from sqlalchemy import case, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from homehub.core.models import MEMBER_ROLES, AuditEvent, Space, SpaceMember, User
from homehub.core.security import utcnow

MAX_NAME = 64


class SpaceError(Exception):
    """A refused space operation: ``code`` is the API answer, ``status`` the HTTP status."""

    def __init__(self, code: str, status: int) -> None:
        super().__init__(code)
        self.code = code
        self.status = status


def _not_found() -> SpaceError:
    return SpaceError("space_not_found", 404)


def audit(
    db: Session,
    action: str,
    *,
    actor_id: int | None,
    subject_user_id: int | None = None,
    space_id: int | None = None,
    detail: str | None = None,
) -> None:
    """Add one audit line; the caller commits."""
    db.add(
        AuditEvent(
            at=utcnow(),
            actor_user_id=actor_id,
            action=action,
            subject_user_id=subject_user_id,
            space_id=space_id,
            detail=detail[:200] if detail else None,
        )
    )


def _select_personal(db: Session, user_id: int) -> Space | None:
    return db.scalar(select(Space).where(Space.kind == "personal", Space.owner_user_id == user_id))


def ensure_personal_space(db: Session, user: User) -> Space:
    """The person's private space; made (with the person as manager) when missing."""
    space = _select_personal(db, user.id)
    if space is not None:
        return space
    try:
        space = Space(kind="personal", name="", owner_user_id=user.id, created_at=utcnow())
        db.add(space)
        db.flush()
        db.add(
            SpaceMember(
                space_id=space.id,
                user_id=user.id,
                role="manager",
                status="active",
                created_at=utcnow(),
            )
        )
        db.commit()
    except IntegrityError:
        db.rollback()  # another request made it first
        space = _select_personal(db, user.id)
        if space is None:
            raise
    return space


def personal_space_id(db: Session, user_id: int) -> int | None:
    space = _select_personal(db, user_id)
    return None if space is None else space.id


def membership(db: Session, space_id: int, user_id: int) -> SpaceMember | None:
    """The membership row in any status."""
    return db.get(SpaceMember, (space_id, user_id))


def _memberships(db: Session, user_id: int, status: str) -> list[tuple[Space, SpaceMember]]:
    rows = db.execute(
        select(Space, SpaceMember)
        .join(SpaceMember, SpaceMember.space_id == Space.id)
        .where(
            SpaceMember.user_id == user_id,
            SpaceMember.status == status,
            Space.archived_at.is_(None),
        )
        .order_by(case((Space.kind == "personal", 0), else_=1), Space.id)
    ).all()
    return [(space, member) for space, member in rows]


def spaces_of(db: Session, user_id: int) -> list[tuple[Space, SpaceMember]]:
    """Active memberships of non-archived spaces, the private space first."""
    return _memberships(db, user_id, "active")


def invitations_of(db: Session, user_id: int) -> list[tuple[Space, SpaceMember]]:
    """Open invitations to non-archived spaces."""
    return _memberships(db, user_id, "invited")


def members_of(db: Session, space_id: int) -> list[tuple[SpaceMember, User]]:
    rows = db.execute(
        select(SpaceMember, User)
        .join(User, User.id == SpaceMember.user_id)
        .where(SpaceMember.space_id == space_id)
        .order_by(SpaceMember.created_at, SpaceMember.user_id)
    ).all()
    return [(member, user) for member, user in rows]


def _clean_name(name: str) -> str:
    cleaned = name.strip()
    if not 1 <= len(cleaned) <= MAX_NAME:
        raise SpaceError("bad_name", 422)
    return cleaned


def _check_role(role: str) -> str:
    if role not in MEMBER_ROLES:
        raise SpaceError("bad_member", 422)
    return role


def _active_user(db: Session, user_id: int) -> User:
    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise SpaceError("bad_member", 422)
    return user


def _shared(space: Space) -> None:
    if space.archived_at is not None:
        raise _not_found()
    if space.kind != "shared":
        raise SpaceError("personal_space", 409)


def _require_manager(db: Session, space: Space, actor: User) -> None:
    _shared(space)
    member = membership(db, space.id, actor.id)
    if member is None or member.status != "active":
        raise _not_found()
    if member.role != "manager":
        raise SpaceError("not_manager", 403)


def create_shared(db: Session, creator: User, name: str, member_ids: Sequence[int]) -> Space:
    """A shared space: the creator is its manager, the others are invited as editors."""
    cleaned = _clean_name(name)
    others = list(dict.fromkeys(member_ids))
    for user_id in others:
        if user_id == creator.id:
            raise SpaceError("bad_member", 422)
        _active_user(db, user_id)
    now = utcnow()
    space = Space(kind="shared", name=cleaned, owner_user_id=None, created_at=now)
    db.add(space)
    db.flush()
    db.add(
        SpaceMember(
            space_id=space.id, user_id=creator.id, role="manager", status="active", created_at=now
        )
    )
    audit(db, "space_created", actor_id=creator.id, space_id=space.id)
    for user_id in others:
        db.add(
            SpaceMember(
                space_id=space.id,
                user_id=user_id,
                role="editor",
                status="invited",
                invited_by=creator.id,
                created_at=now,
            )
        )
        audit(db, "member_invited", actor_id=creator.id, subject_user_id=user_id, space_id=space.id)
    db.commit()
    return space


def add_member(
    db: Session, space: Space, actor: User, user_id: int, role: str = "editor"
) -> SpaceMember:
    """Invite a person (manager only). They see nothing of the space until they accept."""
    _require_manager(db, space, actor)
    _check_role(role)
    _active_user(db, user_id)
    if membership(db, space.id, user_id) is not None:
        raise SpaceError("bad_member", 422)
    member = SpaceMember(
        space_id=space.id,
        user_id=user_id,
        role=role,
        status="invited",
        invited_by=actor.id,
        created_at=utcnow(),
    )
    db.add(member)
    audit(db, "member_invited", actor_id=actor.id, subject_user_id=user_id, space_id=space.id)
    db.commit()
    return member


def _active_managers(db: Session, space_id: int) -> list[SpaceMember]:
    return list(
        db.scalars(
            select(SpaceMember).where(
                SpaceMember.space_id == space_id,
                SpaceMember.role == "manager",
                SpaceMember.status == "active",
            )
        )
    )


def set_member_role(db: Session, space: Space, actor: User, user_id: int, role: str) -> SpaceMember:
    """Change a member's role (manager only). A space never loses its last manager."""
    _require_manager(db, space, actor)
    _check_role(role)
    member = membership(db, space.id, user_id)
    if member is None:
        raise SpaceError("bad_member", 422)
    if (
        member.role == "manager"
        and role != "manager"
        and member.status == "active"
        and len(_active_managers(db, space.id)) <= 1
    ):
        raise SpaceError("bad_member", 422)
    member.role = role
    audit(
        db,
        "member_role",
        actor_id=actor.id,
        subject_user_id=user_id,
        space_id=space.id,
        detail=role,
    )
    db.commit()
    return member


def _invitation(db: Session, space_id: int, user: User) -> tuple[Space, SpaceMember]:
    space = db.get(Space, space_id)
    member = membership(db, space_id, user.id)
    if space is None or space.archived_at is not None or member is None:
        raise _not_found()
    if member.status != "invited":
        raise SpaceError("not_invited", 409)
    return space, member


def accept(db: Session, space_id: int, user: User) -> SpaceMember:
    space, member = _invitation(db, space_id, user)
    member.status = "active"
    audit(db, "member_joined", actor_id=user.id, subject_user_id=user.id, space_id=space.id)
    db.commit()
    return member


def decline(db: Session, space_id: int, user: User) -> None:
    space, member = _invitation(db, space_id, user)
    db.delete(member)
    audit(db, "member_declined", actor_id=user.id, subject_user_id=user.id, space_id=space.id)
    db.commit()


def remove_member(db: Session, space: Space, actor: User, user_id: int) -> None:
    """A manager removes anyone; a member removes themself (leaves).

    When the last manager leaves, the active member who joined first becomes manager; when
    nobody active is left, the space is archived.
    """
    _shared(space)
    actor_member = membership(db, space.id, actor.id)
    if actor_member is None or (actor_member.status != "active" and actor.id != user_id):
        raise _not_found()
    leaving = actor.id == user_id
    if not leaving and actor_member.role != "manager":
        raise SpaceError("not_manager", 403)
    member = membership(db, space.id, user_id)
    if member is None:
        raise SpaceError("bad_member", 422)
    was_manager = member.role == "manager" and member.status == "active"
    db.delete(member)
    db.flush()
    action = "member_left" if leaving else "member_removed"
    audit(db, action, actor_id=actor.id, subject_user_id=user_id, space_id=space.id)
    if was_manager and not _active_managers(db, space.id):
        heir = db.scalar(
            select(SpaceMember)
            .where(SpaceMember.space_id == space.id, SpaceMember.status == "active")
            .order_by(SpaceMember.created_at, SpaceMember.user_id)
            .limit(1)
        )
        if heir is not None:
            heir.role = "manager"
            audit(
                db,
                "member_role",
                actor_id=actor.id,
                subject_user_id=heir.user_id,
                space_id=space.id,
                detail="manager",
            )
    if not db.scalar(
        select(SpaceMember.user_id)
        .where(SpaceMember.space_id == space.id, SpaceMember.status == "active")
        .limit(1)
    ):
        space.archived_at = utcnow()
        audit(db, "space_archived", actor_id=actor.id, space_id=space.id)
    db.commit()


def rename(db: Session, space: Space, actor: User, name: str) -> Space:
    _require_manager(db, space, actor)
    space.name = _clean_name(name)
    audit(db, "space_renamed", actor_id=actor.id, space_id=space.id)
    db.commit()
    return space


def archive(db: Session, space: Space, actor: User) -> None:
    """Hide the space for everyone; the data is kept until ``homehub purge``."""
    _require_manager(db, space, actor)
    space.archived_at = utcnow()
    audit(db, "space_archived", actor_id=actor.id, space_id=space.id)
    db.commit()
