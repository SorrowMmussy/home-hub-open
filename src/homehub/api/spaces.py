"""Shared spaces over HTTP: thin wrappers over :mod:`homehub.core.spaces`.

A space the caller is not in (any status) is ``404 space_not_found`` on every route, so a
stranger cannot tell a foreign space from a missing one. ``SpaceError`` answers
``{"detail": code}`` (the handler is in :mod:`homehub.app`).
"""

from typing import Annotated, Literal

from fastapi import APIRouter, Path, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from homehub.core import spaces
from homehub.core.deps import CurrentUser, DbSession
from homehub.core.models import Space, SpaceMember, User
from homehub.core.spaces import SpaceError

router = APIRouter(prefix="/api/spaces", tags=["spaces"])

WRITE_ROLES = frozenset({"manager", "editor"})
MAX_ID = 2**62  # larger ids cannot be an SQLite INTEGER; refuse them before they reach the database
Id = Annotated[int, Path(ge=1, le=MAX_ID)]
UserId = Annotated[int, Field(ge=1, le=MAX_ID)]


class MemberOut(BaseModel):
    user_id: int
    display_name: str
    role: str
    status: str


class SpaceOut(BaseModel):
    id: int
    kind: str
    name: str
    role: str
    can_write: bool
    members: list[MemberOut]


class SpaceInviteOut(BaseModel):
    space_id: int
    name: str
    invited_by: str


class SpacesOut(BaseModel):
    spaces: list[SpaceOut]
    invites: list[SpaceInviteOut]


def display_name(user: User | None) -> str:
    if user is None:
        return ""
    return user.display_name or user.username


def space_out(db: Session, space: Space, member: SpaceMember) -> SpaceOut:
    """One space as its member sees it. A private space lists no members."""
    members = (
        []
        if space.kind == "personal"
        else [
            MemberOut(user_id=m.user_id, display_name=display_name(u), role=m.role, status=m.status)
            for m, u in spaces.members_of(db, space.id)
        ]
    )
    return SpaceOut(
        id=space.id,
        kind=space.kind,
        name=space.name,
        role=member.role,
        can_write=member.role in WRITE_ROLES,
        members=members,
    )


def spaces_out(db: Session, user: User) -> list[SpaceOut]:
    spaces.ensure_personal_space(db, user)
    return [space_out(db, s, m) for s, m in spaces.spaces_of(db, user.id)]


def invites_out(db: Session, user: User) -> list[SpaceInviteOut]:
    out = []
    for space, member in spaces.invitations_of(db, user.id):
        inviter = db.get(User, member.invited_by) if member.invited_by is not None else None
        out.append(
            SpaceInviteOut(space_id=space.id, name=space.name, invited_by=display_name(inviter))
        )
    return out


def _space_of(db: Session, space_id: int, user: User) -> tuple[Space, SpaceMember]:
    """The space and the caller's membership (any status); 404 for anything else."""
    space = db.get(Space, space_id)
    member = spaces.membership(db, space_id, user.id) if space is not None else None
    if space is None or member is None or space.archived_at is not None:
        raise SpaceError("space_not_found", 404)
    return space, member


def _current(db: Session, space: Space, user: User) -> SpaceOut:
    member = spaces.membership(db, space.id, user.id)
    if member is None:  # pragma: no cover - the caller just changed it
        raise SpaceError("space_not_found", 404)
    return space_out(db, space, member)


class NewSpace(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, Field(max_length=256)]
    member_ids: Annotated[list[UserId], Field(default_factory=list, max_length=64)]


class Rename(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, Field(max_length=256)]


class NewMember(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: UserId
    role: Literal["editor", "viewer"] = "editor"


class MemberRole(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["manager", "editor", "viewer"]


@router.get("", response_model=SpacesOut)
def list_spaces(user: CurrentUser, db: DbSession) -> SpacesOut:
    return SpacesOut(spaces=spaces_out(db, user), invites=invites_out(db, user))


@router.post("", response_model=SpaceOut, status_code=status.HTTP_201_CREATED)
def create_space(body: NewSpace, user: CurrentUser, db: DbSession) -> SpaceOut:
    space = spaces.create_shared(db, user, body.name, body.member_ids)
    return _current(db, space, user)


@router.patch("/{space_id}", response_model=SpaceOut)
def rename_space(space_id: Id, body: Rename, user: CurrentUser, db: DbSession) -> SpaceOut:
    space, _ = _space_of(db, space_id, user)
    spaces.rename(db, space, user, body.name)
    return _current(db, space, user)


@router.delete("/{space_id}", status_code=status.HTTP_204_NO_CONTENT)
def archive_space(space_id: Id, user: CurrentUser, db: DbSession) -> None:
    space, _ = _space_of(db, space_id, user)
    spaces.archive(db, space, user)


@router.post("/{space_id}/members", response_model=SpaceOut, status_code=status.HTTP_201_CREATED)
def add_member(space_id: Id, body: NewMember, user: CurrentUser, db: DbSession) -> SpaceOut:
    space, _ = _space_of(db, space_id, user)
    spaces.add_member(db, space, user, body.user_id, body.role)
    return _current(db, space, user)


@router.patch("/{space_id}/members/{user_id}", response_model=SpaceOut)
def set_role(
    space_id: Id, user_id: Id, body: MemberRole, user: CurrentUser, db: DbSession
) -> SpaceOut:
    space, _ = _space_of(db, space_id, user)
    spaces.set_member_role(db, space, user, user_id, body.role)
    return _current(db, space, user)


@router.delete("/{space_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_member(space_id: Id, user_id: Id, user: CurrentUser, db: DbSession) -> None:
    space, _ = _space_of(db, space_id, user)
    spaces.remove_member(db, space, user, user_id)


@router.post("/{space_id}/accept", response_model=SpaceOut)
def accept(space_id: Id, user: CurrentUser, db: DbSession) -> SpaceOut:
    space, _ = _space_of(db, space_id, user)
    member = spaces.accept(db, space.id, user)
    return space_out(db, space, member)


@router.post("/{space_id}/decline", status_code=status.HTTP_204_NO_CONTENT)
def decline(space_id: Id, user: CurrentUser, db: DbSession) -> None:
    space, _ = _space_of(db, space_id, user)
    spaces.decline(db, space.id, user)
