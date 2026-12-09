"""Source health: the last run of every known source (CLI table and ``/api/trading/sources``)."""

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from homehub_trading.config import TradingConfig
from homehub_trading.models import FetchRun
from homehub_trading.schemas import SourceOut
from homehub_trading.sources import all_sources
from homehub_trading.spider import last_run


def aware(value: datetime | None) -> datetime | None:
    return value.replace(tzinfo=UTC) if value is not None else None


def source_health(db: Session, config: TradingConfig) -> list[SourceOut]:
    out: list[SourceOut] = []
    for s in all_sources(config):
        run = last_run(db, s.name)
        last_ok = db.scalar(
            select(FetchRun.started_at)
            .where(FetchRun.source == s.name, FetchRun.ok.is_(True))
            .order_by(FetchRun.started_at.desc())
            .limit(1)
        )
        out.append(
            SourceOut(
                name=s.name,
                kind=s.kind,
                enabled=config.is_enabled(s.name),
                min_interval_seconds=int(s.min_interval.total_seconds()),
                last_started_at=aware(run.started_at) if run else None,
                last_finished_at=aware(run.finished_at) if run else None,
                ok=run.ok if run else None,
                items_new=run.items_new if run else None,
                items_updated=run.items_updated if run else None,
                error=run.error if run else None,
                last_ok_at=aware(last_ok),
            )
        )
    return out
