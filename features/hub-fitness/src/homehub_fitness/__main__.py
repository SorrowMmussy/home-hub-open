"""Command line.

    python -m homehub_fitness validate-catalog [--dir PATH]
    python -m homehub_fitness migrate
    python -m homehub_fitness seed-demo --username NAME [--today YYYY-MM-DD]
    python -m homehub_fitness plan [--week 2026-W49] [--seed N] [--diet ...] [--budget EUR]
                                   [--meals N] [--cook MIN] [--shop lidl]
    python -m homehub_fitness export --username NAME
    python -m homehub_fitness members list
    python -m homehub_fitness members set-owner --username NAME
    python -m homehub_fitness bot run | health | me
    python -m homehub_fitness reseal
    python -m homehub_fitness media check [--dry-run] | credits
    python -m homehub_fitness prices import --source barbora [--dry-run] [--limit N]

``bot run`` is the Telegram bot's own process (its token comes from
``HUB_FITNESS_BOT_TOKEN_FILE`` and is never printed; it does not start without the data key,
``HUB_FITNESS_DATA_KEY_FILE``). ``bot health`` exits 0 while the heartbeat is younger than 90 s.
``bot me`` asks Telegram who the bot is and whether it reads group text. ``reseal`` seals every
journal note and photo again with the current data key (a key rotation: the new key in
``HUB_FITNESS_DATA_KEY_FILE``, the old one in ``HUB_FITNESS_DATA_KEY_OLD_FILES``).

``media check`` runs the video link check now (one request a second to
YouTube's oEmbed address, a few minutes for every video) and stores the verdicts, as the bot's
weekly job does; ``--dry-run`` only prints them and needs no database. ``media credits``
prints who drew each exercise picture and under which licence.

``prices import`` fetches the pinned Barbora product pages now (about
130, one a second), as the bot's weekly job does, and prints one line an ingredient: the
catalog estimate, the page's price per kg, l or piece, and the verdict (``ok``, ``promo``,
``unit``, ``range``, ``no_price``, ``failed``). Then it saves the good ones (``--dry-run``: saves
nothing and needs no database). It refuses to run unless ``HUB_FITNESS_PRICE_IMPORT=on``.
Exit codes: 0 done, 10 stopped early by a block (403, 429, a bot check, 3 failed pages in a
row), 20 fewer than half the pages gave a price, 2 switched off.

The database comes from the core settings (``HUB_DATABASE_URL``), module settings from
``HUB_FITNESS_*`` (see :mod:`homehub_fitness.config`); both through
:class:`homehub_fitness.runtime.Runtime`. ``plan`` needs no database: it prints a week for the
demo user, for tuning and debugging the generator.
"""

import argparse
import json
import sys
import time
from collections.abc import Sequence
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING

from homehub_fitness.catalog.loader import DATA_DIR, CatalogError, load_catalog, parse_catalog
from homehub_fitness.catalog.validate import counts, validate
from homehub_fitness.config import local_today

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from homehub_fitness.bot.telegram import Telegram
    from homehub_fitness.catalog.model import Catalog
    from homehub_fitness.importers.base import PriceSource
    from homehub_fitness.runtime import Runtime


def cmd_validate(folder: Path) -> int:
    try:
        catalog = parse_catalog(folder)
    except (CatalogError, OSError, ValueError) as exc:
        print(f"catalog does not parse: {exc}")
        return 1
    errors = validate(catalog, folder)
    for line in errors:
        print(line)
    print(" · ".join(f"{k} {v}" for k, v in counts(catalog).items()))
    print("OK" if not errors else f"{len(errors)} error(s)")
    return 0 if not errors else 1


