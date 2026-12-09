"""SQLAlchemy model. The table uses the ``tasks_`` prefix, as the module convention requires."""

from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, Integer, String
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

STATUSES = ("queued", "doing", "done", "failed")
MAX_TITLE = 200
MAX_SOURCE = 40
MAX_DETAIL = 300
HISTORY_LIMIT = 10  # finished (done/failed) tasks shown in the list


class Base(DeclarativeBase):
    """Module-private base: keeps this module's metadata apart from the core's."""


class Task(Base):
    __tablename__ = "tasks_task"
    __table_args__ = (CheckConstraint("status IN ('queued','doing','done','failed')"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(MAX_TITLE))
    status: Mapped[str] = mapped_column(String(16), default="doing")
    source: Mapped[str] = mapped_column(String(MAX_SOURCE), default="agent")
    detail: Mapped[str | None] = mapped_column(String(MAX_DETAIL), default=None)
    created_at: Mapped[datetime] = mapped_column(DateTime)
    updated_at: Mapped[datetime] = mapped_column(DateTime)
