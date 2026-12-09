"""Command line, run from a systemd timer (the core has no scheduler).

    python -m homehub_trading migrate
    python -m homehub_trading spider run [--source NAME] [--dry-run] [--force]
    python -m homehub_trading spider sources
    python -m homehub_trading spider calendar [--days 7] [--min-importance high]

Signals, paper ledger, alerts and backtests: see :mod:`homehub_trading.cli_signals`
(``collect``, ``universe``, ``signals``, ``alerts``, ``paper``, ``risk``, ``check-contracts``,
``backtest``). Those commands need no database.

Sleeve D, the contrarian scanner: see :mod:`homehub_trading.contrarian.cli`
(``contrarian backfill | daily | weekly | screen | value | status``). It needs the database.

The database comes from the core settings (``HUB_DATABASE_URL``), module settings from
``HUB_TRADING_*`` (see :mod:`homehub_trading.config`).
"""

import argparse
import logging
import sys
from collections.abc import Sequence
from datetime import timedelta

from homehub import migrate
from homehub.core.config import Settings
from homehub.core.db import make_engine, make_session_factory
from sqlalchemy import inspect

from homehub_trading import MIGRATIONS, cli_signals, queries
from homehub_trading.config import TradingConfig
from homehub_trading.contrarian import cli as contrarian_cli
from homehub_trading.health import source_health
from homehub_trading.models import IMPORTANCE_NAMES, IMPORTANCE_VALUES, utcnow
from homehub_trading.runner import run_spider
from homehub_trading.text import et_day_bounds, utc_to_et


def _table(rows: list[list[str]]) -> str:
    widths = [max(len(r[i]) for r in rows) for i in range(len(rows[0]))]
    return "\n".join("  ".join(c.ljust(w) for c, w in zip(r, widths, strict=True)) for r in rows)


def _when(value: object) -> str:
    return value.strftime("%Y-%m-%d %H:%M") if hasattr(value, "strftime") else "-"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m homehub_trading")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("migrate", help="apply the core and trading migrations")
    spider = sub.add_parser("spider", help="the news and calendar spider")
    ssub = spider.add_subparsers(dest="action", required=True)
    run = ssub.add_parser("run", help="fetch every source that is due")
    run.add_argument("--source", help="only this source (may be one that is off by default)")
    run.add_argument("--dry-run", action="store_true", help="fetch and parse, save nothing")
    run.add_argument("--force", action="store_true", help="ignore the per-source interval")
    ssub.add_parser("sources", help="source health table")
    cal = ssub.add_parser("calendar", help="upcoming scheduled events")
    cal.add_argument("--days", type=int, default=7)
    cal.add_argument("--min-importance", choices=list(IMPORTANCE_VALUES), default="low")
    cli_signals.add_parsers(sub)
    contrarian_cli.add_parser(sub)
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    if args.command in cli_signals.COMMANDS:
        return cli_signals.run(args)
    settings = Settings()
    config = TradingConfig.from_env()
    engine = make_engine(settings)
    try:
        if args.command == "migrate":
            migrate.upgrade(engine, {"trading": MIGRATIONS})
            print("migrations applied")
            return 0
        tables = inspect(engine).get_table_names()
        if "trading_fetch_runs" not in tables or (
            args.command == contrarian_cli.COMMAND and contrarian_cli.TABLE not in tables
        ):
            print("the trading tables are missing: run `python -m homehub_trading migrate`")
            return 2
        factory = make_session_factory(engine)
        if args.command == contrarian_cli.COMMAND:
            try:
                return contrarian_cli.run(args, factory)
            except ValueError as e:  # a bad HUB_TRADING_D_* value or date: say it, no traceback
                print(e)
                return 2
        if args.action == "run":
            try:
                reports = run_spider(
                    factory, config, only=args.source, force=args.force, dry_run=args.dry_run
                )
            except ValueError as e:
                print(e)
                return 2
            rows = [["source", "status", "parsed", "new", "updated", "note"]]
            for r in reports:
                note = r.error or (f"next due {_when(r.next_due)} UTC" if r.next_due else "")
                rows.append(
                    [r.source, r.status, str(r.fetched), str(r.new), str(r.updated), note[:160]]
                )
            print(_table(rows))
            if args.dry_run:
                print("dry run: nothing was saved")
            attempted = [r for r in reports if r.status != "skipped"]
            return 1 if attempted and all(r.status == "failed" for r in attempted) else 0
        with factory() as db:
            if args.action == "sources":
                rows = [
                    ["source", "kind", "enabled", "last run (UTC)", "ok", "new", "upd", "error"]
                ]
                for s in source_health(db, config):
                    rows.append(
                        [
                            s.name,
                            s.kind,
                            "yes" if s.enabled else "no",
                            _when(s.last_started_at),
                            "-" if s.ok is None else ("yes" if s.ok else "NO"),
                            "-" if s.items_new is None else str(s.items_new),
                            "-" if s.items_updated is None else str(s.items_updated),
                            (s.error or "")[:100],
                        ]
                    )
                print(_table(rows))
                return 0
            start = utcnow()
            end = et_day_bounds(utc_to_et(start).date() + timedelta(days=args.days))[1]
            rows = [["when (ET)", "importance", "event", "source"]]
            level = IMPORTANCE_VALUES[args.min_importance]
            for ev in queries.events_between(db, start, end, level):
                rows.append(
                    [
                        utc_to_et(ev.scheduled_at).strftime("%a %Y-%m-%d %H:%M"),
                        IMPORTANCE_NAMES.get(ev.importance, "low"),
                        ev.name,
                        ev.source,
                    ]
                )
            print(_table(rows) if len(rows) > 1 else "no events in that range")
            return 0
    finally:
        engine.dispose()


if __name__ == "__main__":
    sys.exit(main())
