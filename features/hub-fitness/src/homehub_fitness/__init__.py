"""Fitness module for Home Hub: meal plans, shopping lists, workouts and progress.

The engine, the services and the web API are deterministic and offline: catalogs ship in the
package, no network, no LLM. Only the Telegram bot (``bot/``, its own process) talks to the
network. The core finds the module through the ``homehub.modules`` entry point (``fitness``)
and calls :func:`register`.
"""

from functools import partial
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from homehub.modules import ModuleContext, ModuleSpec

from homehub_fitness.catalog.loader import load_catalog

__version__ = "0.1.0"

MIGRATIONS = Path(__file__).parent / "migrations" / "versions"


def register(app: FastAPI, ctx: ModuleContext) -> Path:
    """Load and validate the catalog, mount ``/api/fitness``, return the migrations folder.

    A broken catalog raises here, so the core logs it and skips the module. Tests may set
    ``app.state.fitness_clock`` (a ``() -> date``) before the app starts. Every person may open
    it; each has their own data (the member model, no spaces); ``purge_user`` deletes one
    person's data for the core.
    """
    from homehub_fitness.api import agent_router, router
    from homehub_fitness.config import FitnessConfig, local_today
    from homehub_fitness.runtime import Runtime
    from homehub_fitness.services import account
    from homehub_fitness.services.common import FitnessError

    config = FitnessConfig.from_env()
    runtime = Runtime(config, load_catalog(config.catalog_dir), ctx.session_factory)
    app.state.fitness_runtime = runtime
    app.state.fitness_config = config
    app.state.fitness_catalog = runtime.catalog
    ctx.declare(
        ModuleSpec(
            access="all",
            spaces="personal",
            purge_user=partial(account.purge_user, runtime=runtime),
            purge_space=account.purge_space,
        )
    )
    if not hasattr(app.state, "fitness_clock"):
        app.state.fitness_clock = lambda: local_today(config.tz)
    app.add_exception_handler(FitnessError, _fitness_error)
    app.include_router(router)
    app.include_router(agent_router)
    return MIGRATIONS


async def _fitness_error(request: Request, exc: Exception) -> JSONResponse:
    """A service's domain error as the body routes always answered."""
    from homehub_fitness.services.common import FitnessError

    if not isinstance(exc, FitnessError):  # pragma: no cover - registered for FitnessError only
        raise exc
    body = {"detail": {"code": exc.code, "message": exc.message}}
    return JSONResponse(body, status_code=exc.status)
