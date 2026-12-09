"""``/api/tasks/chats``: what each open agent chat is about and what it waits on.

A hook or script beside the agents writes with the agent token; the Hub login reads.
"""

from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal, Self

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, Response
from fastapi import status as http
from homehub.core.deps import CurrentUser, DbSession
from homehub.core.security import utcnow
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from sqlalchemy import JSON, DateTime, String, or_, select
from sqlalchemy.orm import Mapped, mapped_column

from homehub_tasks import asks, media
from homehub_tasks.auth import require_agent_token
from homehub_tasks.models import Base

PREFIX = "/api/tasks/chats"
CHAT_ID_PATTERN = r"^[A-Za-z0-9_-]{1,100}$"
CHAT_URL_PATTERN = r"^https://claude\.ai/\S*$"
MAX_TITLE = 120
MAX_LINE = 300
MAX_URL = 500
STALE_AFTER = timedelta(days=7)
SNOOZE = timedelta(days=1)
MAX_ANSWER = 2000
# The owner's attached picture sits in ``tasks_media`` as kind "chat" under this prefix (ids never
# contain "~").
ANSWER_REF = "a~"
AnswerAction = Literal["answer", "not_needed", "done"]


class Chat(Base):
    __tablename__ = "tasks_chat"

    id: Mapped[str] = mapped_column(String(100), primary_key=True)
    title: Mapped[str] = mapped_column(String(MAX_TITLE))
    waiting_on: Mapped[str | None] = mapped_column(String(MAX_LINE), default=None)
    next: Mapped[str | None] = mapped_column(String(MAX_LINE), default=None)
    chat_url: Mapped[str | None] = mapped_column(String(MAX_URL), default=None)
    created_at: Mapped[datetime] = mapped_column(DateTime)
    updated_at: Mapped[datetime] = mapped_column(DateTime)
    # The structured ask (all optional; without it ``waiting_on`` is the question).
    question: Mapped[str | None] = mapped_column(String(600), default=None)
    context: Mapped[str | None] = mapped_column(String(600), default=None)
    kind: Mapped[str | None] = mapped_column(String(10), default=None)
    options: Mapped[list[Any] | None] = mapped_column(JSON, default=None)
    steps: Mapped[list[Any] | None] = mapped_column(JSON, default=None)
    price: Mapped[str | None] = mapped_column(String(40), default=None)
    # The owner's answer; a relay script delivers it into the chat and sets ``delivered_at``.
    answer_action: Mapped[str | None] = mapped_column(String(12), default=None)
    answer_option: Mapped[str | None] = mapped_column(String(40), default=None)
    answer_text: Mapped[str | None] = mapped_column(String(MAX_ANSWER), default=None)
    answered_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    answered_by: Mapped[str | None] = mapped_column(String(40), default=None)
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    snoozed_until: Mapped[datetime | None] = mapped_column(DateTime, default=None)


Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_TITLE)]
Line = Annotated[str, StringConstraints(strip_whitespace=True, max_length=MAX_LINE)]
ChatUrl = Annotated[str, StringConstraints(max_length=MAX_URL, pattern=CHAT_URL_PATTERN)]


class ChatUpsert(asks.AskFields):
    model_config = ConfigDict(extra="forbid")

    title: Title
    # Null (or empty) = not waiting on the owner.
    waiting_on: Line | None = None
    next: Line | None = None
    chat_url: ChatUrl | None = None
    updated_at: datetime | None = Field(default=None, description="default: now")


class ChatAnswerOut(BaseModel):
    action: AnswerAction
    option_key: str | None
    option_label: str | None
    text: str | None
    answered_at: datetime
    answered_by: str | None
    delivered_at: datetime | None
    has_media: bool = False


class ChatOut(BaseModel):
    id: str
    title: str
    waiting_on: str | None
    next: str | None
    chat_url: str | None
    updated_at: datetime
    media: media.MediaOut | None
    question: str | None = None
    context: str | None = None
    kind: asks.Kind = "free"
    options: list[asks.Option] = Field(default_factory=list)
    steps: list[str] = Field(default_factory=list)
    price: str | None = None
    answer: ChatAnswerOut | None = None
    snoozed_until: datetime | None = None


Text = Annotated[str, StringConstraints(strip_whitespace=True, max_length=MAX_ANSWER)]


class ChatAnswerIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: AnswerAction = "answer"
    option_key: asks.OptionKey | None = None
    text: Text | None = None

    @model_validator(mode="after")
    def _something(self) -> Self:
        if self.action == "answer" and not self.option_key and not self.text:
            raise ValueError("give option_key, text or both")
        return self


class RelayOut(BaseModel):
    """One owner answer for the relay script to type into the chat."""

    chat_id: str
    chat_url: str | None
    title: str
    question: str | None
    action: AnswerAction
    option_key: str | None
    option_label: str | None
    text: str | None
    media_url: str | None
    answered_at: datetime
    delivered_at: datetime | None


ChatId = Annotated[str, Path(pattern=CHAT_ID_PATTERN)]
router = APIRouter(prefix=PREFIX, tags=["chats"])


