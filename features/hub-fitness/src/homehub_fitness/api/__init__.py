"""The fitness router, mounted at ``/api/fitness``. Every route needs the core login, except
``GET /api/fitness/agent/bot``, ``/agent/media`` and ``/agent/outbound`` (``agent_router``: a
bearer ``HUB_AGENT_TOKEN``)."""

from fastapi import APIRouter, Depends
from homehub.core.deps import current_user

from homehub_fitness.api import (
    catalog,
    devices,
    export,
    group,
    media,
    notify,
    plans,
    prices,
    profile,
    progress,
    shopping,
    today,
)
from homehub_fitness.api import workouts as workouts_api
from homehub_fitness.api.group import agent_router

router = APIRouter(prefix="/api/fitness", tags=["fitness"], dependencies=[Depends(current_user)])
for sub in (
    profile,
    today,
    catalog,
    plans,
    shopping,
    prices,
    workouts_api,
    progress,
    export,
    group,
    media,
    notify,
    devices,
):
    router.include_router(sub.router)

__all__ = ["agent_router", "router"]