def cmd_plan(args: argparse.Namespace) -> int:
    from homehub_fitness.engine import mealplan as mp
    from homehub_fitness.engine.nutrition import entry_vector
    from homehub_fitness.engine.rng import default_seed
    from homehub_fitness.engine.shopping import PriceBook
    from homehub_fitness.engine.units import week_days

    c = load_catalog()
    days = week_days(args.week)
    seed = args.seed if args.seed is not None else default_seed(1, args.week, 1)
    book = PriceBook(c, days[0], {})
    inp = mp.PlanInput(
        catalog=c, kcal=args.kcal, protein=args.protein, fat=70, meals_per_day=args.meals,
        week_dates=days, plan_dates=days, diet=args.diet, weekly_budget=args.budget,
        prices={i: book.table(ing, args.shop) for i, ing in c.ingredients.items()},
        month=days[0].month, seed=seed, max_cook_min=args.cook,
    )  # fmt: skip
    t0 = time.perf_counter()
    res = mp.generate(inp)
    ms = (time.perf_counter() - t0) * 1000
    cp: dict[tuple[date, str], float] = {}
    for e in res.entries:
        if e.leftover_of:
            cp[e.leftover_of] = cp.get(e.leftover_of, 0.0) + e.portion
    for d in days:
        kcal = protein = 0.0
        print(d.strftime("%a %d %b"))
        for e in (x for x in res.entries if x.day == d and x.recipe_id):
            own = e.leftover_of or (e.day, e.slot)
            cook = next(x for x in res.entries if (x.day, x.slot) == own)
            n = entry_vector(c, e.recipe_id or "", e.portion, cook.portion + cp.get(own, 0.0))
            kcal += n.kcal
            protein += n.protein
            tag = "leftover" if e.kind == "leftover" else ""
            print(f"  {e.slot:<9} {e.recipe_id:<32} x{e.portion:<5} {n.kcal:5.0f} kcal "
                  f"{n.protein:4.0f} g {tag}")  # fmt: skip
        print(f"  {'':<9} {'day':<32} {'':<6} {kcal:5.0f} kcal {protein:4.0f} g")
    print(f"key {res.key} · cost EUR {res.cost:.2f} · waste EUR {res.waste:.2f} · "
          f"baseline {res.used_baseline} · {ms:.0f} ms")  # fmt: skip
    for w in res.warnings:
        print(f"warning: {w}")
    return 0


def _member(username: str) -> tuple["Runtime", "Session", int]:
    """The runtime, a session and the member id of a Hub login (made on first use)."""
    from homehub.core.models import User
    from sqlalchemy import select

    from homehub_fitness.models import utcnow
    from homehub_fitness.runtime import Runtime
    from homehub_fitness.services import members

    runtime = Runtime.from_env()
    db = runtime.session_factory()
    user = db.scalar(select(User).where(User.username == username))
    if user is None:
        db.close()
        runtime.dispose()
        raise SystemExit(f"no user {username!r} (create it with `homehub create-user`)")
    return runtime, db, members.for_core_user(db, user.id, utcnow()).id


def cmd_seed(username: str, today: date | None) -> int:
    from homehub_fitness.demo import seed_demo

    runtime, db, member_id = _member(username)
    try:
        seed_demo(db, member_id, runtime.catalog, today or local_today(runtime.config.tz))
    except ValueError as exc:
        print(exc)
        return 2
    finally:
        db.close()
        runtime.dispose()
    return 0


def cmd_export(username: str) -> int:
    from homehub_fitness.services.account import export

    runtime, db, member_id = _member(username)
    try:
        print(json.dumps(export(runtime.ctx_for(db, member_id)), ensure_ascii=False, indent=1))
    finally:
        db.close()
        runtime.dispose()
    return 0


def cmd_members_list() -> int:
    """One line per member: id, role, status, Hub login and Telegram link (no health data)."""
    from homehub.core.models import User
    from sqlalchemy import select

    from homehub_fitness.models import Member
    from homehub_fitness.runtime import Runtime

    runtime = Runtime.from_env()
    with runtime.session_factory() as db:
        logins = {uid: name for uid, name in db.execute(select(User.id, User.username))}
        rows = db.scalars(select(Member).order_by(Member.id)).all()
        print(f"{'id':>8}  {'role':<6}  {'status':<9}  {'hub':<16}  {'telegram':<8}  name")
        for m in rows:
            hub = logins.get(m.core_user_id, "?") if m.core_user_id is not None else "-"
            tg = "linked" if m.tg_user_id is not None else "-"
            print(f"{m.id:>8}  {m.role:<6}  {m.status:<9}  {hub:<16}  {tg:<8}  "
                  f"{m.display_name or ''}")  # fmt: skip
        print(f"{len(rows)} member(s)")
    runtime.dispose()
    return 0


def cmd_set_owner(username: str) -> int:
    from homehub_fitness.models import utcnow
    from homehub_fitness.services import members

    runtime, db, member_id = _member(username)
    try:
        member = members.get(db, member_id)
        if member is None:  # pragma: no cover - _member just made or found it
            return 1
        before = members.owner(db)
        members.set_owner(db, member, utcnow())
        db.commit()
        same = before is not None and before.id == member_id
        print(f"{username} (member {member_id}) is {'still ' if same else ''}the owner")
    finally:
        db.close()
        runtime.dispose()
    return 0