def _naive_utc(value: datetime) -> datetime:
    return value.astimezone(UTC).replace(tzinfo=None) if value.tzinfo else value


def _options(row: Chat) -> list[asks.Option]:
    return [asks.Option.model_validate(o) for o in row.options or []]


def _label(row: Chat) -> str | None:
    return next((o.label for o in _options(row) if o.key == row.answer_option), None)


def _answer(row: Chat, has_media: bool) -> ChatAnswerOut | None:
    if row.answered_at is None or row.answer_action is None:
        return None
    return ChatAnswerOut(
        action=row.answer_action,
        option_key=row.answer_option,
        option_label=_label(row),
        text=row.answer_text,
        answered_at=row.answered_at,
        answered_by=row.answered_by,
        delivered_at=row.delivered_at,
        has_media=has_media,
    )


def _out(row: Chat, shown: media.Media | None, has_answer_media: bool = False) -> ChatOut:
    options = _options(row)
    return ChatOut(
        id=row.id,
        title=row.title,
        waiting_on=row.waiting_on,
        next=row.next,
        chat_url=row.chat_url,
        updated_at=row.updated_at,
        media=media.out(shown, f"{PREFIX}/{row.id}/media"),
        question=row.question,
        context=row.context,
        kind=asks.effective_kind(row.kind, options, row.steps or []),
        options=options,
        steps=[str(s) for s in row.steps or []],
        price=row.price,
        answer=_answer(row, has_answer_media),
        snoozed_until=row.snoozed_until,
    )


def _clear_answer(db: DbSession, row: Chat) -> None:
    row.answer_action = row.answer_option = row.answer_text = row.answered_by = None
    row.answered_at = row.delivered_at = row.snoozed_until = None
    media.remove(db, "chat", ANSWER_REF + row.id)


@router.get("", response_model=list[ChatOut])
def list_chats(_user: CurrentUser, db: DbSession) -> list[ChatOut]:
    """Chats waiting on the owner first, then the rest; newest first in each.

    A chat that waits on nobody and was not updated for 7 days drops out.
    """
    cutoff = utcnow() - STALE_AFTER
    rows = db.scalars(
        select(Chat)
        .where(or_(Chat.waiting_on.is_not(None), Chat.updated_at > cutoff))
        .order_by(Chat.updated_at.desc(), Chat.id)
    ).all()
    ids = [row.id for row in rows]
    shown = media.live(db, "chat", ids + [ANSWER_REF + i for i in ids])
    waiting = [r for r in rows if r.waiting_on is not None]
    rest = [r for r in rows if r.waiting_on is None]
    return [_out(row, shown.get(row.id), ANSWER_REF + row.id in shown) for row in [*waiting, *rest]]


@router.get("/answers", response_model=list[RelayOut], dependencies=[Depends(require_agent_token)])
def list_answers(
    db: DbSession, state: Annotated[Literal["pending", "delivered"], Query()] = "pending"
) -> list[RelayOut]:
    """Owner answers for the relay script, oldest first. ``pending`` = not delivered yet."""
    query = select(Chat).where(Chat.answered_at.is_not(None))
    query = query.where(
        Chat.delivered_at.is_(None) if state == "pending" else Chat.delivered_at.is_not(None)
    )
    rows = db.scalars(query.order_by(Chat.answered_at, Chat.id)).all()
    attached = media.live(db, "chat", [ANSWER_REF + r.id for r in rows])
    return [
        RelayOut(
            chat_id=r.id,
            chat_url=r.chat_url,
            title=r.title,
            question=r.question or r.waiting_on,
            action=r.answer_action,
            option_key=r.answer_option,
            option_label=_label(r),
            text=r.answer_text,
            media_url=f"{PREFIX}/{r.id}/answer/media" if ANSWER_REF + r.id in attached else None,
            answered_at=r.answered_at,
            delivered_at=r.delivered_at,
        )
        for r in rows
    ]


@router.put("/{chat_id}", response_model=ChatOut, dependencies=[Depends(require_agent_token)])
def upsert_chat(chat_id: ChatId, body: ChatUpsert, db: DbSession, response: Response) -> ChatOut:
    now = utcnow()
    row = db.get(Chat, chat_id)
    if row is None:
        row = Chat(id=chat_id, created_at=now)
        db.add(row)
        response.status_code = http.HTTP_201_CREATED
    waiting_on = body.waiting_on or None
    # A new question (other words) clears the old answer and any snooze.
    new_ask = waiting_on is not None and (
        waiting_on != row.waiting_on or (body.question or None) != row.question
    )
    row.title = body.title
    row.waiting_on = waiting_on
    row.question = body.question or None
    row.context = body.context or None
    row.kind = body.kind
    row.options = [o.model_dump(exclude_none=True) for o in body.options] or None
    row.steps = list(body.steps) or None
    row.price = body.price or None
    if new_ask and response.status_code != http.HTTP_201_CREATED:
        _clear_answer(db, row)
    row.next = body.next or None
    row.chat_url = body.chat_url
    row.updated_at = min(_naive_utc(body.updated_at), now) if body.updated_at else now
    db.commit()
    return _out(row, media.live(db, "chat", [chat_id]).get(chat_id))


