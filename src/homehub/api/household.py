"""The household: people, join and reset links, module access and the security log.

Owner routes give no module data: names, roles, module names and audit lines only.
"""

from datetime import datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import case, delete, select
from sqlalchemy.orm import Session

from homehub.api.auth import DisplayName, actor_name
from homehub.api.spaces import Id
from homehub.core import invites, spaces
from homehub.core.deps import AppSettings, CurrentUser, DbSession, Owner
from homehub.core.models import AuditEvent, Invite, ModuleGrant, Space, User, UserSession
from homehub.core.security import utcnow
from homehub.modules import LoadedModule

router = APIRouter(prefix="/api/household", tags=["household"])


def _modules(request: Request) -> list[LoadedModule]:
    modules: list[LoadedModule] = getattr(request.app.state, "modules", [])
    return modules


def _person(db: Session, user_id: int) -> User:
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no_such_user")
    return user


# --- links ------------------------------------------------------------------------------------


class LinkMade(BaseModel):
    id: int
    token: str
    path: str
    expires_at: datetime


class InviteOut(BaseModel):
    id: int
    kind: str
    username: str | None
    created_at: datetime
    expires_at: datetime
    used_at: datetime | None
    revoked_at: datetime | None


def _made(invite: Invite, token: str) -> LinkMade:
    return LinkMade(
        id=invite.id, token=token, path=invites.link_path(token), expires_at=invite.expires_at
    )


@router.post("/invites", response_model=LinkMade, status_code=status.HTTP_201_CREATED)
def make_invite(owner: Owner, db: DbSession, settings: AppSettings) -> LinkMade:
    invite, token = invites.make_join(db, owner, timedelta(hours=settings.invite_ttl_hours))
    db.commit()
    return _made(invite, token)


@router.get("/invites", response_model=list[InviteOut])
def list_invites(owner: Owner, db: DbSession) -> list[InviteOut]:
    now = utcnow()
    is_open = Invite.used_at.is_(None) & Invite.revoked_at.is_(None) & (Invite.expires_at > now)
    rows = db.execute(
        select(Invite, User.username)
        .outerjoin(User, User.id == Invite.user_id)
        .order_by(case((is_open, 0), else_=1), Invite.id.desc())
    ).all()
    return [
        InviteOut(
            id=i.id,
            kind=i.kind,
            username=name,
            created_at=i.created_at,
            expires_at=i.expires_at,
            used_at=i.used_at,
            revoked_at=i.revoked_at,
        )
        for i, name in rows
    ]


@router.delete("/invites/{invite_id}", status_code=status.HTTP_204_NO_CONTENT)
def revoke_invite(invite_id: Id, owner: Owner, db: DbSession) -> None:
    invite = db.get(Invite, invite_id)
    if invite is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "invite_not_found")
    if invite.used_at is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "invite_used")
    if invite.revoked_at is not None:
        return  # already revoked: nothing changes, nothing to log
    invite.revoked_at = utcnow()
    spaces.audit(
        db,
        "invite_revoked",
        actor_id=owner.id,
        subject_user_id=invite.user_id if invite.kind == "reset" else None,
    )
    db.commit()


@router.post(
    "/people/{user_id}/reset-link", response_model=LinkMade, status_code=status.HTTP_201_CREATED
)
def make_reset_link(user_id: Id, owner: Owner, db: DbSession, settings: AppSettings) -> LinkMade:
    target = _person(db, user_id)
    invite, token = invites.make_reset(db, owner, target, timedelta(hours=settings.reset_ttl_hours))
    db.commit()
    return _made(invite, token)


# --- people -----------------------------------------------------------------------------------


class PersonOut(BaseModel):
    id: int
    username: str
    display_name: str
    role: str
    is_active: bool


class PersonPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: DisplayName | None = None
    is_active: bool | None = None


def _person_out(user: User) -> PersonOut:
    return PersonOut(
        id=user.id,
        username=user.username,
        display_name=user.display_name or user.username,
        role=user.role,
        is_active=user.is_active,
    )


@router.get("/people", response_model=list[PersonOut])
def list_people(user: CurrentUser, db: DbSession) -> list[PersonOut]:
    query = select(User).order_by(User.id)
    if user.role != "owner":
        query = query.where(User.is_active.is_(True))
    return [_person_out(u) for u in db.scalars(query)]


