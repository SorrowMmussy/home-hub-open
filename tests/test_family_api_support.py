"""Helpers for the ``test_family_api_*`` files: a Hub with people, logged-in clients, fake modules.

Own helpers on purpose, not ``homehub.testing``. No tests in this file.
"""

from collections.abc import Callable
from importlib.metadata import EntryPoint
from pathlib import Path
from typing import Any

from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import delete, select
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from homehub import migrate
from homehub.app import create_app
from homehub.core import spaces
from homehub.core.config import Settings
from homehub.core.db import make_engine
from homehub.core.models import AuditEvent, User
from homehub.core.scope import PersonalScope, SpaceScoped
from homehub.core.security import hash_password
from homehub.modules import ModuleContext, ModuleSpec

PASSWORD = "correct horse battery"
NEW_PASSWORD = "a brand new long password"
HASH = hash_password(PASSWORD)
GROUP = "homehub.modules"


# --- fake modules -----------------------------------------------------------------------------


class FakeBase(DeclarativeBase):
    pass


class FakeNote(SpaceScoped, FakeBase):
    """A per-person table of a fake module (``spaces="shared"``)."""

    __tablename__ = "famtest_notes"

    id: Mapped[int] = mapped_column(primary_key=True)
    text: Mapped[str]
    user_id: Mapped[int | None] = mapped_column(default=None)


def purge_notes_space(db: Session, space_id: int) -> None:
    db.execute(delete(FakeNote).where(FakeNote.space_id == space_id))


def purge_notes_user(db: Session, user_id: int) -> None:
    db.execute(delete(FakeNote).where(FakeNote.user_id == user_id))


def _ping_router(prefix: str) -> APIRouter:
    router = APIRouter(prefix=prefix)

    @router.get("/ping")
    def ping() -> dict[str, str]:
        return {"pong": prefix}

    return router


def _module(prefix: str, spec: ModuleSpec | None) -> Callable[[FastAPI, ModuleContext], None]:
    def register(app: FastAPI, ctx: ModuleContext) -> None:
        if spec is not None:
            ctx.declare(spec)
        app.include_router(_ping_router(prefix))

    return register


register_grant = _module("/api/famgrant", ModuleSpec(access="grant"))
register_sealed = _module("/api/famsealed", ModuleSpec(access="grant", grantable=False))
register_open = _module("/api/famopen", ModuleSpec(access="all", spaces="shared"))
register_silent = _module("/api/famsilent", None)
register_hookless = _module("/api/famhookless", ModuleSpec(access="all", spaces="personal"))
NOTES_SPEC = ModuleSpec(
    access="all",
    spaces="shared",
    purge_space=purge_notes_space,
    purge_user=purge_notes_user,
)


def register_notes(app: FastAPI, ctx: ModuleContext) -> None:
    ctx.declare(NOTES_SPEC)
    router = APIRouter(prefix="/api/famnotes")

    @router.get("/count")
    def count(scope: PersonalScope) -> dict[str, int]:
        return {"n": len(scope.db.scalars(select(FakeNote)).all())}

    app.include_router(router)


def ep(name: str, func: str) -> EntryPoint:
    return EntryPoint(name, f"tests.test_family_api_support:{func}", GROUP)


STANDARD_EPS = [
    ep("famgrant", "register_grant"),
    ep("famopen", "register_open"),
    ep("famsealed", "register_sealed"),
    ep("famsilent", "register_silent"),
]


# --- the Hub ----------------------------------------------------------------------------------


def make_settings(tmp_path: Path, **overrides: object) -> Settings:
    values: dict[str, object] = {
        "database_url": SecretStr(f"sqlite:///{tmp_path / 'family.db'}"),
        "cookie_secure": False,
        "login_rate_limit": 10_000,
    }
    return Settings(_env_file=None, **(values | overrides))  # type: ignore[arg-type]


class Hub:
    """One app on a fresh database with an owner ``kira``; clients log in as anyone."""

    def __init__(
        self, tmp_path: Path, eps: list[EntryPoint] | None = None, **overrides: object
    ) -> None:
        self.settings = make_settings(tmp_path, **overrides)
        engine = make_engine(self.settings)
        migrate.upgrade(engine)
        FakeBase.metadata.create_all(engine)
        engine.dispose()
        self.app = create_app(self.settings, eps=eps or [])
        self.factory: sessionmaker[Session] = self.app.state.session_factory
        self.owner_id = self.add_user("kira", role="owner", display_name="Kira Moon")

    def add_user(
        self,
        username: str,
        *,
        role: str = "adult",
        active: bool = True,
        display_name: str | None = None,
    ) -> int:
        with self.factory() as db:
            user = User(
                username=username,
                password_hash=HASH,
                role=role,
                is_active=active,
                display_name=display_name,
            )
            db.add(user)
            db.commit()
            spaces.ensure_personal_space(db, user)
            return user.id

    def anon(self) -> TestClient:
        return TestClient(self.app)

    def login(self, username: str, password: str = PASSWORD) -> TestClient:
        client = TestClient(self.app)
        r = client.post("/api/auth/login", json={"username": username, "password": password})
        assert r.status_code == 200, r.text
        return client

    def user(self, username: str) -> User:
        with self.factory() as db:
            user = db.scalar(select(User).where(User.username == username))
            assert user is not None
            return user

    def audit(self) -> list[AuditEvent]:
        with self.factory() as db:
            return list(db.scalars(select(AuditEvent).order_by(AuditEvent.id)))

    def actions(self) -> list[str]:
        return [a.action for a in self.audit()]

    def last_audit_id(self) -> int:
        lines = self.audit()
        return lines[-1].id if lines else 0

    def actions_since(self, mark: int) -> list[str]:
        return [a.action for a in self.audit() if a.id > mark]


def detail(response: Any) -> object:
    return response.json().get("detail")
