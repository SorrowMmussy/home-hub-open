"""The isolation test kit: helpers every module's test suite uses to prove it keeps people apart.

Ships with the core, so a module imports it from the installed ``homehub``. It does not import
``pytest``; ``fastapi.testclient`` (which needs ``httpx``) is imported inside the functions that
use it. Failures are ``AssertionError`` whose message names routes, tables and counts, never row
values. The walk itself is in :mod:`homehub.testing.isolation`.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from fastapi import FastAPI
from fastapi.routing import iter_route_contexts
from sqlalchemy import Engine, Table, inspect, select
from sqlalchemy.orm import Session, sessionmaker

from homehub.core import gate, spaces
from homehub.core.models import User
from homehub.core.scope import SpaceScoped, unscoped_session
from homehub.core.security import hash_password
from homehub.testing._walk import Route, call, fail, json_or_none, name, params_of

if TYPE_CHECKING:
    from fastapi.testclient import TestClient

__all__ = [
    "PASSWORD",
    "add_user",
    "assert_gated",
    "assert_no_raw_sql",
    "client_for",
    "grant",
    "personal_space",
    "route_census",
    "share",
    "snapshot",
]

PASSWORD = "correct horse battery"  # noqa: S105  (the test password, public on purpose)
FORBIDDEN = {"detail": "module_forbidden"}
_cached_hash: str | None = None  # Argon2 is slow by design: hash PASSWORD once per process


def _password_hash(password: str) -> str:
    global _cached_hash
    if password != PASSWORD:
        return hash_password(password)
    if _cached_hash is None:
        _cached_hash = hash_password(PASSWORD)
    return _cached_hash


def _factory(app: FastAPI) -> sessionmaker[Session]:
    factory: sessionmaker[Session] = app.state.session_factory
    return factory


def _user(db: Session, username: str) -> User:
    user = db.scalar(select(User).where(User.username == username))
    if user is None:
        raise AssertionError(f"no user named {username!r}; make it with add_user()")
    return user


def add_user(app: FastAPI, username: str, *, role: str = "adult", password: str = PASSWORD) -> int:
    """Insert a person with ``role`` and their private space; returns the user id."""
    with _factory(app)() as db:
        user = User(username=username, password_hash=_password_hash(password), role=role)
        db.add(user)
        db.flush()
        spaces.ensure_personal_space(db, user)  # commits
        return user.id


def client_for(app: FastAPI, username: str, password: str = PASSWORD) -> TestClient:
    """A new TestClient (its own cookie jar) logged in through ``POST /api/auth/login``.

    Server errors come back as 5xx answers (``raise_server_exceptions=False``), so the kit can
    name the route that failed.
    """
    from fastapi.testclient import TestClient

    client = TestClient(app, raise_server_exceptions=False)
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    if r.status_code != 200:
        raise AssertionError(f"login as {username!r} answered {r.status_code}")
    if client.get("/api/auth/me").status_code != 200:
        raise AssertionError(
            "the login cookie is not sent back: build the test app with cookie_secure=False"
        )
    return client


def personal_space(app: FastAPI, username: str) -> int:
    with _factory(app)() as db:
        user = _user(db, username)
        return spaces.ensure_personal_space(db, user).id


def share(
    app: FastAPI,
    manager: str,
    members: Sequence[str],
    *,
    name: str = "Home",
    roles: Mapping[str, str] | None = None,
    accept: bool = True,
) -> int:
    """A shared space made through ``homehub.core.spaces``; returns its id.

    ``manager`` makes it; ``members`` join as editors (``roles`` changes that per username) and
    are ``active`` unless ``accept=False`` (then they stay ``invited``).
    """
    with _factory(app)() as db:
        creator = _user(db, manager)
        others = [_user(db, username) for username in members]
        space = spaces.create_shared(db, creator, name, [u.id for u in others])
        for username, role in (roles or {}).items():
            spaces.set_member_role(db, space, creator, _user(db, username).id, role)
        if accept:
            for user in others:
                spaces.accept(db, space.id, user)
        return space.id


def grant(app: FastAPI, username: str, module: str) -> None:
    """Open a ``grant`` module to a person (as the owner, when there is one)."""
    with _factory(app)() as db:
        user = _user(db, username)
        owner = db.scalar(select(User.id).where(User.role == "owner"))
        gate.grant(db, user.id, module, owner if owner is not None else user.id)
        db.commit()


def _scoped_tables(engine: Engine) -> list[Table]:
    """Tables of every SpaceScoped model that exist in this database, by name."""
    present = set(inspect(engine).get_table_names())
    found: dict[str, Table] = {}
    stack: list[type] = list(SpaceScoped.__subclasses__())
    seen: set[type] = set()
    while stack:
        cls = stack.pop()
        if cls in seen:
            continue
        seen.add(cls)
        table = getattr(cls, "__table__", None)
        if isinstance(table, Table) and table.name in present:
            found.setdefault(table.name, table)
        stack.extend(cls.__subclasses__())
    return [found[key] for key in sorted(found)]


def snapshot(app: FastAPI, space_id: int) -> dict[str, list[tuple[Any, ...]]]:
    """Every SpaceScoped table: the rows of ``space_id``, raw values, by primary key.

    Reads through an unscoped session with Core selects.
    """
    factory = _factory(app)
    engine = factory.kw["bind"]
    out: dict[str, list[tuple[Any, ...]]] = {}
    with unscoped_session(factory) as db:
        for table in _scoped_tables(engine):
            order = list(table.primary_key.columns) or list(table.columns)
            rows = db.execute(
                select(table).where(table.c.space_id == space_id).order_by(*order)
            ).all()
            out[table.name] = [tuple(row) for row in rows]
    return out


def route_census(app: FastAPI, module: str) -> set[tuple[str, str]]:
    """``(METHOD, path template)`` of every route the module registered (no HEAD, OPTIONS)."""
    loaded = {m.name: m for m in getattr(app.state, "modules", [])}
    if module not in loaded:
        raise AssertionError(f"module {module!r} is not loaded (loaded: {sorted(loaded)})")
    census: set[tuple[str, str]] = set()
    for route in iter_route_contexts(list(loaded[module].routes)):
        # FastAPI >= 0.165 keeps an included router as one route; this walks into it. A Mount or
        # a websocket has no methods and is not walked.
        path, methods = route.path, route.methods
        if path is None or not methods:
            continue
        for method in methods:
            if method not in ("HEAD", "OPTIONS"):
                census.add((method, path))
    return census


_NEEDLES: dict[str, re.Pattern[str]] = {
    "text(": re.compile(r"(?<![\w])text\("),
    ".exec_driver_sql(": re.compile(re.escape(".exec_driver_sql(")),
    ".__table__": re.compile(re.escape(".__table__")),
    "sa.table(": re.compile(re.escape("sa.table(")),
    " table(": re.compile(r"(?<![\w.])table\("),
}


def assert_no_raw_sql(package_dir: Path, *, allow: Collection[str] = ()) -> None:
    """No raw SQL in a module's code outside any ``migrations`` folder.

    Looks for ``text(``, ``.exec_driver_sql(``, ``.__table__``, ``sa.table(`` and `` table(``
    (comment lines are skipped). ``allow`` holds ``"relative/path.py:needle"`` entries.
    """
    root = Path(package_dir)
    if not root.is_dir():
        raise AssertionError(f"{root} is not a folder")
    allowed = set(allow)
    hits: list[str] = []
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(root)
        if "migrations" in rel.parts[:-1] or any(p.startswith(".") for p in rel.parts):
            continue
        rel_name = rel.as_posix()
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if line.lstrip().startswith("#"):
                continue
            for needle, pattern in _NEEDLES.items():
                if pattern.search(line) and f"{rel_name}:{needle}" not in allowed:
                    hits.append(f"{rel_name}:{lineno}: {needle}")
    if hits:
        raise fail(f"raw SQL outside migrations/ ({len(hits)} hits):", hits)


def assert_gated(
    app: FastAPI,
    module: str,
    *,
    outsider: str,
    params: Mapping[str, Any] | None = None,
    exempt: Mapping[tuple[str, str], str] | None = None,
) -> None:
    """Every route of ``module`` that is not exempt answers ``403 module_forbidden`` to ``outsider``
    (a logged-in adult without a grant). Path parameters come from ``params`` (default 1)."""
    census = route_census(app, module)
    skip: Mapping[Route, str] = exempt or {}
    stale = sorted(set(skip) - census)
    if stale:
        raise fail("stale exemptions (no such route):", [name(r) for r in stale])
    given = params or {}
    bad: list[str] = []
    with client_for(app, outsider) as client:
        for route in sorted(census - set(skip)):
            values = {p: given.get(p, 1) for p in params_of(route[1])}
            r = call(client, route, values)
            if r.status_code != 403 or json_or_none(r) != FORBIDDEN:
                bad.append(f"{name(route)} answered {r.status_code}")
    if bad:
        raise fail(f"module {module!r} is not closed to {outsider!r}:", bad)