@router.delete(
    "/{chat_id}",
    status_code=http.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_agent_token)],
)
def delete_chat(chat_id: ChatId, db: DbSession) -> None:
    """The chat was archived: forget it and its media. Deleting twice is fine."""
    row = db.get(Chat, chat_id)
    if row is not None:
        db.delete(row)
    media.remove(db, "chat", chat_id)
    media.remove(db, "chat", ANSWER_REF + chat_id)
    db.commit()


@router.put(
    "/{chat_id}/media",
    response_model=media.MediaOut,
    dependencies=[Depends(require_agent_token)],
)
async def put_chat_media(chat_id: ChatId, request: Request, db: DbSession) -> media.MediaOut:
    """The body is the picture or video itself (at most 8 MB); it replaces the previous one."""
    payload = await media.read_body(request)
    if db.get(Chat, chat_id) is None:
        raise HTTPException(http.HTTP_404_NOT_FOUND, "unknown chat: send PUT chats/{id} first")
    row = media.store(db, "chat", chat_id, payload)
    db.commit()
    return media.out_of(row, f"{PREFIX}/{chat_id}/media")


@router.get("/{chat_id}/media")
def get_chat_media(chat_id: ChatId, _user: CurrentUser, db: DbSession) -> Response:
    return media.serve(db, "chat", chat_id)


# ------------------------------------------------------------------------- owner answers


def _chat(db: DbSession, chat_id: str) -> Chat:
    row = db.get(Chat, chat_id)
    if row is None:
        raise HTTPException(http.HTTP_404_NOT_FOUND, "unknown chat")
    return row


def _open_for_answer(row: Chat) -> None:
    if row.delivered_at is not None:
        raise HTTPException(
            http.HTTP_409_CONFLICT, "the agent already has your answer; it cannot change"
        )


@router.post("/{chat_id}/answer", response_model=ChatOut)
def answer_chat(chat_id: ChatId, body: ChatAnswerIn, user: CurrentUser, db: DbSession) -> ChatOut:
    """The owner's answer (Hub login). It can change until the relay delivers it."""
    row = _chat(db, chat_id)
    _open_for_answer(row)
    if body.option_key is not None and body.option_key not in {o.key for o in _options(row)}:
        raise HTTPException(http.HTTP_422_UNPROCESSABLE_CONTENT, "option is not one of the choices")
    row.answer_action = body.action
    row.answer_option = body.option_key if body.action == "answer" else None
    row.answer_text = body.text or None
    row.answered_at = utcnow()
    row.answered_by = user.username
    row.snoozed_until = None
    db.commit()
    shown = media.live(db, "chat", [chat_id, ANSWER_REF + chat_id])
    return _out(row, shown.get(chat_id), ANSWER_REF + chat_id in shown)


@router.post("/{chat_id}/snooze", response_model=ChatOut)
def snooze_chat(chat_id: ChatId, _user: CurrentUser, db: DbSession) -> ChatOut:
    """Hide the ask for a day; it comes back on its own. Nothing goes to the agent."""
    row = _chat(db, chat_id)
    row.snoozed_until = utcnow() + SNOOZE
    db.commit()
    return _out(row, media.live(db, "chat", [chat_id]).get(chat_id))


@router.put("/{chat_id}/answer/media", response_model=media.MediaOut)
async def put_answer_media(
    chat_id: ChatId, request: Request, _user: CurrentUser, db: DbSession
) -> media.MediaOut:
    """A picture or video the owner attaches to the answer (send it before the answer)."""
    if len(ANSWER_REF + chat_id) > 100:
        raise HTTPException(http.HTTP_422_UNPROCESSABLE_CONTENT, "chat id too long")
    payload = await media.read_body(request)
    row = _chat(db, chat_id)
    _open_for_answer(row)
    stored = media.store(db, "chat", ANSWER_REF + chat_id, payload)
    db.commit()
    return media.out_of(stored, f"{PREFIX}/{chat_id}/answer/media")


@router.get("/{chat_id}/answer/media", dependencies=[Depends(require_agent_token)])
def get_answer_media(chat_id: ChatId, db: DbSession) -> Response:
    """The relay fetches the owner's attachment with the agent token."""
    return media.serve(db, "chat", ANSWER_REF + chat_id)


@router.post(
    "/{chat_id}/answer/delivered",
    response_model=ChatOut,
    dependencies=[Depends(require_agent_token)],
)
def mark_delivered(chat_id: ChatId, db: DbSession) -> ChatOut:
    """The relay typed the answer into the chat. Twice is fine."""
    row = _chat(db, chat_id)
    if row.answered_at is None:
        raise HTTPException(http.HTTP_409_CONFLICT, "there is no answer to deliver")
    if row.delivered_at is None:
        row.delivered_at = utcnow()
        db.commit()
    return _out(row, media.live(db, "chat", [chat_id]).get(chat_id))
