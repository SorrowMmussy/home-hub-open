"""Command line: ``homehub migrate | serve | create-user | people | set-owner | downgrade |
invite | reset-link | purge | purge-user``."""

import argparse
import getpass
import logging
import re
import sys
from collections.abc import Sequence
from datetime import timedelta
from pathlib import Path

import uvicorn
from fastapi import FastAPI
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from homehub import migrate
from homehub.core import invites, purge, spaces
from homehub.core.config import Settings, get_settings
from homehub.core.db import make_engine, make_session_factory
from homehub.core.models import User
from homehub.core.security import hash_password
from homehub.modules import LoadedModule, ModuleContext, load_modules

MIN_PASSWORD_LENGTH = 12
USERNAME_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._-]{1,31}$")


def loaded_modules(settings: Settings, engine: Engine) -> list[LoadedModule]:
    """The enabled modules, loaded on a throwaway app."""
    ctx = ModuleContext(settings, engine, make_session_factory(engine))
    return load_modules(FastAPI(), ctx)


def module_migrations(settings: Settings, engine: Engine) -> dict[str, Path]:
    """Migration folders of the enabled modules (loads them on a throwaway app)."""
    return {m.name: m.migrations for m in loaded_modules(settings, engine) if m.migrations}


def run_migrations(settings: Settings) -> None:
    engine = make_engine(settings)
    try:
        migrate.upgrade(engine, module_migrations(settings, engine))
    finally:
        engine.dispose()


def run_downgrade(settings: Settings, target: str) -> None:
    engine = make_engine(settings)
    try:
        migrate.downgrade(engine, module_migrations(settings, engine), target)
    finally:
        engine.dispose()


def read_password() -> str:
    """Read the password from stdin: prompt on a terminal, one line when piped."""
    if sys.stdin.isatty():
        password = getpass.getpass("Password: ")
        if getpass.getpass("Repeat password: ") != password:
            raise SystemExit("Passwords do not match")
    else:
        password = sys.stdin.readline().rstrip("\r\n")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise SystemExit(f"Password must be at least {MIN_PASSWORD_LENGTH} characters")
    return password


def create_user(
    settings: Settings, username: str, password: str, display_name: str | None = None
) -> None:
    """Create a user and their private space. The first user ever becomes the owner."""
    engine = make_engine(settings)
    try:
        with make_session_factory(engine)() as db:
            if db.scalar(select(User).where(User.username == username)):
                raise SystemExit(f"User {username!r} already exists")
            has_owner = db.scalar(select(User.id).where(User.role == "owner")) is not None
            user = User(
                username=username,
                password_hash=hash_password(password),
                display_name=display_name,
                role="adult" if has_owner else "owner",
            )
            db.add(user)
            db.flush()
            spaces.audit(db, "user_created", actor_id=None, subject_user_id=user.id)
            db.commit()
            spaces.ensure_personal_space(db, user)
    finally:
        engine.dispose()


def people(settings: Settings) -> list[str]:
    """One line per user: id, username, role, active."""
    engine = make_engine(settings)
    try:
        with make_session_factory(engine)() as db:
            users = db.scalars(select(User).order_by(User.id)).all()
            return [
                f"{u.id}\t{u.username}\t{u.role}\t{'active' if u.is_active else 'inactive'}"
                for u in users
            ]
    finally:
        engine.dispose()


def set_owner(settings: Settings, username: str) -> None:
    """Move the owner role: the old owner becomes an adult, then the new one the owner."""
    engine = make_engine(settings)
    try:
        with make_session_factory(engine)() as db:
            new = db.scalar(select(User).where(User.username == username))
            if new is None:
                raise SystemExit(f"No user {username!r}")
            if not new.is_active:
                raise SystemExit(f"User {username!r} is not active")
            old = db.scalar(select(User).where(User.role == "owner"))
            if old is not None and old.id == new.id:
                print(f"{username!r} is already the owner")
                return
            if old is not None:
                old.role = "adult"
                db.flush()  # the partial unique index allows one owner at a time
            new.role = "owner"
            db.flush()
            spaces.audit(
                db,
                "owner_changed",
                actor_id=None,
                subject_user_id=new.id,
                detail=None if old is None else f"from user {old.id}",
            )
            db.commit()
    finally:
        engine.dispose()


def _owner(db: Session) -> User:
    owner = db.scalar(select(User).where(User.role == "owner"))
    if owner is None:
        raise SystemExit("The Hub has no owner yet. Run `homehub create-user` first")
    return owner


def make_invite(settings: Settings, hours: int | None = None) -> str:
    """A one-time join link made by the owner; returns its path ``/join/<token>``."""
    ttl = timedelta(hours=hours if hours is not None else settings.invite_ttl_hours)
    engine = make_engine(settings)
    try:
        with make_session_factory(engine)() as db:
            _, token = invites.make_join(db, _owner(db), ttl)
            db.commit()
            return invites.link_path(token)
    finally:
        engine.dispose()


