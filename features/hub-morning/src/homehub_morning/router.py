"""``/api/morning``: the one thing for the signed-in person, plus one read-only route for agents.

Every route of ``router`` runs in the person's private space (``personal_scope``; the
``X-Hub-Space`` header is ignored). The agent route binds the named person's space read-only.
"""

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from homehub.core import spaces
from homehub.core.agent import agent_subject, require_agent
from homehub.core.deps import DbSession
from homehub.core.scope import bind_space, personal_scope
from sqlalchemy.orm import Session

from homehub_morning import logic, service
from homehub_morning.models import DONE, INBOX, PLANNED
from homehub_morning.schemas import (
    AgentStatusOut,
    DayOut,
    EveningIn,
    HistoryOut,
    ItemCreate,
    ItemOut,
    ItemPatch,
    MitCreate,
    MitOut,
    MitPatch,
    PlanIn,
    SettingsOut,
    SettingsPatch,
    TodayOut,
)

PREFIX = "/api/morning"

router = APIRouter(prefix=PREFIX, tags=["morning"], dependencies=[Depends(personal_scope)])
agent_router = APIRouter(prefix=f"{PREFIX}/agent", tags=["morning"])

DateQuery = Annotated[date | None, Query(description="YYYY-MM-DD; default: the person's today")]
UserQuery = Annotated[str | None, Query(max_length=64, description="username; default: the owner")]
NUDGES_OFF = "nudges_off"


def _day_or_today(db: Session, day: date | None) -> date:
    return day or service.today(db)


# --------------------------------------------------------------------------------- today


@router.get("/today", response_model=TodayOut)
def get_today(db: DbSession, date: DateQuery = None) -> TodayOut:
    out = service.build_today(db, _day_or_today(db, date))
    db.commit()  # the settings row is created on first use
    return out


# ------------------------------------------------------------------------------ settings


@router.get("/settings", response_model=SettingsOut)
def get_settings(db: DbSession) -> SettingsOut:
    out = service.settings_out(service.get_settings(db))
    db.commit()
    return out


@router.patch("/settings", response_model=SettingsOut)
def patch_settings(body: SettingsPatch, db: DbSession) -> SettingsOut:
    row = service.get_settings(db)
    for field in body.model_fields_set:
        setattr(row, field, getattr(body, field))
    row.updated_at = service.now()
    db.commit()
    return service.settings_out(row)


# ---------------------------------------------------------------------------------- days


@router.put("/days/{day}/plan", response_model=TodayOut)
def save_plan(day: date, body: PlanIn, db: DbSession) -> TodayOut:
    """The whole morning: the one thing, up to two extras and an optional "when"."""
    service.save_plan(db, day, [body.highlight, *body.extras], body.when)
    db.commit()
    return service.build_today(db, day)


@router.post("/days/{day}/evening", response_model=DayOut)
def close_evening(day: date, body: EveningIn, db: DbSession) -> DayOut:
    """The optional evening: "Did you do it?" and a win. Unfinished things go back to the inbox."""
    row = service.close_evening(db, day, body.did_it, body.win)
    db.commit()
    return service.day_out(row)


# ---------------------------------------------------------------------------------- MITs


@router.post("/days/{day}/mits", response_model=MitOut, status_code=status.HTTP_201_CREATED)
def add_mit(day: date, body: MitCreate, db: DbSession) -> MitOut:
    """One more thing for the day, from the backlog or new. The first one is the one thing."""
    if body.item_id is not None:
        item = service.need_item(db, body.item_id)
    else:
        assert body.title is not None  # noqa: S101 (validated by MitCreate)
        item = service.new_item(db, body.title, state=INBOX, source="new")
    mit = service.add_mit(db, day, item)
    db.commit()
    return service.mits_out(db, [mit])[0]


@router.patch("/mits/{mit_id}", response_model=MitOut)
def patch_mit(mit_id: int, body: MitPatch, db: DbSession) -> MitOut:
    mit, item = service.need_mit(db, mit_id)
    service.mark(db, mit, item, body.done)
    db.commit()
    return service.mits_out(db, [mit])[0]


# --------------------------------------------------------------------------------- items


@router.post("/items", response_model=ItemOut, status_code=status.HTTP_201_CREATED)
def create_item(body: ItemCreate, db: DbSession) -> ItemOut:
    item = service.new_item(db, body.title, state=body.state, source="quick")
    db.commit()
    return service.items_out([item])[0]


@router.patch("/items/{item_id}", response_model=ItemOut)
def patch_item(item_id: int, body: ItemPatch, db: DbSession) -> ItemOut:
    item = service.need_item(db, item_id)
    if body.title is not None:
        item.title = body.title
    if body.state is not None:
        if item.state in (PLANNED, DONE):
            raise HTTPException(status.HTTP_409_CONFLICT, service.TAKEN)
        service.set_state(item, body.state)
    item.updated_at = service.now()
    db.commit()
    return service.items_out([item])[0]


# ------------------------------------------------------------------------------- history


@router.get("/history", response_model=HistoryOut)
def get_history(db: DbSession, date: DateQuery = None) -> HistoryOut:
    out = service.build_history(db, _day_or_today(db, date))
    db.commit()
    return out


# --------------------------------------------------------------------------------- agent


@agent_router.get("/status", response_model=AgentStatusOut, dependencies=[Depends(require_agent)])
def agent_status(
    db: DbSession,
    user: UserQuery = None,
    date: DateQuery = None,
) -> AgentStatusOut:
    """Read-only, for the nudge timer: is the one thing picked today, and is the day closed?

    Answers only for a person who set a nudge time (404 ``nudges_off`` otherwise); counts and
    times only, never a title, a note or an answer.
    """
    subject = agent_subject(db, user)
    space_id = spaces.personal_space_id(db, subject.id)  # looked up, never made here
    if space_id is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, NUDGES_OFF)
    bind_space(db, space_id, user_id=subject.id, can_write=False)
    settings = service.find_settings(db)
    if settings is None or (settings.nudge_morning is None and settings.nudge_evening is None):
        raise HTTPException(status.HTTP_404_NOT_FOUND, NUDGES_OFF)
    day = date or logic.local_today(settings.timezone, service.now())
    out = service.agent_status(db, settings, day)
    return AgentStatusOut(**out.model_dump(), user=subject.username)