@router.patch("/people/{user_id}", response_model=PersonOut)
def update_person(user_id: Id, body: PersonPatch, owner: Owner, db: DbSession) -> PersonOut:
    person = _person(db, user_id)
    if body.is_active is False and person.role == "owner":
        raise HTTPException(status.HTTP_409_CONFLICT, "owner_stays")
    if body.display_name is not None and body.display_name != person.display_name:
        person.display_name = body.display_name
        spaces.audit(
            db,
            "person_renamed",
            actor_id=owner.id,
            subject_user_id=person.id,
            detail=body.display_name,
        )
    if body.is_active is not None and body.is_active != person.is_active:
        person.is_active = body.is_active
        if not body.is_active:
            db.execute(
                delete(UserSession)
                .where(UserSession.user_id == person.id)
                .execution_options(synchronize_session=False)
            )
        action = "person_reactivated" if body.is_active else "person_deactivated"
        spaces.audit(db, action, actor_id=owner.id, subject_user_id=person.id)
    db.commit()
    return _person_out(person)


# --- module access ----------------------------------------------------------------------------


class ModuleAccessOut(BaseModel):
    name: str
    access: str
    spaces: str
    grantable: bool
    granted_to: list[int]


class GrantsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    modules: Annotated[list[Annotated[str, Field(max_length=64)]], Field(max_length=64)]


@router.get("/modules", response_model=list[ModuleAccessOut])
def list_modules(request: Request, owner: Owner, db: DbSession) -> list[ModuleAccessOut]:
    holders: dict[str, list[int]] = {}
    for grant in db.scalars(select(ModuleGrant).order_by(ModuleGrant.user_id)):
        holders.setdefault(grant.module, []).append(grant.user_id)
    return [
        ModuleAccessOut(
            name=m.name,
            access=m.spec.access,
            spaces=m.spec.spaces,
            grantable=m.spec.grantable,
            granted_to=holders.get(m.name, []),
        )
        for m in sorted(_modules(request), key=lambda m: m.name)
    ]


@router.put("/people/{user_id}/modules", response_model=list[str])
def set_modules(
    user_id: Id, body: GrantsIn, request: Request, owner: Owner, db: DbSession
) -> list[str]:
    person = _person(db, user_id)
    if person.role == "owner":
        raise HTTPException(status.HTTP_409_CONFLICT, "owner_has_all")
    grantable = {m.name for m in _modules(request) if m.spec.access == "grant" and m.spec.grantable}
    wanted = sorted(set(body.modules))
    if any(name not in grantable for name in wanted):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "bad_module")
    held = sorted(db.scalars(select(ModuleGrant.module).where(ModuleGrant.user_id == person.id)))
    if held != wanted:
        db.execute(
            delete(ModuleGrant)
            .where(ModuleGrant.user_id == person.id)
            .execution_options(synchronize_session=False)
        )
        now = utcnow()
        for name in wanted:
            db.add(ModuleGrant(user_id=person.id, module=name, granted_by=owner.id, created_at=now))
        spaces.audit(
            db,
            "modules_changed",
            actor_id=owner.id,
            subject_user_id=person.id,
            detail=",".join(wanted),
        )
        db.commit()
    return wanted


# --- security log -----------------------------------------------------------------------------


class AuditLine(BaseModel):
    id: int
    at: datetime
    action: str
    actor: str
    subject: str | None
    space: str | None
    detail: str | None


def _space_name(db: Session, space_id: int | None) -> str | None:
    space = db.get(Space, space_id) if space_id is not None else None
    if space is None:
        return None
    return "private" if space.kind == "personal" else space.name


def _subject_name(db: Session, user_id: int | None) -> str | None:
    user = db.get(User, user_id) if user_id is not None else None
    if user is None:
        return None
    return user.display_name or user.username


@router.get("/audit", response_model=list[AuditLine])
def audit_log(
    owner: Owner,
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    before_id: Annotated[int | None, Query(ge=1, le=2**62)] = None,
) -> list[AuditLine]:
    query = select(AuditEvent).order_by(AuditEvent.id.desc()).limit(limit)
    if before_id is not None:
        query = query.where(AuditEvent.id < before_id)
    return [
        AuditLine(
            id=r.id,
            at=r.at,
            action=r.action,
            actor=actor_name(db, r.actor_user_id),
            subject=_subject_name(db, r.subject_user_id),
            space=_space_name(db, r.space_id),
            detail=r.detail,
        )
        for r in db.scalars(query)
    ]
