"""A tiny space-scoped module that tests the kit (``homehub.testing``). It is not installed.

Two scoped tables (``notes`` and their ``note_lines``), about ten routes, ``access="all"`` and
``spaces="shared"``. ``app.state.fake_bug`` plants one bug; the planted code lives in
``leaks.py``. ``entry_point(bug)`` stands in for an installed entry point and sets the switch
before ``register`` runs (one bug adds a route, so it must be known at registration).
"""

from collections.abc import Callable
from importlib.metadata import EntryPoint
from pathlib import Path
from typing import Annotated, Any, cast

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import Boolean, ForeignKey, Integer, LargeBinary, String, delete, func, or_, select
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from homehub.core import spaces
from homehub.core.agent import require_agent
from homehub.core.deps import CurrentUser, DbSession
from homehub.core.scope import (
    Scope,
    SpaceScope,
    SpaceScoped,
    bind_space,
    personal_scope,
    space_scope,
)
from homehub.modules import ModuleContext, ModuleSpec
from tests.fake_scoped_module import leaks

NAME = "fakescoped"
PREFIX = "/api/fakescoped"
MIGRATIONS = Path(__file__).parent / "migrations" / "versions"
BUGS = (
    "unscoped_list",
    "count_all",
    "get_by_id",
    "bulk_delete",
    "foreign_parent",
    "new_route",
    "viewer_write",
    # One bug for each shared-space step that the bugs above leave uncovered.
    "ignores_header",  # step 2: the count route reads the private space whatever the header
    "private_leak",  # step 3: without the header the list shows every space the person is in
    "cached_member",  # step 5: the list route caches "is a member" and misses the removal
)


class FakeBase(DeclarativeBase):
    pass


class Note(SpaceScoped, FakeBase):
    __tablename__ = "fakescoped_notes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(200))
    done: Mapped[bool] = mapped_column(Boolean, default=False)


class NoteLine(SpaceScoped, FakeBase):
    __tablename__ = "fakescoped_note_lines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    note_id: Mapped[int] = mapped_column(ForeignKey("fakescoped_notes.id", ondelete="CASCADE"))
    text: Mapped[str] = mapped_column(String(200))
    blob: Mapped[bytes | None] = mapped_column(LargeBinary, default=None)


class NoteIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)


class NotePatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    done: bool | None = None


class LineIn(BaseModel):
    note_id: int
    text: str = Field(min_length=1, max_length=200)


def bug(request: Request) -> str:
    value: str = getattr(request.app.state, "fake_bug", "")
    return value


def note_out(note: Note) -> dict[str, Any]:
    return {"id": note.id, "title": note.title, "done": note.done}


def line_out(line: NoteLine) -> dict[str, Any]:
    return {"id": line.id, "note_id": line.note_id, "text": line.text}


def _not_found() -> HTTPException:
    return HTTPException(404, "not_found")


def write_scope(
    request: Request,
    db: DbSession,
    user: CurrentUser,
    x_hub_space: Annotated[str | None, Header()] = None,
) -> Scope:
    """``space_scope``, except under ``viewer_write``: a shared space is writable for any member."""
    if bug(request) != "viewer_write" or x_hub_space is None:
        return space_scope(request, db, user, x_hub_space)
    space_id = int(x_hub_space)
    member = spaces.membership(db, space_id, user.id)
    if member is None or member.status != "active":
        raise HTTPException(404, "space_not_found")
    bind_space(db, space_id, user_id=user.id, can_write=True)  # the bug: role ignored
    return Scope(user, space_id, "shared", member.role, True, db)


WriteScope = Annotated[Scope, Depends(write_scope)]


def count_scope(
    request: Request,
    db: DbSession,
    user: CurrentUser,
    x_hub_space: Annotated[str | None, Header()] = None,
) -> Scope:
    """``space_scope``, except under ``ignores_header``: always the private space."""
    if bug(request) == "ignores_header":
        return personal_scope(request, db, user)
    return space_scope(request, db, user, x_hub_space)


def list_scope(
    request: Request,
    db: DbSession,
    user: CurrentUser,
    x_hub_space: Annotated[str | None, Header()] = None,
) -> Scope:
    """``space_scope``, except under ``cached_member``: a member once is a member for ever."""
    if bug(request) != "cached_member" or x_hub_space is None:
        return space_scope(request, db, user, x_hub_space)
    cache: set[tuple[int, str]] = request.app.state.__dict__.setdefault("member_cache", set())
    if (user.id, x_hub_space) in cache:
        space_id = int(x_hub_space)
        bind_space(db, space_id, user_id=user.id, can_write=False)
        return Scope(user, space_id, "shared", "viewer", False, db)
    scope = space_scope(request, db, user, x_hub_space)
    cache.add((user.id, x_hub_space))
    return scope


