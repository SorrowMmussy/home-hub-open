"""The widget's one table. Table names start with the module id (``hello_``) so they never clash.

``SpaceScoped`` adds ``space_id``: the core then limits every query to the person's own space and
stamps it on new rows, so the code below never filters by person itself.
"""

from homehub.core.scope import SpaceScoped
from sqlalchemy import Integer, String
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

MAX_TEXT = 200


class Base(DeclarativeBase):
    """The widget's own base: its tables stay apart from the core's."""


class Note(SpaceScoped, Base):
    __tablename__ = "hello_note"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    text: Mapped[str] = mapped_column(String(MAX_TEXT))