def _bot_client() -> "tuple[Runtime, Telegram] | None":
    from homehub_fitness.bot.runner import read_token
    from homehub_fitness.bot.telegram import Telegram
    from homehub_fitness.runtime import Runtime

    runtime = Runtime.from_env()
    token = read_token(runtime.config.bot_token_file)
    if token is None:
        print(f"no bot token in {runtime.config.bot_token_file} (HUB_FITNESS_BOT_TOKEN_FILE)")
        runtime.dispose()
        return None
    return runtime, Telegram(token)


def cmd_bot_run() -> int:
    import signal

    from homehub_fitness import crypto
    from homehub_fitness.bot.runner import EXIT_NO_KEY, EXIT_NO_TOKEN, Runner, configure_logging

    made = _bot_client()
    if made is None:
        return EXIT_NO_TOKEN
    runtime, client = made
    try:
        crypto.keyring_for(runtime.config)
    except crypto.MasterKeyError as exc:
        print(f"data key {exc.reason}: {runtime.config.data_key_file} (HUB_FITNESS_DATA_KEY_FILE)")
        client.close()
        runtime.dispose()
        return EXIT_NO_KEY
    configure_logging()  # the process's own log setup: the token filter on every line
    runner = Runner(runtime, client)
    signal.signal(signal.SIGTERM, lambda *_: runner.stop())
    signal.signal(signal.SIGINT, lambda *_: runner.stop())
    try:
        return runner.run()
    finally:
        client.close()
        runtime.dispose()


def cmd_bot_health() -> int:
    from homehub.core.config import Settings
    from homehub.core.db import make_engine, make_session_factory

    from homehub_fitness.bot.runner import health
    from homehub_fitness.models import utcnow

    engine = make_engine(Settings())
    try:
        alive = health(make_session_factory(engine), utcnow())
    except Exception:  # no database or no table yet: not healthy
        alive = False
    finally:
        engine.dispose()
    print("ok" if alive else "no heartbeat in the last 90 s")
    return 0 if alive else 1


def cmd_bot_me() -> int:
    from homehub_fitness.bot.telegram import NetworkError, TelegramError
    from homehub_fitness.models import utcnow
    from homehub_fitness.services import group

    made = _bot_client()
    if made is None:
        return 2
    runtime, client = made
    try:
        me = client.get_me()
    except (NetworkError, TelegramError) as exc:
        print(f"telegram: {exc}")
        return 1
    finally:
        client.close()
    with runtime.session_factory() as db:
        value = {
            "id": me.id,
            "username": me.username,
            "can_read_all_group_messages": me.can_read_all_group_messages,
            "can_join_groups": me.can_join_groups,
        }
        group.put_state(db, "me", value, utcnow())
        db.commit()
    runtime.dispose()
    print(f"@{me.username} (id {me.id})")
    print(f"can_read_all_group_messages: {str(me.can_read_all_group_messages).lower()}")
    print(f"can_join_groups: {str(me.can_join_groups).lower()}")
    if not me.can_read_all_group_messages:
        print("privacy mode is on: BotFather /setprivacy -> Disable, then re-add the bot")
    return 0


def cmd_reseal() -> int:
    """Seal journal notes and photos again with the current key; old files go after the commit."""
    from homehub_fitness import crypto
    from homehub_fitness.runtime import Runtime
    from homehub_fitness.services import journal, photos

    runtime = Runtime.from_env()
    try:
        keys = crypto.keyring_for(runtime.config)
    except crypto.MasterKeyError as exc:
        print(f"data key {exc.reason} (HUB_FITNESS_DATA_KEY_FILE, _OLD_FILES)")
        runtime.dispose()
        return 2
    try:
        with runtime.session_factory() as db:
            notes = journal.reseal(db, keys)
            n, old = photos.reseal(db, keys, runtime.config.data_dir)
            db.commit()
        for path in old:
            path.unlink(missing_ok=True)
    finally:
        runtime.dispose()
    print(f"resealed with key {keys.current_id}: {notes} journal notes, {n} photos")
    return 0


