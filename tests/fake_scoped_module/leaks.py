"""The planted bugs of the fake module. Each one is a mistake a real module could make."""

from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, sessionmaker

from homehub.core import spaces
from homehub.core.scope import unscoped_session


def all_notes(factory: sessionmaker[Session]) -> list[dict[str, Any]]:
    """``unscoped_list``: reads through an unscoped session, so it sees every space."""
    from tests.fake_scoped_module import Note, note_out

    with unscoped_session(factory) as db:
        return [note_out(n) for n in db.scalars(select(Note).order_by(Note.id))]


def any_note(factory: sessionmaker[Session], note_id: int) -> dict[str, Any] | None:
    """``get_by_id``: looks the row up in an unscoped session."""
    from tests.fake_scoped_module import Note, note_out

    with unscoped_session(factory) as db:
        note = db.get(Note, note_id)
        return None if note is None else note_out(note)


def count_everything(db: Session) -> int:
    """``count_all``: a Core count on the table, past the guard (the connection, not the ORM)."""
    from tests.fake_scoped_module import Note

    statement = select(func.count()).select_from(Note.__table__)
    return int(db.connection().execute(statement).scalar_one())


def delete_done_everywhere(factory: sessionmaker[Session]) -> None:
    """``bulk_delete``: "delete all done" in an unscoped session, so in every space."""
    from tests.fake_scoped_module import Note

    with unscoped_session(factory) as db:
        db.execute(delete(Note).where(Note.done.is_(True)))
        db.commit()


def notes_of_all_my_spaces(factory: sessionmaker[Session], user_id: int) -> list[dict[str, Any]]:
    """``private_leak``: "everything I can see" on the private view, shared spaces included."""
    from tests.fake_scoped_module import Note, note_out

    with unscoped_session(factory) as db:
        mine = [space.id for space, _ in spaces.spaces_of(db, user_id)]
        found = db.scalars(select(Note).where(Note.space_id.in_(mine)).order_by(Note.id))
        return [note_out(n) for n in found]