def _router(planted: str) -> APIRouter:
    router = APIRouter(prefix=PREFIX)

    @router.get("/notes")
    def list_notes(
        request: Request, scope: Annotated[Scope, Depends(list_scope)], db: DbSession
    ) -> list[dict[str, Any]]:
        if bug(request) == "unscoped_list":
            return leaks.all_notes(request.app.state.session_factory)
        if bug(request) == "private_leak" and scope.kind == "personal":
            return leaks.notes_of_all_my_spaces(request.app.state.session_factory, scope.user.id)
        return [note_out(n) for n in db.scalars(select(Note).order_by(Note.id))]

    @router.get("/notes/{note_id}")
    def get_note(
        note_id: int, request: Request, scope: SpaceScope, db: DbSession
    ) -> dict[str, Any]:
        if bug(request) == "get_by_id":
            found = leaks.any_note(request.app.state.session_factory, note_id)
        else:
            note = db.get(Note, note_id)
            found = None if note is None else note_out(note)
        if found is None:
            raise _not_found()
        return found

    @router.post("/notes", status_code=201)
    def create_note(body: NoteIn, scope: SpaceScope, db: DbSession) -> dict[str, Any]:
        note = Note(title=body.title, done=False)
        db.add(note)
        db.commit()
        return note_out(note)

    @router.patch("/notes/{note_id}")
    def patch_note(
        note_id: int, body: NotePatch, scope: WriteScope, db: DbSession
    ) -> dict[str, Any]:
        note = db.get(Note, note_id)
        if note is None:
            raise _not_found()
        if body.title is not None:
            note.title = body.title
        if body.done is not None:
            note.done = body.done
        db.commit()
        return note_out(note)

    @router.delete("/notes/{note_id}", status_code=204)
    def delete_note(note_id: int, scope: SpaceScope, db: DbSession) -> None:
        note = db.get(Note, note_id)
        if note is None:
            raise _not_found()
        db.delete(note)
        db.commit()

    @router.post("/notes/delete-done")
    def delete_done(request: Request, scope: SpaceScope, db: DbSession) -> dict[str, bool]:
        if bug(request) == "bulk_delete":
            leaks.delete_done_everywhere(request.app.state.session_factory)
        else:
            db.execute(delete(Note).where(Note.done.is_(True)))
            db.commit()
        return {"ok": True}

    @router.get("/count")
    def count(
        request: Request, scope: Annotated[Scope, Depends(count_scope)], db: DbSession
    ) -> dict[str, int]:
        if bug(request) == "count_all":
            return {"notes": leaks.count_everything(db)}
        return {"notes": db.scalar(select(func.count()).select_from(Note)) or 0}

    @router.get("/search")
    def search(q: str, scope: SpaceScope, db: DbSession) -> list[dict[str, Any]]:
        in_lines = select(NoteLine.note_id).where(NoteLine.text.contains(q))
        found = db.scalars(
            select(Note).where(or_(Note.title.contains(q), Note.id.in_(in_lines))).order_by(Note.id)
        )
        return [note_out(n) for n in found]

    @router.post("/lines", status_code=201)
    def create_line(
        body: LineIn, request: Request, scope: SpaceScope, db: DbSession
    ) -> dict[str, Any]:
        if bug(request) != "foreign_parent" and db.get(Note, body.note_id) is None:
            raise _not_found()
        line = NoteLine(note_id=body.note_id, text=body.text, blob=body.text.encode())
        db.add(line)
        db.commit()
        return line_out(line)

    @router.get("/notes/{note_id}/lines")
    def list_lines(note_id: int, scope: SpaceScope, db: DbSession) -> list[dict[str, Any]]:
        if db.get(Note, note_id) is None:
            raise _not_found()
        lines = db.scalars(
            select(NoteLine).where(NoteLine.note_id == note_id).order_by(NoteLine.id)
        )
        return [line_out(line) for line in lines]

    @router.delete("/lines/{line_id}", status_code=204)
    def delete_line(line_id: int, scope: SpaceScope, db: DbSession) -> None:
        line = db.get(NoteLine, line_id)
        if line is None:
            raise _not_found()
        db.delete(line)
        db.commit()

    @router.get("/agent/summary", dependencies=[Depends(require_agent)])
    def agent_summary() -> dict[str, str]:
        """Agent token only (exempt from the walk; tested on its own)."""
        return {"status": "ok"}

    if planted == "new_route":

        @router.post("/notes/{note_id}/archive")
        def archive(note_id: int, scope: SpaceScope) -> dict[str, bool]:
            return {"ok": True}

    return router


def register(app: FastAPI, ctx: ModuleContext) -> Path:
    ctx.declare(ModuleSpec(access="all", spaces="shared"))
    app.include_router(_router(getattr(app.state, "fake_bug", "")))
    return MIGRATIONS


class _Entry:
    """Enough of an ``EntryPoint`` for ``load_modules``: a name and ``load()``."""

    def __init__(self, planted: str) -> None:
        if planted and planted not in BUGS:
            raise ValueError(f"unknown bug {planted!r}")
        self.name = NAME
        self.planted = planted

    def load(self) -> Callable[[FastAPI, ModuleContext], Path]:
        def plant(app: FastAPI, ctx: ModuleContext) -> Path:
            app.state.fake_bug = self.planted
            return register(app, ctx)

        return plant


def entry_point(planted: str = "") -> EntryPoint:
    return cast(EntryPoint, _Entry(planted))