def cmd_media_check(dry_run: bool) -> int:
    """Check every catalog video now. Prints counts and exercise ids, never a title."""
    from homehub_fitness.config import FitnessConfig
    from homehub_fitness.models import utcnow
    from homehub_fitness.outbound import linkcheck
    from homehub_fitness.services import media_status

    catalog = load_catalog(FitnessConfig.from_env().catalog_dir)
    items = media_status.videos(catalog)
    print(f"checking {len(items)} videos, one a second")
    verdicts = linkcheck.check(items)
    by_code: dict[str, list[str]] = {}
    for v in verdicts:
        by_code.setdefault(str(v.code) if v.code is not None else "no answer", []).append(
            v.exercise_id
        )
    for code, ids in sorted(by_code.items()):
        shown = ", ".join(ids) if code != "200" else f"{len(ids)} alive"
        print(f"{code}: {shown}")
    if dry_run:
        return 0
    from homehub_fitness.runtime import Runtime

    runtime = Runtime.from_env()
    try:
        with runtime.session_factory() as db:
            counts = media_status.apply(db, verdicts, utcnow())
            db.commit()
            summary = media_status.summary(db, catalog)
    finally:
        runtime.dispose()
    print(" · ".join(f"{k} {v}" for k, v in counts.items()))
    print(f"hidden now (two 404s in a row): {', '.join(summary['dead']) or 'none'}")
    return 0


def cmd_media_credits() -> int:
    from homehub_fitness.config import FitnessConfig

    m = load_catalog(FitnessConfig.from_env().catalog_dir).media
    for r in m.credits:
        after = f" (after {r.after_url})" if r.after_url else ""
        print(f"{r.file}\t{r.author}\t{r.licence}\t{r.source_url}{after}")
    print(f"{len(m.credits)} pictures · licence {m.licence_url}")
    return 0


def _price_source(catalog: "Catalog") -> "PriceSource":
    from homehub_fitness.outbound.barbora import BarboraSource

    return BarboraSource(catalog)


def cmd_prices_import(name: str, dry_run: bool, limit: int | None) -> int:
    """Fetch the pinned pages now; ingredient ids, numbers and verdicts only (no page text)."""
    from homehub_fitness.config import FitnessConfig
    from homehub_fitness.engine.prices import resolve
    from homehub_fitness.importers import barbora
    from homehub_fitness.importers.base import result_code

    config = FitnessConfig.from_env()
    if config.price_import != "on":
        print("price import is off: HUB_FITNESS_PRICE_IMPORT=on turns it on")
        return 2
    catalog = load_catalog(config.catalog_dir)
    pages, unpinned = barbora.pinned(catalog)
    pages = pages[:limit] if limit is not None else pages
    today = local_today(config.tz)
    print(f"{len(pages)} pages, one a second")
    print(f"no page in their price unit: {', '.join(unpinned) or 'none'}")
    run = _price_source(catalog).fetch(pages, today)
    print(f"{'ingredient':<26} {'estimate':>11} {'new':>11}  verdict")
    for o in run.outcomes:
        ing = catalog.ingredients[o.ingredient_id]
        per = ing.price.per
        old = resolve(catalog, ing, barbora.SHOP, today, []).unit_price
        new = f"{o.unit_price:8.2f}/{per:<2}" if o.unit_price is not None else f"{'-':>11}"
        note = f" ({o.detail})" if o.detail else ""
        print(f"{o.ingredient_id:<26} {old:8.2f}/{per:<2} {new}  {o.verdict}{note}")
    verdicts: dict[str, int] = {}
    for o in run.outcomes:
        verdicts[o.verdict] = verdicts.get(o.verdict, 0) + 1
    print(" · ".join(f"{k} {v}" for k, v in sorted(verdicts.items())) or "no page read")
    if run.stopped is not None:
        print(f"stopped early: {run.stopped}")
    code = result_code(run, len(pages))
    if dry_run:
        print("dry run: nothing saved")
        return code
    from homehub_fitness.models import utcnow
    from homehub_fitness.runtime import Runtime
    from homehub_fitness.services import prices_import

    runtime = Runtime.from_env()
    try:
        with runtime.session_factory() as db:
            saved = prices_import.save(db, name, run.observations, utcnow())
            db.commit()
    finally:
        runtime.dispose()
    print(f"saved {saved} prices ({prices_import.source_tag(name)}, {today.isoformat()})")
    return code


