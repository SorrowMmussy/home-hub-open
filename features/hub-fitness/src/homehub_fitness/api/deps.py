"""The request context every fitness route uses: session, member, catalog, clock."""

from typing import Annotated

from fastapi import Depends, Request
from homehub.core.deps import CurrentUser, DbSession

from homehub_fitness.models import Profile, utcnow
from homehub_fitness.runtime import Runtime
from homehub_fitness.services import members
from homehub_fitness.services.common import Ctx, require_profile


def get_ctx(request: Request, db: DbSession, user: CurrentUser) -> Ctx:
    """The logged-in Hub user's member (made on first use, ``id = user.id``) as a Ctx."""
    state = request.app.state
    now = getattr(state, "fitness_now", utcnow)
    member = members.for_core_user(db, user.id, now())
    runtime: Runtime = state.fitness_runtime
    return runtime.ctx_for(db, member.id, today=state.fitness_clock(), now=now)


C = Annotated[Ctx, Depends(get_ctx)]


def get_profile_dep(ctx: C) -> Profile:
    return require_profile(ctx)


P = Annotated[Profile, Depends(get_profile_dep)]
