"""Application factory."""

import logging
from collections.abc import AsyncIterator, Iterable, Sequence
from contextlib import asynccontextmanager
from importlib.metadata import EntryPoint
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from homehub import __version__
from homehub.api import auth, health, home, household, spaces
from homehub.core.config import Settings, get_settings
from homehub.core.db import make_engine, make_session_factory
from homehub.core.gate import ModuleGate
from homehub.core.invites import redact_link_tokens
from homehub.core.origin import OriginCheck
from homehub.core.ratelimit import RateLimiter
from homehub.core.scope import ScopeError
from homehub.core.spaces import SpaceError
from homehub.modules import LoadedModule, ModuleContext, load_modules
from homehub.web import mount_web

log = logging.getLogger(__name__)


class RedactLinkTokens(logging.Filter):
    """Keeps join and reset tokens out of the access log (uvicorn logs every path)."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple):
            record.args = tuple(
                redact_link_tokens(a) if isinstance(a, str) else a for a in record.args
            )
        if isinstance(record.msg, str):
            record.msg = redact_link_tokens(record.msg)
        return True


def validation_detail(errors: Sequence[Any]) -> list[dict[str, object]]:
    """``type``, ``loc`` and ``msg`` of each error. The ``input`` (and ``ctx``, ``url``) are left
    out: echoing a body back leaks it, and a NaN or Infinity in it cannot be written as JSON."""
    return [
        {
            "type": str(e.get("type", "")),
            "loc": [p if isinstance(p, int) else str(p) for p in e.get("loc", ())],
            "msg": str(e.get("msg", "")),
        }
        for e in errors
    ]


def _redact_access_log() -> None:
    access = logging.getLogger("uvicorn.access")
    if not any(isinstance(f, RedactLinkTokens) for f in access.filters):
        access.addFilter(RedactLinkTokens())


def create_app(
    settings: Settings | None = None, eps: Iterable[EntryPoint] | None = None
) -> FastAPI:
    settings = settings or get_settings()
    engine = make_engine(settings)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        yield
        engine.dispose()

    app = FastAPI(
        title="Home Hub",
        version=__version__,
        lifespan=lifespan,
        # Without this URL FastAPI also leaves out /docs and /redoc.
        openapi_url="/openapi.json" if settings.api_docs else None,
    )
    app.state.settings = settings
    app.state.session_factory = make_session_factory(engine)
    app.state.login_limiter = RateLimiter(
        settings.login_rate_limit, settings.login_rate_window_seconds
    )

    @app.exception_handler(ScopeError)
    async def _scope_error(request: Request, exc: ScopeError) -> JSONResponse:
        # A guard refusal is a bug in the caller. Log the type and route only, never the data.
        route = request.scope.get("route")
        log.error("%s on %s", type(exc).__name__, getattr(route, "path", "?"))
        return JSONResponse({"detail": "internal"}, status_code=500)

    @app.exception_handler(RequestValidationError)
    async def _invalid(_request: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            {"detail": validation_detail(exc.errors())},
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        )

    @app.exception_handler(SpaceError)
    async def _space_error(_request: Request, exc: SpaceError) -> JSONResponse:
        return JSONResponse({"detail": exc.code}, status_code=exc.status)

    _redact_access_log()
    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(home.router)
    app.include_router(household.router)
    app.include_router(spaces.router)

    ctx = ModuleContext(settings, engine, app.state.session_factory)
    modules: list[LoadedModule] = load_modules(app, ctx, eps)
    app.state.modules = modules
    app.add_middleware(ModuleGate)
    # Added last, so it runs first: a cross-site write is refused before the gate reads a cookie.
    app.add_middleware(OriginCheck, allowed=settings.allowed_origins)
    # The SPA is the router fallback (runs only when no route matched).
    mount_web(app, settings.web_dist)
    log.info("settings: %s", settings.safe_summary())
    return app


def create_app_from_env() -> FastAPI:
    """Uvicorn factory entry point: ``uvicorn --factory homehub.app:create_app_from_env``."""
    return create_app()