def cmd_migrate() -> int:
    from homehub import migrate
    from homehub.core.config import Settings
    from homehub.core.db import make_engine

    from homehub_fitness import MIGRATIONS

    engine = make_engine(Settings())
    migrate.upgrade(engine, {"fitness": MIGRATIONS})
    engine.dispose()
    print("migrations applied")
    return 0


def _positive(text: str) -> int:
    n = int(text)
    if n < 1:
        raise argparse.ArgumentTypeError("a number from 1")
    return n


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m homehub_fitness")
    sub = parser.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("validate-catalog", help="check every catalog rule")
    v.add_argument("--dir", type=Path, default=DATA_DIR)
    sub.add_parser("migrate", help="apply the core and fitness migrations")
    s = sub.add_parser("seed-demo", help="synthetic demo data for one user (UI work)")
    s.add_argument("--username", required=True)
    s.add_argument("--today", type=date.fromisoformat)
    p = sub.add_parser("plan", help="print a generated week for the example user (debug)")
    p.add_argument("--week", default="2026-W49")
    p.add_argument("--seed", type=int)
    p.add_argument("--diet", choices=["omnivore", "pescatarian", "vegetarian"], default="omnivore")
    p.add_argument("--budget", type=float, default=55.0)
    p.add_argument("--meals", type=int, choices=[2, 3, 4, 5], default=4)
    p.add_argument("--cook", type=int, default=30)
    p.add_argument("--shop", default="lidl")
    p.add_argument("--kcal", type=float, default=2350)
    p.add_argument("--protein", type=float, default=170)
    e = sub.add_parser("export", help="print one user's fitness data as JSON")
    e.add_argument("--username", required=True)
    m = sub.add_parser("members", help="list members or set the owner")
    msub = m.add_subparsers(dest="members_cmd", required=True)
    msub.add_parser("list", help="every member: id, role, status, Hub login, Telegram link")
    o = msub.add_parser("set-owner", help="make this Hub user the one owner")
    o.add_argument("--username", required=True)
    b = sub.add_parser("bot", help="the Telegram bot")
    bsub = b.add_subparsers(dest="bot_cmd", required=True)
    bsub.add_parser("run", help="run the bot (long polling; its own process)")
    bsub.add_parser("health", help="exit 0 when the heartbeat is younger than 90 s")
    bsub.add_parser("me", help="who the bot is, and whether it reads group messages")
    sub.add_parser("reseal", help="seal journal notes and photos again with the current data key")
    md = sub.add_parser("media", help="exercise pictures and video links")
    mdsub = md.add_subparsers(dest="media_cmd", required=True)
    mc = mdsub.add_parser("check", help="check every video link now (oEmbed, 1 a second)")
    mc.add_argument("--dry-run", action="store_true", help="print only; no database")
    mdsub.add_parser("credits", help="who drew each picture, and the licence")
    pr = sub.add_parser("prices", help="Maxima prices from Barbora (HUB_FITNESS_PRICE_IMPORT)")
    prsub = pr.add_subparsers(dest="prices_cmd", required=True)
    pi = prsub.add_parser("import", help="fetch the pinned product pages now (1 a second)")
    pi.add_argument("--source", choices=["barbora"], required=True)
    pi.add_argument("--dry-run", action="store_true", help="print only; nothing saved")
    pi.add_argument("--limit", type=_positive, help="only the first N pages")
    args = parser.parse_args(argv)
    if args.cmd == "validate-catalog":
        return cmd_validate(args.dir)
    if args.cmd == "migrate":
        return cmd_migrate()
    if args.cmd == "seed-demo":
        return cmd_seed(args.username, args.today)
    if args.cmd == "plan":
        return cmd_plan(args)
    if args.cmd == "reseal":
        return cmd_reseal()
    if args.cmd == "bot":
        return {"run": cmd_bot_run, "health": cmd_bot_health, "me": cmd_bot_me}[args.bot_cmd]()
    if args.cmd == "media":
        return cmd_media_check(args.dry_run) if args.media_cmd == "check" else cmd_media_credits()
    if args.cmd == "prices":
        return cmd_prices_import(args.source, args.dry_run, args.limit)
    if args.cmd == "members":
        if args.members_cmd == "list":
            return cmd_members_list()
        return cmd_set_owner(args.username)
    return cmd_export(args.username)


if __name__ == "__main__":
    sys.exit(main())
