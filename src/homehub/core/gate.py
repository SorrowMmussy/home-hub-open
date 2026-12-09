"""The module gate: who may open which module.

The core records the routes each module added (``LoadedModule.routes``). A request with a login
cookie to a route of a ``grant`` module is answered ``403 module_forbidden`` unless the person is
the owner or holds a grant (and the module allows grants). Modules need no code for this, and a
route added later cannot forget it. A request without a cookie passes on to the route's own
check (agent token, recipient link, bank callback).
"""

import logging
from collections.abc import Sequence

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker
from starlette.concurrency import run_in_threadpool
from starlette.routing import Match
from starlette.types import ASGIApp, Receive, Send
from starlette.types import Scope as Scope_

from homehub.core.config import Settings
from homehub.core.models import ModuleGrant, User
from homehub.core.security import utcnow
from homehub.core.sessions import get_session_user
from homehub.modules import LoadedModule

log = logging.getLogger(__name__)
FORBIDDEN = {"detail": "module_forbidden"}


# Routes FastAPI reaches only when nothing else matched (``router.frontend(...)``). The core adds
# none, so whatever answers there came from a module the gate cannot name: owner only.
UNKNOWN = LoadedModule(name="", migrations=None)
_CACHE_SIZE = 4096


def _route_owners(app: FastAPI) -> dict[int, LoadedModule]:
    modules: list[LoadedModule] = getattr(app.state, "modules", [])
    cached = getattr(app.state, "_gate_route_owners", None)
    if cached is not None and cached[0] is modules:
        owners: dict[int, LoadedModule] = cached[1]
        return owners
    owners = {id(route): module for module in modules for route in module.routes}
    app.state._gate_route_owners = (modules, owners)
    return owners


def _probe(scope: Scope_) -> Scope_:
    """A copy of the scope: matching must not leave anything in the live request."""
    return {k: dict(v) if isinstance(v, dict) else v for k, v in scope.items()}


def _match(app: FastAPI, scope: Scope_) -> LoadedModule | None:
    owners = _route_owners(app)
    probe = _probe(scope)
    partial = None
    for route in app.router.routes:
        match, _ = route.matches(probe)
        if match == Match.FULL:
            return owners.get(id(route))
        if match == Match.PARTIAL and partial is None:
            partial = route
    if partial is not None:
        return owners.get(id(partial))
    match_low_priority = getattr(app.router, "_match_low_priority", None)
    if match_low_priority is not None and match_low_priority(_probe(scope))[0] != Match.NONE:
        return UNKNOWN
    return None


def _cache_key(app: FastAPI, scope: Scope_) -> tuple[object, ...]:
    host = next((v for k, v in scope.get("headers") or () if k == b"host"), b"")
    return (
        len(app.router.routes),
        id(getattr(app.state, "modules", None)),
        scope["type"],
        scope.get("method"),
        scope.get("root_path", ""),
        scope["path"],
        host,
    )


def module_of(app: FastAPI, scope: Scope_) -> LoadedModule | None:
    """The module owning the route this request reaches; None for core routes.

    Same order as the router: the first route that matches fully, else the first partial
    match (a known path with another method), else FastAPI's low-priority routes (owner only).
    Answers are cached per method, path and host; the cache resets when routes change.
    """
    cache: dict[tuple[object, ...], LoadedModule | None] | None = getattr(
        app.state, "_gate_cache", None
    )
    if cache is None or len(cache) >= _CACHE_SIZE:
        cache = {}
        app.state._gate_cache = cache
    key = _cache_key(app, scope)
    if key not in cache:
        cache[key] = _match(app, scope)
    return cache[key]


def allowed(db: Session, user: User, module: LoadedModule) -> bool:
    if module.spec.access == "all" or user.role == "owner":
        return True
    if not module.spec.grantable:
        return False
    return db.get(ModuleGrant, (user.id, module.name)) is not None


def allowed_modules(db: Session, user: User, modules: Sequence[LoadedModule]) -> list[LoadedModule]:
    return [m for m in modules if allowed(db, user, m)]


def grant(db: Session, user_id: int, module: str, granted_by: int) -> None:
    """Open a ``grant`` module to a person (idempotent); the caller commits."""
    if db.get(ModuleGrant, (user_id, module)) is None:
        db.add(
            ModuleGrant(user_id=user_id, module=module, granted_by=granted_by, created_at=utcnow())
        )


def granted(db: Session, user_id: int) -> list[str]:
    return list(
        db.scalars(
            select(ModuleGrant.module)
            .where(ModuleGrant.user_id == user_id)
            .order_by(ModuleGrant.module)
        )
    )


def _check(factory: sessionmaker[Session], token: str, module: LoadedModule) -> bool | None:
    """True or False for a known user; None when the cookie names nobody (the route decides)."""
    with factory() as db:
        user = get_session_user(db, token)
        if user is None:
            return None
        return allowed(db, user, module)


class ModuleGate:
    """Pure ASGI middleware (Budget and Status stream request bodies)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope_, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            hub: FastAPI = scope["app"]
            module = module_of(hub, scope)
            if module is not None and module.spec.access != "all":
                settings: Settings = hub.state.settings
                token = Request(scope).cookies.get(settings.cookie_name)
                if token:
                    verdict = await run_in_threadpool(
                        _check, hub.state.session_factory, token, module
                    )
                    if verdict is False:
                        response = JSONResponse(FORBIDDEN, status_code=403)
                        await response(scope, receive, send)
                        return
        await self.app(scope, receive, send)
