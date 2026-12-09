"""Roadmap tables (prefix ``tasks_rm_``)."""

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from homehub_tasks.models import Base

MAX_SLUG = 40
MAX_KEY = 40
MAX_CODE = 12
MAX_NAME = 120
MAX_LINE = 300  # exit, waiting_on, note, proof, next, item title, event detail
MAX_TEXT = 600  # description, question, meanwhile, answer
MAX_LINK = 500
MAX_WHO = 80

ITEM_STATUSES = ("open", "done", "dropped")
PART_STATUSES = ("idle", "in_progress", "stuck", "done")
MILESTONE_OVERRIDES = ("not_started", "in_progress", "done")
LANE_STATES = ("checked", "running", "queued")
OWNER_KINDS = ("part", "milestone")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({','.join(repr(v) for v in values)})"


class Project(Base):
    __tablename__ = "tasks_rm_project"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    slug: Mapped[str] = mapped_column(String(MAX_SLUG), unique=True)
    name: Mapped[str] = mapped_column(String(MAX_NAME))
    description: Mapped[str | None] = mapped_column(String(MAX_TEXT), default=None)
    repo_url: Mapped[str | None] = mapped_column(String(MAX_LINK), default=None)
    next: Mapped[str | None] = mapped_column(String(MAX_LINE), default=None)
    archived: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime)
    updated_at: Mapped[datetime] = mapped_column(DateTime)


