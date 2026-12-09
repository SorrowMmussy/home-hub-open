"""Home Hub widget ``hello``: each person keeps a short list of notes. The starter widget.

The Hub calls ``register`` once at start-up (it finds it through the entry point in
pyproject.toml). Here the widget says who may open it, mounts its routes and hands back its
migrations.
"""

from pathlib import Path

from fastapi import FastAPI
from homehub.modules import ModuleContext, ModuleSpec
from sqlalchemy import delete
from sqlalchemy.orm import Session

from homehub_hello.models import Note
from homehub_hello.router import router

MIGRATIONS = Path(__file__).parent / "migrations" / "versions"


def purge_space(db: Session, space_id: int) -> None:
    """Delete every row of one space, for ``homehub purge-user`` and ``homehub purge``.

    The core calls it on an unscoped session. A widget that keeps data in spaces must have it, or
    the Hub refuses every purge. (Data keyed by the user id instead goes in ``purge_user``.)
    """
    db.execute(
        delete(Note).where(Note.space_id == space_id).execution_options(synchronize_session=False)
    )


def register(app: FastAPI, ctx: ModuleContext) -> Path:
    """Declare the rules, mount the routes, return the folder with the Alembic migrations."""
    ctx.declare(
        ModuleSpec(
            access="all",  # every person may open it; "grant": only the owner and people given it
            spaces="personal",  # every person has their own notes; nobody else sees them
            purge_space=purge_space,
        )
    )
    app.include_router(router)
    return MIGRATIONS