def make_reset_link(settings: Settings, username: str) -> str:
    """A one-time password-reset link for ``username``; returns its path."""
    engine = make_engine(settings)
    try:
        with make_session_factory(engine)() as db:
            target = db.scalar(select(User).where(User.username == username))
            if target is None:
                raise SystemExit(f"No user {username!r}")
            ttl = timedelta(hours=settings.reset_ttl_hours)
            _, token = invites.make_reset(db, _owner(db), target, ttl)
            db.commit()
            return invites.link_path(token)
    finally:
        engine.dispose()


def run_purge(settings: Settings) -> int:
    """Purge shared spaces archived more than 30 days ago; returns how many."""
    engine = make_engine(settings)
    try:
        modules = loaded_modules(settings, engine)
        return purge.purge_due(make_session_factory(engine), modules)
    except purge.PurgeError as exc:
        raise SystemExit(str(exc)) from None
    finally:
        engine.dispose()


def run_purge_user(settings: Settings, username: str, *, yes: bool) -> None:
    """Delete an inactive person for real. Without ``yes`` it only says what it would do."""
    engine = make_engine(settings)
    try:
        modules = loaded_modules(settings, engine)
        factory = make_session_factory(engine)
        if not yes:
            with factory() as db:
                user = purge.check_user(db, username)
                shared = len(purge.shared_memberships(db, user.id))
            hooks = [m.name for m in modules if m.spec.purge_user or m.spec.purge_space]
            print(
                f"Would delete user {username!r} (id {user.id}) for good: their private space, "
                f"their rows in {len(hooks)} module(s) ({', '.join(hooks) or 'none'}), links, "
                f"grants, sessions and Home layout. They leave {shared} shared space(s); "
                "the data there stays. Run again with --yes to do it."
            )
            raise SystemExit(2)
        purge.purge_user(factory, modules, username)
    except purge.PurgeError as exc:
        raise SystemExit(str(exc)) from None
    finally:
        engine.dispose()


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="homehub")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("migrate", help="apply core and module database migrations")
    sub.add_parser("serve", help="migrate, then run the web server")
    cu = sub.add_parser("create-user", help="create a user; the password is read from stdin")
    cu.add_argument("username")
    cu.add_argument("--display-name", default=None)
    sub.add_parser("people", help="list users: id, username, role, active")
    so = sub.add_parser("set-owner", help="make another user the owner")
    so.add_argument("username")
    dg = sub.add_parser("downgrade", help="downgrade a branch, e.g. core@core0002")
    dg.add_argument("target")
    inv = sub.add_parser("invite", help="print a one-time join link (/join/<token>)")
    inv.add_argument("--hours", type=int, default=None, help="valid for N hours (default 168)")
    rl = sub.add_parser("reset-link", help="print a one-time password-reset link")
    rl.add_argument("username")
    sub.add_parser("purge", help="delete shared spaces archived more than 30 days ago")
    pu = sub.add_parser("purge-user", help="delete an inactive person and their data for good")
    pu.add_argument("username")
    pu.add_argument("--yes", action="store_true", help="really delete (otherwise a dry run)")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO)
    settings = get_settings()
    if args.command == "migrate":
        run_migrations(settings)
    elif args.command == "serve":
        run_migrations(settings)
        uvicorn.run(
            "homehub.app:create_app_from_env",
            factory=True,
            host=settings.host,
            port=settings.port,
            # Off unless HUB_TRUSTED_PROXIES is set (uvicorn would otherwise trust 127.0.0.1).
            proxy_headers=bool(settings.trusted_proxies),
            forwarded_allow_ips=",".join(settings.trusted_proxies),
        )
    elif args.command == "create-user":
        if not USERNAME_PATTERN.fullmatch(args.username):
            raise SystemExit(
                "Username: 2 to 32 characters, lower-case letters, digits, '.', '_' or '-', "
                "starting with a letter or digit"
            )
        display = args.display_name.strip() if args.display_name else None
        if display is not None and not 1 <= len(display) <= 64:
            raise SystemExit("Display name must be 1 to 64 characters")
        create_user(settings, args.username, read_password(), display)
        print(f"Created user {args.username!r}")
    elif args.command == "people":
        for line in people(settings):
            print(line)
    elif args.command == "set-owner":
        set_owner(settings, args.username)
        print(f"{args.username!r} is now the owner")
    elif args.command == "downgrade":
        run_downgrade(settings, args.target)
    elif args.command == "invite":
        if args.hours is not None and args.hours < 1:
            raise SystemExit("--hours must be 1 or more")
        print(make_invite(settings, args.hours))
    elif args.command == "reset-link":
        print(make_reset_link(settings, args.username))
    elif args.command == "purge":
        print(run_purge(settings))
    elif args.command == "purge-user":
        run_purge_user(settings, args.username, yes=args.yes)
        print(f"Purged user {args.username!r}")
