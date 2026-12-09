"""What the fitness logic needs to run, without a web app: config, catalog, database sessions.

The web module (``register``), the command line and the bot build one :class:`Runtime` and turn
it into a service :class:`~homehub_fitness.services.common.Ctx` per request, command or update.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from typing import TYPE_CHECKING

from sqlalchemy.orm import Session, sessionmaker

from homehub_fitness.catalog.loader import load_catalog
from homehub_fitness.catalog.model import Catalog
from homehub_fitness.config import FitnessConfig, local_today
from homehub_fitness.models import utcnow
from homehub_fitness.services.common import Ctx

if TYPE_CHECKING:
    from homehub.core.config import Settings


@dataclass(frozen=True)
class Runtime:
    config: FitnessConfig
    catalog: Catalog
    session_factory: sessionmaker[Session]

    @classmethod
    def from_env(cls, settings: "Settings | None" = None) -> "Runtime":
        """Module settings from ``HUB_FITNESS_*``, the database from the core settings."""
        from homehub.core.config import Settings
        from homehub.core.db import make_engine, make_session_factory

        config = FitnessConfig.from_env()
        catalog = load_catalog(config.catalog_dir)
        engine = make_engine(settings if settings is not None else Settings())
        return cls(config, catalog, make_session_factory(engine))

    def ctx_for(
        self,
        db: Session,
        member_id: int,
        today: date | None = None,
        now: Callable[[], datetime] = utcnow,
    ) -> Ctx:
        """A service context for one member; ``today`` defaults to the local date in the
        configured time zone (``HUB_FITNESS_TZ``)."""
        day = today if today is not None else local_today(self.config.tz)
        return Ctx(db, member_id, self.catalog, day, self.config, now)

    def dispose(self) -> None:
        """Close the database connections (command line, tests)."""
        bind = self.session_factory.kw.get("bind")
        if bind is not None:
            bind.dispose()