class Milestone(Base):
    __tablename__ = "tasks_rm_milestone"
    __table_args__ = (
        UniqueConstraint("project_id", "code"),
        CheckConstraint(
            f"status_override IS NULL OR {_in('status_override', MILESTONE_OVERRIDES)}"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("tasks_rm_project.id", ondelete="CASCADE"))
    code: Mapped[str] = mapped_column(String(MAX_CODE))
    position: Mapped[int] = mapped_column(Integer, default=0)
    name: Mapped[str] = mapped_column(String(MAX_NAME))
    exit: Mapped[str | None] = mapped_column(String(MAX_LINE), default=None)
    exit_met_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    status_override: Mapped[str | None] = mapped_column(String(16), default=None)
    needs: Mapped[list[str] | None] = mapped_column(JSON, default=None)
    proof_text: Mapped[str | None] = mapped_column(String(MAX_LINE), default=None)
    removed_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class Part(Base):
    __tablename__ = "tasks_rm_part"
    __table_args__ = (
        UniqueConstraint("project_id", "key"),
        CheckConstraint(f"status IS NULL OR {_in('status', PART_STATUSES)}"),
        CheckConstraint(f"lane_state IS NULL OR {_in('lane_state', LANE_STATES)}"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("tasks_rm_project.id", ondelete="CASCADE"))
    milestone_id: Mapped[int] = mapped_column(
        ForeignKey("tasks_rm_milestone.id", ondelete="CASCADE"), index=True
    )
    key: Mapped[str] = mapped_column(String(MAX_KEY))
    position: Mapped[int] = mapped_column(Integer, default=0)
    name: Mapped[str] = mapped_column(String(MAX_NAME))
    # NULL = automatic (derived from the items and the proof).
    status: Mapped[str | None] = mapped_column(String(16), default=None)
    waiting_on: Mapped[str | None] = mapped_column(String(MAX_LINE), default=None)
    note: Mapped[str | None] = mapped_column(String(MAX_LINE), default=None)
    lane: Mapped[str | None] = mapped_column(String(MAX_WHO), default=None)
    lane_state: Mapped[str | None] = mapped_column(String(16), default=None)
    proof_text: Mapped[str | None] = mapped_column(String(MAX_LINE), default=None)
    needs: Mapped[list[str] | None] = mapped_column(JSON, default=None)
    done_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    removed_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class Item(Base):
    __tablename__ = "tasks_rm_item"
    __table_args__ = (
        UniqueConstraint("project_id", "key"),
        CheckConstraint(_in("status", ITEM_STATUSES)),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("tasks_rm_project.id", ondelete="CASCADE"))
    part_id: Mapped[int] = mapped_column(
        ForeignKey("tasks_rm_part.id", ondelete="CASCADE"), index=True
    )
    key: Mapped[str] = mapped_column(String(MAX_KEY))
    position: Mapped[int] = mapped_column(Integer, default=0)
    title: Mapped[str] = mapped_column(String(MAX_LINE))
    status: Mapped[str] = mapped_column(String(16), default="open")
    link: Mapped[str | None] = mapped_column(String(MAX_LINK), default=None)
    done_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    done_by: Mapped[str | None] = mapped_column(String(MAX_WHO), default=None)


class Decision(Base):
    __tablename__ = "tasks_rm_decision"
    __table_args__ = (UniqueConstraint("project_id", "key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("tasks_rm_project.id", ondelete="CASCADE"))
    key: Mapped[str] = mapped_column(String(MAX_KEY))
    question: Mapped[str] = mapped_column(String(MAX_TEXT))
    context: Mapped[str | None] = mapped_column(String(MAX_TEXT), default=None)
    options: Mapped[list[Any]] = mapped_column(JSON)
    default_option: Mapped[int] = mapped_column(Integer, default=0)
    meanwhile: Mapped[str | None] = mapped_column(String(MAX_TEXT), default=None)
    asked_by: Mapped[str] = mapped_column(String(MAX_WHO), default="agent")
    created_at: Mapped[datetime] = mapped_column(DateTime)
    answered_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    answer: Mapped[str | None] = mapped_column(String(MAX_TEXT), default=None)
    # Index into ``options``; NULL when the owner typed their own answer ("Other").
    answer_option: Mapped[int | None] = mapped_column(Integer, default=None)
    answered_by: Mapped[str | None] = mapped_column(String(MAX_WHO), default=None)
    seen_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    # The agent chat that asked (https://claude.ai/…), shown as "Open chat".
    chat_url: Mapped[str | None] = mapped_column(String(MAX_LINK), default=None)
    # Key of the part that waits for the answer (it shows as blocked until then).
    part_key: Mapped[str | None] = mapped_column(String(MAX_KEY), default=None)
    # Structured ask (tasks0005): "choice" | "do_it" | "free", per-option trade-off and price,
    # steps for a do-it-yourself ask, a price line, and "Snooze 1 day".
    kind: Mapped[str | None] = mapped_column(String(10), default=None)
    option_details: Mapped[list[Any] | None] = mapped_column(JSON, default=None)
    steps: Mapped[list[Any] | None] = mapped_column(JSON, default=None)
    price: Mapped[str | None] = mapped_column(String(40), default=None)
    snoozed_until: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class ProofImage(Base):
    __tablename__ = "tasks_rm_proof_image"
    __table_args__ = (
        CheckConstraint(_in("owner_kind", OWNER_KINDS)),
        Index("ix_tasks_rm_proof_image_owner", "owner_kind", "owner_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("tasks_rm_project.id", ondelete="CASCADE"))
    owner_kind: Mapped[str] = mapped_column(String(16))
    owner_id: Mapped[int] = mapped_column(Integer)
    label: Mapped[str | None] = mapped_column(String(MAX_KEY), default=None)
    content_type: Mapped[str] = mapped_column(String(32))
    # Deleted (set to NULL) once ``expires_at`` has passed; the row stays as "Expired <date>".
    data: Mapped[bytes | None] = mapped_column(LargeBinary, default=None, deferred=True)
    created_at: Mapped[datetime] = mapped_column(DateTime)
    expires_at: Mapped[datetime] = mapped_column(DateTime)


class Event(Base):
    __tablename__ = "tasks_rm_event"
    __table_args__ = (Index("ix_tasks_rm_event_project_at", "project_id", "id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("tasks_rm_project.id", ondelete="CASCADE"))
    at: Mapped[datetime] = mapped_column(DateTime)
    by: Mapped[str] = mapped_column(String(MAX_WHO))
    kind: Mapped[str] = mapped_column(String(32))
    ref_kind: Mapped[str] = mapped_column(String(16))
    ref: Mapped[str] = mapped_column(String(MAX_KEY))
    detail: Mapped[str | None] = mapped_column(String(MAX_LINE), default=None)
