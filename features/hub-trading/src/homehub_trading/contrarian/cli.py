"""``python -m homehub_trading contrarian ...``: sleeve D's jobs and its command-line scanner.

    contrarian backfill [--universe] [--fundamentals] [--prices] [--since YYYY-MM-DD] [--dry-run]
    contrarian events [--dry-run] [--force]
    contrarian daily [--dry-run] [--force] [--day YYYY-MM-DD]
    contrarian weekly [--dry-run] [--force]
    contrarian alerts send [--dry-run]
    contrarian alerts pull [--lease-minutes 10] | alerts ack ID [ID ...]
    contrarian screen [--tier gem|near|on_sale|approaching|all] [--limit 20]
    contrarian value SYMBOL [--explain]
    contrarian status [--json]
    contrarian research next [--json] | research save --id N [--model NAME] < note.txt

The jobs need the Hub database (``HUB_DATABASE_URL``) and a writable data dir
(``HUB_TRADING_DATA_DIR``); ``screen``, ``value``, ``status`` and ``research`` read and write
the database only. Paper only: nothing here can place an order, and nothing here calls a model
(``research`` hands a bundle of facts out and takes a finished text back).
"""

import argparse
import json
import sys
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from datetime import date, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from homehub.core.config import Settings
from homehub.core.db import make_engine, make_session_factory
from sqlalchemy import inspect
from sqlalchemy.orm import Session, sessionmaker

from homehub_trading.contrarian import actions, book, outbox, research, screen, store, views
from homehub_trading.contrarian import gauge as gauge_rules
from homehub_trading.contrarian import valuation as val
from homehub_trading.contrarian.book import Context
from homehub_trading.contrarian.jobs import Outcome, Scanner, scanner_status
from homehub_trading.contrarian.models import Company, Snapshot
from homehub_trading.models import utcnow
from homehub_trading.settings import ContrarianSettings, SignalsSettings

COMMAND = "contrarian"
TABLE = "trading_contrarian_alerts"  # a table of the newest migration (trading0005)
TIER_TITLES = {
    "gem": "In buy zone",
    "near": "Below conservative value",
    "on_sale": "Crashed quality",
    "approaching": "Approaching (down 30-40 %)",
}
FUNNEL_WORDS = (
    ("universe", "scanned"),
    ("crashed", "crashed"),
    ("growing", "still growing"),
    ("cash_and_debt", "real cash, sound debt"),
    ("below_conservative", "below conservative value"),
    ("buy_zone", "in buy zone"),
)
SHOWN_CHANGES = 20


