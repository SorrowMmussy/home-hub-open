"""Home Hub module ``tasks``: the agent task list and project roadmaps."""

from pathlib import Path

from fastapi import FastAPI
from homehub.modules import ModuleContext, ModuleSpec

from homehub_tasks.chats import router as chats_router
from homehub_tasks.roadmaps.router import router as roadmaps_router
from homehub_tasks.router import router

MIGRATIONS = Path(__file__).parent / "migrations" / "versions"


def register(app: FastAPI, ctx: ModuleContext) -> Path:
    """Mount the routes and return the directory with this module's Alembic migrations.

    The owner's working tools: one data set, closed to other people unless the owner ticks them.
    """
    ctx.declare(ModuleSpec(access="grant", spaces="none"))
    app.include_router(chats_router)
    app.include_router(roadmaps_router)
    app.include_router(router)
    return MIGRATIONS
