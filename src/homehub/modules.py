"""Module discovery through the ``homehub.modules`` entry point group.

A module exposes ``register(app, ctx)``. It mounts its router on ``app`` and returns the
directory with its Alembic migrations (or ``None`` if it has no tables). The entry point
name is the module name; it is also the Alembic branch label of the module's migrations.

A module says who may open it and where its data lives with ``ctx.declare(ModuleSpec(...))``.
A module that declares nothing is ``grant`` + ``none``: only the owner may open it.
"""

import dataclasses
import logging
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from importlib.metadata import EntryPoint, entry_points
from pathlib import Path
from typing import Literal

from fastapi import FastAPI
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker
from starlette.routing import BaseRoute

from homehub.core.config import Settings

GROUP = "homehub.modules"
log = logging.getLogger(__name__)


@dataclass(frozen=True)
class ModuleSpec:
    """What a module declares at ``register()``."""

    # "all": every active person may open it; "grant": the owner and people given a grant.
    access: Literal["all", "grant"] = "grant"
    # "none": one data set; "personal": per person; "shared": per person and shared spaces.
    spaces: Literal["none", "personal", "shared"] = "none"
    grantable: bool = True  # False: the owner cannot open it to another person
    purge_space: Callable[[Session, int], None] | None = (
        None  # delete every row of this space (unscoped session)
    )
    purge_user: Callable[[Session, int], None] | None = (
        None  # delete what is keyed by the core user id
    )


@dataclass(frozen=True)
class ModuleContext:
    """What the core hands to a module. Modules should not reach for anything else."""

    settings: Settings
    engine: Engine
    session_factory: sessionmaker[Session]
    name: str = ""
    specs: dict[str, ModuleSpec] = field(default_factory=dict)

    def declare(self, spec: ModuleSpec) -> None:
        """Record this module's access and spaces (call once in ``register``)."""
        self.specs[self.name] = spec


@dataclass(frozen=True)
class LoadedModule:
    name: str
    migrations: Path | None
    spec: ModuleSpec = ModuleSpec()
    routes: tuple[BaseRoute, ...] = ()


def load_modules(
    app: FastAPI,
    ctx: ModuleContext,
    eps: Iterable[EntryPoint] | None = None,
) -> list[LoadedModule]:
    """Register every enabled module. A module that fails to load is logged and skipped,
    and the routes it added before failing are removed."""
    found = entry_points(group=GROUP) if eps is None else eps
    disabled = set(ctx.settings.modules_disabled)
    loaded: list[LoadedModule] = []
    for ep in sorted(found, key=lambda e: e.name):
        if ep.name in disabled:
            log.info("module %s is disabled, skipping", ep.name)
            continue
        before = len(app.router.routes)
        try:
            migrations = ep.load()(app, dataclasses.replace(ctx, name=ep.name))
        except Exception:
            del app.router.routes[before:]
            ctx.specs.pop(ep.name, None)
            log.exception("module %s failed to load, skipping", ep.name)
            continue
        routes = tuple(app.router.routes[before:])
        spec = ctx.specs.get(ep.name, ModuleSpec())
        loaded.append(LoadedModule(ep.name, Path(migrations) if migrations else None, spec, routes))
        log.info("module %s loaded (access=%s, spaces=%s)", ep.name, spec.access, spec.spaces)
    return loaded