def add_parser(sub: Any) -> None:
    parser = sub.add_parser(COMMAND, help="sleeve D: the contrarian scanner (paper only)")
    actions = parser.add_subparsers(dest="action", required=True)
    backfill = actions.add_parser("backfill", help="universe, filings and price history")
    backfill.add_argument("--universe", action="store_true", help="only rebuild the universe")
    backfill.add_argument("--fundamentals", action="store_true", help="only fetch filings")
    backfill.add_argument("--prices", action="store_true", help="only fetch price history")
    backfill.add_argument("--since", help="price history from this day (default 2000-01-03)")
    backfill.add_argument("--dry-run", action="store_true", help="save nothing in the database")
    events = actions.add_parser("events", help="company news, new filings, the refresh queue")
    events.add_argument("--dry-run", action="store_true", help="save nothing in the database")
    events.add_argument("--force", action="store_true", help="run every source now")
    daily = actions.add_parser("daily", help="prices, flags and tiers for each session not done")
    daily.add_argument("--dry-run", action="store_true", help="save nothing in the database")
    daily.add_argument("--force", action="store_true", help="redo a session that is done")
    daily.add_argument("--day", help="only this session")
    weekly = actions.add_parser("weekly", help="universe, filings, bands, re-rank, gauge")
    weekly.add_argument("--dry-run", action="store_true", help="save nothing in the database")
    weekly.add_argument("--force", action="store_true", help="redo a week that is done")
    listing = actions.add_parser("screen", help="what the scanner found")
    listing.add_argument("--tier", default="all", choices=("all", *screen.TIERS))
    listing.add_argument("--limit", type=int, default=20)
    value = actions.add_parser("value", help="one company's valuation")
    value.add_argument("symbol")
    value.add_argument("--explain", action="store_true", help="every input and every step")
    status = actions.add_parser("status", help="what the scanner last did")
    status.add_argument("--json", action="store_true")
    alerts = actions.add_parser("alerts", help="the alert outbox of sleeve D")
    what = alerts.add_subparsers(dest="what", required=True)
    send = what.add_parser("send", help="pipe each due line to HUB_TRADING_ALERT_CMD")
    send.add_argument("--dry-run", action="store_true", help="print what is due, mark nothing")
    pull = what.add_parser(
        "pull",
        help="print each due line as JSON (one a line) for a sender outside; confirm with ack",
    )
    pull.add_argument(
        "--lease-minutes",
        type=int,
        default=int(outbox.LEASE.total_seconds() // 60),
        help="a pulled line not confirmed in this time is handed out again",
    )
    ack = what.add_parser("ack", help="mark pulled lines as sent (after they went out)")
    ack.add_argument("ids", type=int, nargs="+", metavar="ID")
    notes = actions.add_parser("research", help="the optional research note (no model call)")
    steps = notes.add_subparsers(dest="what", required=True)
    following = steps.add_parser("next", help="print the next queued request as one bundle")
    following.add_argument("--json", action="store_true")
    save = steps.add_parser("save", help="store a finished note read from stdin")
    save.add_argument("--id", type=int, required=True)
    save.add_argument("--model", default="")


def table(rows: Sequence[Sequence[str]]) -> str:
    widths = [max(len(r[i]) for r in rows) for i in range(len(rows[0]))]
    return "\n".join(
        "  ".join(cell.ljust(w) for cell, w in zip(r, widths, strict=True)).rstrip() for r in rows
    )


def _money(value: float | None) -> str:
    return "-" if value is None else f"{value:,.2f}"


def _pct(value: float | None, signed: bool = False) -> str:
    if value is None:
        return "-"
    return f"{value * 100:+.0f} %" if signed else f"{value * 100:.0f} %"


def outcome_text(out: Outcome, dry_run: bool) -> str:
    """A job's result in a few lines: counts, what is missing, what changed."""
    counts = out.counts
    words = [f"{out.job} {out.key}: {out.status}"]
    if "scanned" in counts:
        words.append(f"{counts['scanned']:,} scanned")
    for tier, title in (("gem", "in buy zone"), ("near", "below conservative value")):
        if counts.get(tier):
            words.append(f"{counts[tier]} {title}")
    for name, title in (
        ("versions", "new valuation versions"),
        ("refreshed", "filings refreshed"),
        ("stories", "stories linked"),
        ("stage_changes", "stage changes"),
        ("alerts", "alerts"),
        ("failed", "failed"),
    ):
        if counts.get(name):
            words.append(f"{counts[name]} {title}")
    lines = [" · ".join(words)]
    if out.sent:
        sent = ", ".join(f"{n} {status}" for status, n in sorted(out.sent.items()))
        lines.append(f"  alert lines: {sent}")
    if out.error:
        lines.append(f"  error: {out.error}")
    lines += [f"  {line}" for line in out.lines]
    shown = out.changes if dry_run else out.changes[:SHOWN_CHANGES]
    lines += [f"  {'would write' if dry_run else 'wrote'}: {change}" for change in shown]
    if len(out.changes) > len(shown):
        lines.append(f"  ... {len(out.changes) - len(shown)} more changes")
    if dry_run:
        lines.append("dry run: nothing was saved, no run was recorded, nothing was sent")
    return "\n".join(lines)


def screen_text(db: Session, settings: ContrarianSettings, tier: str, limit: int) -> str:
    rows = store.snapshots(db)
    provider, note = settings.provider_in_use()
    if not rows:
        return "The scanner has no companies yet: run `contrarian backfill` first."
    as_of = max(s.as_of for _, s in rows)
    funnel = views.funnel(rows)
    sources = sorted({s.price_source for _, s in rows if s.price_source}) or [provider]
    lines = [
        f"Contrarian scanner · as of {as_of.isoformat()} · prices: {', '.join(sources)}",
        " · ".join(f"{funnel[key]:,} {word}" for key, word in FUNNEL_WORDS),
        gauge_rules.gauge_line(gauge_rules.gauge(store.gauge_readings(db), utcnow().date())),
    ]
    if note:
        lines.append(note)
    priced = any(s.price is not None for _, s in rows)
    if not priced:
        lines += ["", "The scanner needs a price source to find crashed prices.", ""]
        lines.append("Quality list, no prices")
        body = [["#", "symbol", "company", "growth", "ROIC", "net cash", "valued", "score"]]
        best = sorted(rows, key=lambda r: screen.rank_key(r[1].score, None, r[0].symbol))
        for n, (company, s) in enumerate(best[:limit], start=1):
            extras = s.extras or {}
            body.append(
                [
                    str(n),
                    company.symbol,
                    company.name[:28],
                    _pct(extras.get("growth_3y")),
                    _pct(extras.get("roic")),
                    "yes" if extras.get("net_cash") else "no",
                    s.valuation_status,
                    f"{s.score:.0f}",
                ]
            )
        return "\n".join([*lines, table(body)])
    for name in screen.TIERS if tier == "all" else (tier,):
        members = [(c, s) for c, s in rows if s.tier == name]
        if name == "approaching":
            lines += ["", f"{TIER_TITLES[name]}: {len(members)}"]
            continue
        lines += ["", f"{TIER_TITLES[name]} ({len(members)})"]
        if not members:
            lines.append("  none")
            continue
        head = ["#", "symbol", "company", "price", "down", "buy at", "cons.", "sell", "upside"]
        body = [[*head, "score", "the fall", "timing"]]
        for company, s in members[:limit]:
            upside = s.sell_point / s.price - 1 if s.sell_point and s.price else None
            body.append(
                [
                    str(s.rank or "-"),
                    company.symbol,
                    company.name[:24],
                    _money(s.price),
                    _pct(s.drawdown),
                    _money(s.buy_price),
                    _money(s.fair_cons),
                    _money(s.sell_point),
                    _pct(upside, signed=True),
                    f"{s.score:.0f}",
                    (s.extras or {}).get("old_price_text", ""),
                    ", ".join(f for f in s.flags if f not in ("below_200d", "testing_200d")),
                ]
            )
        lines.append(table(body))
    if not any(s.tier in ("gem", "near", "on_sale") for _, s in rows):
        lines += [
            "",
            "No company passes the screen today. That is normal when the market is expensive.",
        ]
    return "\n".join(lines)


def value_text(db: Session, symbol: str, explain: bool) -> tuple[str, int]:
    company = store.find_company(db, symbol=symbol.strip().upper().replace(".", "-"))
    if company is None:
        return f"No such company: {symbol}", 1
    snapshot = db.get(Snapshot, company.id)
    version = store.current_version(db, company.id)
    price = snapshot.price if snapshot else None
    head = f"{company.symbol} · {company.name} · {company.exchange} · {company.currency}"
    if version is None:
        status = snapshot.valuation_status if snapshot else "not scanned yet"
        missing = ", ".join((snapshot.extras or {}).get("missing", [])) if snapshot else ""
        return f"{head}\nNot valued ({status}){': ' + missing if missing else ''}", 0
    result = store.recompute(version)
    lines = [
        head,
        f"Valuation v{version.version_no} · {version.trigger} · "
        f"{version.created_at.date().isoformat()} · settings {version.params_version}",
        version.reason,
    ]
    if snapshot is not None and snapshot.extras.get("newer_filing_not_valued"):
        lines.append("A newer filing could not be valued: these numbers are from the one before.")
    if not explain:
        body = [
            ["price", _money(price)],
            ["buy at or below", _money(result.buy_price)],
            ["conservative value", _money(result.fair_cons)],
            ["base value", _money(result.fair_base)],
            ["sell point", _money(result.sell_point)],
            ["near target", _money(result.near_target)],
            ["flags", ", ".join(result.flags) or "none"],
        ]
        return "\n".join([*lines, table(body)]), 0
    params = store.version_params(version)
    inputs = val.ValuationInputs.from_json(version.inputs)
    rows = [["", "how", "value"]]
    rows += [[r.label, r.formula, r.result] for r in val.explain(inputs, result, params, price)]
    sentence = val.implied_sentence(val.implied_growth(result, price, params))
    return "\n".join([*lines, table(rows), *([sentence] if sentence else [])]), 0


def status_text(status: dict[str, Any]) -> str:
    u, prices = status["universe"], status["prices"]
    lines = [
        f"Contrarian scanner · {u['companies']:,} companies · {u['valued']:,} valued · "
        f"{u['gem']} in buy zone · as of {status['as_of'] or '-'}",
        f"State: {status['state']}",
        *(f"  {c['words']}" for c in status["checks"] if c["state"] not in ("ok", "idle")),
        f"Prices: {prices['provider']}" + (f" ({prices['note']})" if prices["note"] else ""),
    ]
    for name, row in status["sources"].items():
        what = row.get("error") or row.get("note") or f"{row.get('new', 0)} new"
        lines.append(f"Source {name}: {row.get('status', '-')} at {row.get('at', '-')} ({what})")
    if not status["sec_contact"]:
        lines.append("SEC contact not set: no filings (HUB_TRADING_SEC_CONTACT)")
    rows = [["job", "last run", "status", "took", "what"]]
    for job, run in status["runs"].items():
        took = "-" if run["duration_s"] is None else f"{run['duration_s']:.0f} s"
        what = run["error"] or ", ".join(
            f"{k} {v}" for k, v in run["counts"].items() if not isinstance(v, dict)
        )
        rows.append([job, f"{run['key']} ({run['started_at']} UTC)", run["status"], took, what])
    lines.append(table(rows) if len(rows) > 1 else "No job has run yet.")
    queue = status["queue"]
    lines.append(f"Waiting: {queue['filings']} filings, {queue['prices']} price histories")
    lines.append(
        "Requests today: "
        + ", ".join(f"{h} {v['used']}/{v['budget']}" for h, v in status["requests_today"].items())
    )
    if status["gauge"]:
        lines.append(status["gauge"]["line"])
    return "\n".join(lines)


def research_step(args: argparse.Namespace, db: Session, ctx: Context) -> tuple[str, int]:
    """``research next``: the next request as its bundle (nothing when none waits or the cap
    is used). ``research save``: a finished note from stdin. No model is called here."""
    if args.what == "next":
        bundle = research.next_request(db, ctx)
        db.commit()
        if bundle is None:
            return ("" if args.json else "No research request is waiting."), 0
        return json.dumps(bundle, default=str, indent=None if args.json else 2), 0
    note = research.save(db, args.id, sys.stdin.read(), args.model, ctx.now)
    db.commit()
    if note is None:
        return f"No queued research request has the id {args.id}.", 1
    return f"Research note {note.id} saved ({len(note.text):,} characters).", 0


def alerts_host(args: argparse.Namespace, scanner: Scanner, out: Callable[[str], None]) -> int:
    """``alerts pull``: one JSON object a line (id, kind, priority, essential, text), nothing
    in the quiet hours. ``alerts ack``: confirm the ids that went out. For a sender outside
    the container (README, "Alerts from the host")."""
    try:
        if args.what == "pull":
            lease = timedelta(minutes=max(1, args.lease_minutes))
            for line in scanner.pull_alerts(lease):
                out(json.dumps(line.to_json(), ensure_ascii=False))
            return 0
        done, unknown = scanner.ack_alerts(args.ids)
    finally:
        scanner.close()
    if done:
        out(f"confirmed {len(done)} alert line(s): marked sent")
    if unknown:
        out("no alert line has the id " + ", ".join(str(i) for i in unknown))
    return 1 if unknown else 0


def run(
    args: argparse.Namespace,
    factory: sessionmaker[Session],
    out: Callable[[str], None] = print,
) -> int:
    settings, signals = ContrarianSettings.from_env(), SignalsSettings.from_env()
    if args.action == "research":
        with factory() as db:
            text, code = research_step(args, db, Context(signals, settings, utcnow()))
        if text:
            out(text)
        return code
    if args.action == "alerts" and args.what in ("pull", "ack"):
        return alerts_host(args, Scanner(factory, signals, settings), out)
    if args.action == "alerts":
        scanner = Scanner(factory, signals, settings)
        try:
            sent = scanner.send_alerts(dry_run=args.dry_run)
        finally:
            scanner.close()
        for line in sent:
            out(f"[{line.status}] {line.text}")
        if not signals.alert_cmd:
            out("HUB_TRADING_ALERT_CMD is not set: printed only, nothing marked as sent")
        return 1 if any(line.status == "failed" for line in sent) else 0
    if args.action in ("screen", "value", "status"):
        with factory() as db:
            if args.action == "screen":
                out(screen_text(db, settings, args.tier, args.limit))
                return 0
            if args.action == "value":
                text, code = value_text(db, args.symbol, args.explain)
                out(text)
                return code
            status = scanner_status(db, settings, signals, utcnow())
            out(json.dumps(status, default=str, indent=2) if args.json else status_text(status))
            return 0
    scanner = Scanner(factory, signals, settings, dry_run=args.dry_run)
    try:
        if args.action == "events":
            outcomes = [scanner.events(force=args.force)]
        elif args.action == "daily":
            day = date.fromisoformat(args.day) if args.day else None
            outcomes = scanner.daily(force=args.force, day=day)
        elif args.action == "weekly":
            outcomes = [scanner.weekly(force=args.force)]
        else:
            chosen = args.universe or args.fundamentals or args.prices
            outcomes = [
                scanner.backfill(
                    do_universe=args.universe or not chosen,
                    do_fundamentals=args.fundamentals or not chosen,
                    do_prices=args.prices or not chosen,
                    since=date.fromisoformat(args.since) if args.since else None,
                )
            ]
    finally:
        scanner.close()
    for outcome in outcomes:
        if outcome.job == "events" and outcome.status == "busy":
            continue  # another contrarian job is running: the next five-minute slot comes soon
        out(outcome_text(outcome, args.dry_run))
    return 1 if any(o.status == "failed" for o in outcomes) else 0


# --------------------------------------------- for the module's other commands (cli_signals)


@contextmanager
def hub_session() -> Iterator[Session | None]:
    """A session on the Hub database, or ``None`` when it cannot be reached or sleeve D's
    tables are not there: the signal commands work without a database."""
    engine = None
    try:
        engine = make_engine(Settings())
        if TABLE not in inspect(engine).get_table_names():
            yield None
            return
        with make_session_factory(engine)() as db:
            yield db
    except Exception:  # no database settings, no file, no network: D is simply not there
        yield None
    finally:
        if engine is not None:
            engine.dispose()


def _context() -> Context:
    return Context(SignalsSettings.from_env(), ContrarianSettings.from_env(), utcnow())


def sent_today() -> int:
    """The contrarian lines sent today: the module's other sender shares the daily cap. Its
    day is the UTC date (``alerts send`` counts its own lines so), so this counts that day."""
    with hub_session() as db:
        if db is None:
            return 0
        return outbox.sent_count(db, utcnow(), ZoneInfo("UTC"))


def reset_sleeve(by: str = "owner") -> str:
    """``risk reset D``: sleeve D has no book in the JSON ledger; its pause is a row in the Hub
    database."""
    with hub_session() as db:
        if db is None:
            return "sleeve D lives in the Hub database, which cannot be reached: nothing reset"
        event = actions.risk_reset(db, _context(), by)
        if event is None:
            return "sleeve D is not paused"
        db.commit()
        return f"sleeve D reset: buys resume, peak = EUR {event.peak_eur:,.2f} (its value now)"


def paper_line() -> str | None:
    """The one line of ``paper status`` for sleeve D, when the database is reachable."""
    with hub_session() as db:
        if db is None:
            return None
        ctx = _context()
        view = book.sleeve(db, ctx)
        if not view.holdings and not view.cash_rows and not view.has_budget:
            return None
        cash = "cash not set" if view.cash_eur is None else f"cash EUR {view.cash_eur:,.2f}"
        flag = f"  PAUSED: {view.paused_reason}" if view.paused else ""
        return (
            f"[D] equity EUR {view.equity_eur:,.2f}  {cash}  peak EUR {view.peak_eur:,.2f}  "
            f"{len(view.holdings)} positions (the owner's own records, not paper){flag}"
        )


__all__ = ["COMMAND", "TABLE", "Company", "add_parser", "run"]
