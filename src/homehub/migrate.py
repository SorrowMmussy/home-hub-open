"""Run Alembic migrations: the core branch first, then one branch per module."""

import os
from collections.abc import Mapping
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import Engine

CORE_MIGRATIONS = Path(__file__).parent / "migrations"


def make_config(engine: Engine, module_locations: Mapping[str, Path]) -> Config:
    """Alembic config whose version locations are the core's plus every module's."""
    locations = [CORE_MIGRATIONS / "versions", *module_locations.values()]
    config = Config()
    config.set_main_option("script_location", str(CORE_MIGRATIONS))
    config.set_main_option("path_separator", "os")
    config.set_main_option(
        "version_locations", os.pathsep.join(str(p) for p in locations).replace("%", "%%")
    )
    config.attributes["engine"] = engine
    return config


def upgrade(engine: Engine, module_locations: Mapping[str, Path] | None = None) -> None:
    """Upgrade ``core`` and then each module branch (branch label = module name)."""
    modules = dict(module_locations or {})
    config = make_config(engine, modules)
    command.upgrade(config, "core@head")
    for name in modules:
        command.upgrade(config, f"{name}@head")


def downgrade(engine: Engine, module_locations: Mapping[str, Path] | None, target: str) -> None:
    """Downgrade to ``target``, for example ``budget@budget0006`` or ``core@core0002``."""
    command.downgrade(make_config(engine, dict(module_locations or {})), target)
