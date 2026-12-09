"""Home Hub module ``gifts``: each person's private gift planner."""

from pathlib import Path

from fastapi import FastAPI
from homehub.modules import ModuleContext, ModuleSpec
from sqlalchemy.orm import Session

from homehub_gifts import config, rules, service
from homehub_gifts.router import router

MIGRATIONS = Path(__file__).parent / "migrations" / "versions"


def register(app: FastAPI, ctx: ModuleContext) -> Path:
    """Mount the routes and return the directory with this module's Alembic migrations.

    Open to every person; each giver's calendars are private to them (``owner_user_id``, guarded
    by ``service.owned_calendar``). No row is keyed by a space, so ``purge_space`` has nothing to
    delete.
    """
    rules.check_environment()

    def purge_user(db: Session, user_id: int) -> None:
        service.purge_user(db, user_id, config.data_dir(ctx.settings))

    ctx.declare(
        ModuleSpec(
            access="all",
            spaces="personal",
            purge_space=_nothing_in_spaces,
            purge_user=purge_user,
        )
    )
    app.include_router(router)
    return MIGRATIONS


def _nothing_in_spaces(db: Session, space_id: int) -> None:
    """No gifts row has a ``space_id``; a giver's rows go with ``purge_user``."""
    del db, space_id
