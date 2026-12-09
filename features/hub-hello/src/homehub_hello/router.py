"""``/api/hello``: list and add the signed-in person's notes.

``personal_scope`` on the router binds every request to the person's private space. Handlers take
``db: DbSession`` and get that bound session.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, status
from homehub.core.deps import DbSession
from homehub.core.scope import personal_scope
from pydantic import BaseModel, ConfigDict, StringConstraints
from sqlalchemy import select

from homehub_hello.models import MAX_TEXT, Note

PREFIX = "/api/hello"
SHOWN = 50  # the list returns the newest notes only

router = APIRouter(prefix=PREFIX, tags=["hello"], dependencies=[Depends(personal_scope)])

NoteText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_TEXT)
]


class NoteIn(BaseModel):
    text: NoteText


class NoteOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    text: str


@router.get("", response_model=list[NoteOut])
def list_notes(db: DbSession) -> list[NoteOut]:
    """The person's newest notes first."""
    notes = db.scalars(select(Note).order_by(Note.id.desc()).limit(SHOWN))
    return [NoteOut.model_validate(note) for note in notes]


@router.post("", response_model=NoteOut, status_code=status.HTTP_201_CREATED)
def add_note(body: NoteIn, db: DbSession) -> NoteOut:
    note = Note(text=body.text)  # space_id is stamped by the core
    db.add(note)
    db.commit()
    return NoteOut.model_validate(note)
