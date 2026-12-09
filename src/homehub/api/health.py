"""Unauthenticated liveness and database check. Returns no configuration or secrets."""

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import text

from homehub import __version__
from homehub.core.deps import DbSession

router = APIRouter(prefix="/api", tags=["health"])


@router.get("/health")
def health(db: DbSession) -> dict[str, str]:
    try:
        db.execute(text("SELECT 1"))
    except Exception:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "unavailable") from None
    return {"status": "ok", "version": __version__}
