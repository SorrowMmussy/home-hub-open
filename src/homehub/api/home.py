"""The Home page layout: which widgets a user added, in which order.

The server stores the list and nothing else. Which widgets exist is decided by the web build
(each feature registers its own), so ids are checked for shape only; the web app skips ids it
does not know, and they come back when the feature that owns them is installed again.
"""

from typing import Annotated

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.orm import Session

from homehub.core import spaces
from homehub.core.deps import CurrentUser, DbSession
from homehub.core.models import HomeLayout, User

router = APIRouter(prefix="/api/home", tags=["home"])

MAX_WIDGETS = 64
# "<feature id>:<widget id>", for example "budget:budget-summary".
WIDGET_ID_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}:[A-Za-z0-9][A-Za-z0-9._-]{0,63}$"


class WidgetRef(BaseModel):
    """One widget on Home. An object, so per-widget options can be added without a new API."""

    model_config = ConfigDict(extra="forbid")

    id: Annotated[str, Field(pattern=WIDGET_ID_PATTERN)]
    # Set for a widget of a ``shared`` module pinned to one space ("Shared: Home"). Left out of
    # answers when unset, so a layout without spaces reads exactly as before.
    space_id: Annotated[int | None, Field(ge=1, le=2**62)] = None


class Layout(BaseModel):
    model_config = ConfigDict(extra="forbid")

    widgets: Annotated[list[WidgetRef], Field(max_length=MAX_WIDGETS)]

    @field_validator("widgets")
    @classmethod
    def _no_duplicates(cls, widgets: list[WidgetRef]) -> list[WidgetRef]:
        ids = [(w.id, w.space_id) for w in widgets]
        if len(ids) != len(set(ids)):
            raise ValueError("a widget can be on Home only once")
        return widgets


def _my_space_ids(db: Session, user: User) -> set[int]:
    """Spaces where the person is an active member (archived spaces excluded)."""
    return {space.id for space, _ in spaces.spaces_of(db, user.id)}


@router.get("/layout", response_model=Layout, response_model_exclude_none=True)
def get_layout(user: CurrentUser, db: DbSession) -> Layout:
    row = db.get(HomeLayout, user.id)
    layout = Layout.model_validate({"widgets": row.widgets if row else []})
    if any(w.space_id is not None for w in layout.widgets):
        # A space the person left (or that was archived) drops out of the answer; the stored
        # row is not rewritten, so the widget comes back if they are added again.
        mine = _my_space_ids(db, user)
        layout.widgets = [w for w in layout.widgets if w.space_id is None or w.space_id in mine]
    return layout


@router.put("/layout", response_model=Layout, response_model_exclude_none=True)
def put_layout(body: Layout, user: CurrentUser, db: DbSession) -> Layout:
    wanted = {w.space_id for w in body.widgets if w.space_id is not None}
    if wanted and not wanted <= _my_space_ids(db, user):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "space_not_found")
    widgets = [w.model_dump(exclude_none=True) for w in body.widgets]
    row = db.get(HomeLayout, user.id)
    if row is None:
        db.add(HomeLayout(user_id=user.id, widgets=widgets))
    else:
        row.widgets = widgets
    db.commit()
    return body
