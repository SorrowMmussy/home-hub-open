"""Home Hub module ``morning``: today's one thing, an optional evening check and a done-list.

Every person has their own settings, days, items and insights; morning data is never shared.
"""

from pathlib import Path

from fastapi import FastAPI
from homehub.modules import ModuleContext, ModuleSpec
from sqlalchemy import delete
from sqlalchemy.orm import Session

from homehub_morning.models import Day, Item, Mit, MorningSettings
from homehub_morning.router import agent_router, router

MIGRATIONS = Path(__file__).parent / "migrations" / "versions"


def purge_space(db: Session, space_id: int) -> None:
    """Delete every morning row of one space. The core calls it on an unscoped session."""
    for model in (Mit, Item, Day, MorningSettings):
        db.execute(
            delete(model)
            .where(model.space_id == space_id)
            .execution_options(synchronize_session=False)
        )


def register(app: FastAPI, ctx: ModuleContext) -> Path:
    """Mount the routes and return the directory with this module's Alembic migrations."""
    ctx.declare(ModuleSpec(access="all", spaces="personal", purge_space=purge_space))
    app.include_router(router)
    app.include_router(agent_router)
    return MIGRATIONS
