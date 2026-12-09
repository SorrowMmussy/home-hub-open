"""Glue: build the polite client and the enabled sources, then run them.

Real runs (not dry runs) are recorded step by step in ``trading_crawl_events`` for the live
crawl view; see :mod:`homehub_trading.crawl_log`.
"""

from collections.abc import Sequence

from sqlalchemy.orm import Session, sessionmaker

from homehub_trading.config import TradingConfig
from homehub_trading.crawl_log import CrawlRecorder
from homehub_trading.http import MemoryCache, PoliteClient
from homehub_trading.sources import HOST_INTERVALS, Source, all_sources, enabled_sources
from homehub_trading.spider import SourceReport, run_sources


def make_client(config: TradingConfig) -> PoliteClient:
    return PoliteClient(
        MemoryCache(),  # replaced per source by the spider
        host_interval=config.host_interval,
        host_intervals=HOST_INTERVALS,
        robots_ignore_hosts=config.robots_ignore_hosts,
    )


def select_sources(config: TradingConfig, only: str | None = None) -> list[Source]:
    """Enabled sources, or just ``only`` (which may be one that is disabled by default)."""
    if only is None:
        return enabled_sources(config)
    found = [s for s in all_sources(config) if s.name == only]
    if not found:
        raise ValueError(f"unknown source {only!r}")
    return found


def run_recorded(
    session_factory: sessionmaker[Session],
    sources: Sequence[Source],
    client: PoliteClient,
    *,
    force: bool = False,
    recorder: CrawlRecorder | None = None,
) -> list[SourceReport]:
    """Run ``sources`` one at a time and record each step in the crawl log."""
    recorder = recorder or CrawlRecorder(session_factory)
    client.listeners.append(recorder.on_request)
    recorder.start([s.name for s in sources], force)
    reports: list[SourceReport] = []
    try:
        for source in sources:  # one at a time, so each request is filed under its source
            recorder.source_started(source.name)
            done = run_sources(session_factory, [source], client, force=force)
            for report in done:
                recorder.source_finished(report)
            reports += done
    finally:
        recorder.finish()
        client.listeners.remove(recorder.on_request)
    return reports


def run_spider(
    session_factory: sessionmaker[Session],
    config: TradingConfig,
    *,
    only: str | None = None,
    force: bool = False,
    dry_run: bool = False,
) -> list[SourceReport]:
    """Dry runs fetch and parse only; they save nothing and record no crawl events."""
    sources = select_sources(config, only)
    with make_client(config) as client:
        if dry_run:
            return run_sources(session_factory, sources, client, force=force, dry_run=True)
        return run_recorded(session_factory, sources, client, force=force)
