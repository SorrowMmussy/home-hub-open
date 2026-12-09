"""A stand-in module used to test the loader and the gate. It is not installed as a package.

``register`` declares nothing (owner only); the ``register_*`` variants declare a spec, so tests
can switch between them with entry points pointing at different functions.
"""

from pathlib import Path

from fastapi import APIRouter, FastAPI
from pydantic import BaseModel, Field

from homehub.core.deps import CurrentUser, DbSession
from homehub.core.scope import PersonalScope, ScopeError, SpaceScope, space_id_of
from homehub.modules import ModuleContext, ModuleSpec

MIGRATIONS = Path(__file__).parent / "fake_migrations" / "versions"


class Amount(BaseModel):
    amount: float = Field(ge=0)


def _router() -> APIRouter:
    router = APIRouter(prefix="/api/fake")

    @router.get("/ping")
    def ping(user: CurrentUser) -> dict[str, str]:
        return {"pong": user.username}

    @router.post("/echo")
    def echo(user: CurrentUser, body: dict[str, str]) -> dict[str, str]:
        return body

    @router.post("/amount")
    def amount(user: CurrentUser, body: Amount) -> Amount:
        return body

    return router


def register(app: FastAPI, ctx: ModuleContext) -> Path:
    app.include_router(_router())
    return MIGRATIONS


def register_open(app: FastAPI, ctx: ModuleContext) -> Path:
    ctx.declare(ModuleSpec(access="all"))
    return register(app, ctx)


def register_grant(app: FastAPI, ctx: ModuleContext) -> Path:
    ctx.declare(ModuleSpec(access="grant"))
    return register(app, ctx)


def register_sealed(app: FastAPI, ctx: ModuleContext) -> Path:
    ctx.declare(ModuleSpec(access="grant", grantable=False))
    return register(app, ctx)


def register_frontend(app: FastAPI, ctx: ModuleContext) -> None:
    """Static files on FastAPI's low-priority routes (``router.frontend``), no declare."""
    router = APIRouter()
    router.frontend("/fakefront", directory=str(Path(__file__).parent / "fake_front"))
    app.include_router(router)


def broken_register(app: FastAPI, ctx: ModuleContext) -> Path:
    raise RuntimeError("boom")


def half_register(app: FastAPI, ctx: ModuleContext) -> Path:
    """Adds a route, then fails: the loader must take the route away again."""
    router = APIRouter(prefix="/api/half")

    @router.get("/leak")
    def leak() -> dict[str, str]:
        return {"leak": "yes"}

    app.include_router(router)
    raise RuntimeError("boom after a route")


def register_spaces(app: FastAPI, ctx: ModuleContext) -> None:
    """Routes behind ``SpaceScope`` / ``PersonalScope`` (for tests/test_scope_deps.py)."""
    ctx.declare(ModuleSpec(access="all", spaces="shared"))
    router = APIRouter(prefix="/api/spacey")

    def answer(
        scope_space: int, kind: str, role: str, can_write: bool, db: DbSession
    ) -> dict[str, object]:
        return {
            "space_id": scope_space,
            "kind": kind,
            "role": role,
            "can_write": can_write,
            "bound": space_id_of(db),
        }

    @router.get("/where")
    def where(scope: SpaceScope, db: DbSession) -> dict[str, object]:
        return answer(scope.space_id, scope.kind, scope.role, scope.can_write, db)

    @router.post("/where")
    def write_where(scope: SpaceScope, db: DbSession) -> dict[str, object]:
        return answer(scope.space_id, scope.kind, scope.role, scope.can_write, db)

    @router.get("/personal")
    def personal(scope: PersonalScope, db: DbSession) -> dict[str, object]:
        return answer(scope.space_id, scope.kind, scope.role, scope.can_write, db)

    @router.get("/broken")
    def broken(scope: SpaceScope) -> None:
        raise ScopeError("secret-row-content-must-not-be-logged")

    app.include_router(router)
