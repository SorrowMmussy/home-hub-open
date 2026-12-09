"""The walk: every route a module registered, two people, two worlds, and a readable report.

A module supplies an :class:`IsolationCase` (a seed, its writes and a few bodies);
:func:`run_isolation` proves private spaces stay apart and :func:`run_shared` proves shared spaces
are seen by their active members only and stay read-only for viewers. The core's own
``tests/fake_scoped_module/case.py`` is a small complete example.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping, Sequence
from contextlib import ExitStack
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from fastapi import FastAPI
from sqlalchemy import select

from homehub.core import spaces
from homehub.core.models import Space, User
from homehub.testing import (
    add_user,
    client_for,
    grant,
    personal_space,
    route_census,
    share,
    snapshot,
)
from homehub.testing._walk import (
    SAFE,
    Answers,
    Route,
    call,
    contains,
    decode,
    diff,
    fail,
    json_or_none,
    name,
    params_of,
    snapshot_changes,
)

if TYPE_CHECKING:
    from fastapi.testclient import TestClient
    from httpx import Response

__all__ = ["IsolationCase", "run_isolation", "run_shared"]

BOB_TAG = "BOB-7f3a"
ANN_TAG = "ANN-91c4"
SHARED_TAG = "SHARED-5d2e"
SPACE_HEADER = "X-Hub-Space"
NOT_FOUND = {"detail": "space_not_found"}
READ_ONLY = {"detail": "read_only"}


def _identity(value: Any) -> Any:
    return value


@dataclass
class IsolationCase:
    """What a module tells the kit. See the module docstring for an example."""

    module: str
    # A fresh app on a new database inside the given folder, migrated, the module loaded, no users.
    make_app: Callable[[Path], FastAPI]
    # (logged-in client, tag) -> path parameter values. API only; `tag` in every free-text
    # field; at least one row in every table the snapshot covers.
    seed: Callable[[TestClient, str], dict[str, Any]]
    # Calls every unsafe route on the caller's own ids, the "apply to all" ones included.
    mutate: Callable[[TestClient, dict[str, Any]], None]
    # A valid JSON body per unsafe route for the foreign-id walk; None = no body.
    bodies: Mapping[tuple[str, str], Any] = field(default_factory=dict)
    # (METHOD, path, make(own_ids, foreign_ids) -> body): bodies carrying another person's ids.
    foreign_bodies: Sequence[tuple[str, str, Callable[[dict[str, Any], dict[str, Any]], Any]]] = ()
    # Route -> why the walk skips it (agent token, public link, file upload). Each needs a test.
    exempt: Mapping[tuple[str, str], str] = field(default_factory=dict)
    query: Mapping[tuple[str, str], Mapping[str, Any]] = field(default_factory=dict)
    # Route -> {path parameter name: key in the seed's dict}. Default: the name is the key.
    param_keys: Mapping[tuple[str, str], Mapping[str, str]] = field(default_factory=dict)
    headers: Mapping[str, str] = field(default_factory=dict)  # sent with every call
    scrub: Callable[[Any], Any] = _identity  # drop volatile fields before comparing
    # (app, username) -> dump; default: snapshot() of the person's private space.
    snapshot: Callable[[FastAPI, str], Any] | None = None
    foreign_ok: Collection[int] = (404,)  # statuses allowed for another person's ids


# ---------------------------------------------------------------------------------------------
# Building blocks


class _Walk:
    """The census of one app: which routes are walked, and how their parameters are filled."""

    def __init__(self, case: IsolationCase, app: FastAPI) -> None:
        self.case = case
        census = route_census(app, case.module)
        if not census:
            raise AssertionError(f"census: module {case.module!r} registered no routes")
        lines: list[str] = []
        for route in sorted(set(case.exempt) - census):
            lines.append(f"{name(route)} is exempt but does not exist (stale exemption)")
        self.routes = sorted(census - set(case.exempt))
        for route in self.routes:
            if route[0] not in SAFE and route not in case.bodies:
                lines.append(f"{name(route)} is neither walked (no entry in bodies) nor exempt")
        for label, keys in (
            ("bodies", set(case.bodies)),
            ("query", set(case.query)),
            ("param_keys", set(case.param_keys)),
            ("foreign_bodies", {(m, p) for m, p, _ in case.foreign_bodies}),
        ):
            for route in sorted(keys - census):
                lines.append(f"{name(route)} is in {label} but does not exist")
        if lines:
            raise fail(f"census of module {case.module!r} failed:", lines)
        self.gets = [r for r in self.routes if r[0] == "GET"]
        self.unsafe = [r for r in self.routes if r[0] not in SAFE]

    def check_keys(self, ids: Mapping[str, Any]) -> None:
        if not isinstance(ids, Mapping):
            raise AssertionError("census: seed must return a dict of path parameter values")
        missing = [
            f"{name(route)}: path parameter {{{param}}} needs key {key!r} from seed"
            for route in self.routes
            for param, key in self.keys(route).items()
            if key not in ids
        ]
        if missing:
            raise fail("census: a walked route has a path parameter seed does not return:", missing)

    def keys(self, route: Route) -> dict[str, str]:
        mapping = self.case.param_keys.get(route, {})
        return {p: mapping.get(p, p) for p in params_of(route[1])}

    def values(self, route: Route, ids: Mapping[str, Any]) -> dict[str, Any]:
        return {p: ids[key] for p, key in self.keys(route).items()}

    def send(self, client: TestClient, route: Route, ids: Mapping[str, Any]) -> Response:
        body = self.case.bodies.get(route) if route[0] not in SAFE else None
        return call(
            client, route, self.values(route, ids), body=body, query=self.case.query.get(route)
        )

    def record(
        self, client: TestClient, ids: Mapping[str, Any], markers: Sequence[str] = ()
    ) -> tuple[Answers, dict[str, list[Route]]]:
        """Every walked GET: (status, scrubbed answer); and which raw answers hold a marker."""
        answers: Answers = {}
        hits: dict[str, list[Route]] = {m: [] for m in markers}
        for route in self.gets:
            r = self.send(client, route, ids)
            answers[route] = (r.status_code, self.case.scrub(decode(r)))
            for marker in markers:
                if marker.encode() in r.content:
                    hits[marker].append(route)
        return answers, hits


def _compare(title: str, expected: Answers, got: Answers) -> None:
    lines = []
    for route in sorted(expected):
        (s1, v1), (s2, v2) = expected[route], got[route]
        if s1 != s2:
            lines.append(f"{name(route)}: status {s1} != {s2}")
        elif v1 != v2:
            lines.append(f"{name(route)}: {diff(v1, v2)}")
    if lines:
        raise fail(title, lines)


def _no_server_errors(title: str, answers: Answers) -> None:
    bad = [f"{name(r)} answered {s}" for r, (s, _) in sorted(answers.items()) if s >= 500]
    if bad:
        raise fail(title, bad)


def _people(app: FastAPI, case: IsolationCase, adults: Sequence[str]) -> None:
    add_user(app, "zoe", role="owner")
    module = next(m for m in app.state.modules if m.name == case.module)
    for username in adults:
        add_user(app, username)
        if module.spec.access == "grant":
            grant(app, username, case.module)


def _client(
    stack: ExitStack, app: FastAPI, username: str, headers: Mapping[str, str]
) -> TestClient:
    """A logged-in client, entered (one event loop for all its calls, not one per call)."""
    client = stack.enter_context(client_for(app, username))
    client.headers.update(dict(headers))
    return client


def _clone(stack: ExitStack, client: TestClient, headers: Mapping[str, str]) -> TestClient:
    """The same login with other default headers (no second login)."""
    from fastapi.testclient import TestClient

    other = stack.enter_context(TestClient(client.app, raise_server_exceptions=False))
    other.cookies.update(client.cookies)
    other.headers.update(dict(headers))
    return other


def _private(case: IsolationCase, app: FastAPI, username: str) -> Any:
    if case.snapshot is not None:
        return case.snapshot(app, username)
    return snapshot(app, personal_space(app, username))


def _check_seed(case: IsolationCase, dump: Any, answers: Answers, tag: str) -> None:
    """The seed must have left a row in every table and written its tag somewhere."""
    if case.snapshot is None and isinstance(dump, Mapping):
        empty = sorted(table for table, rows in dump.items() if not rows)
        if empty:
            raise fail("seed left tables empty (it must fill every scoped table):", empty)
    if not contains(dump, tag) and not any(contains(v, tag) for _, v in answers.values()):
        raise AssertionError(f"seed wrote its tag {tag!r} into no row and no GET answer")


# ---------------------------------------------------------------------------------------------
# Private spaces


def run_isolation(case: IsolationCase, tmp_path: Path) -> None:
    """Prove that ``ann`` and ``bob`` cannot read, find or change each other's private rows."""
    with ExitStack() as stack:
        _run_isolation(case, tmp_path, stack)


def _run_isolation(case: IsolationCase, tmp_path: Path, stack: ExitStack) -> None:
    # World 1: bob alone has data.
    app1 = case.make_app(tmp_path / "w1")
    walk = _Walk(case, app1)
    _people(app1, case, ["ann", "bob"])
    bob1 = _client(stack, app1, "bob", case.headers)
    ids1 = case.seed(bob1, BOB_TAG)
    walk.check_keys(ids1)
    r1, _ = walk.record(bob1, ids1)
    _no_server_errors("GET routes fail on the person's own data:", r1)

    # World 2: bob seeds first (same ids), then ann.
    app2 = case.make_app(tmp_path / "w2")
    _Walk(case, app2)
    _people(app2, case, ["ann", "bob"])
    bob = _client(stack, app2, "bob", case.headers)
    ann = _client(stack, app2, "ann", case.headers)
    bob_ids = case.seed(bob, BOB_TAG)
    if bob_ids != ids1:
        changed = sorted(k for k in {*ids1, *bob_ids} if ids1.get(k) != bob_ids.get(k))
        raise AssertionError(f"seed is not deterministic: keys {changed} differ between worlds")
    ann_ids = case.seed(ann, ANN_TAG)
    walk.check_keys(ann_ids)
    before = _private(case, app2, "ann")
    ann_before, _ = walk.record(ann, ann_ids)
    _check_seed(case, before, ann_before, ANN_TAG)

    # Reads do not interfere.
    r2, hits = walk.record(bob, bob_ids, [ANN_TAG])
    _compare("reads interfere: bob's answers change when ann has data:", r1, r2)
    if hits[ANN_TAG]:
        routes = map(name, hits[ANN_TAG])
        raise fail("reads interfere: ann's tag shows up in bob's answers:", routes)

    # Foreign ids: bob uses ann's ids in paths, then in bodies.
    ok = set(case.foreign_ok)
    bad: list[str] = []
    for route in walk.routes:
        if walk.values(route, bob_ids) == walk.values(route, ann_ids):
            continue
        # Every parameter that differs takes ann's value; the others are the same anyway.
        r = walk.send(bob, route, ann_ids)
        if r.status_code not in ok:
            bad.append(f"{name(route)} answered {r.status_code} with ann's ids")
    for method, path, make in case.foreign_bodies:
        route = (method, path)
        r = call(bob, route, walk.values(route, bob_ids), body=make(bob_ids, ann_ids))
        if not 400 <= r.status_code < 500:
            bad.append(f"{name(route)} answered {r.status_code} to a body with ann's ids")
    if bad:
        raise fail("foreign ids: bob reaches ann's rows:", bad)

    # Writes do not interfere.
    case.mutate(bob, bob_ids)
    after = _private(case, app2, "ann")
    changes = snapshot_changes(before, after)
    if changes:
        raise fail("writes interfere: bob's calls changed ann's rows:", changes)

    # The other way round: ann's answers did not move.
    ann_after, _ = walk.record(ann, ann_ids)
    _compare("writes interfere: ann's answers changed after bob's calls:", ann_before, ann_after)


# ---------------------------------------------------------------------------------------------
# Shared spaces


def _closed(walk: _Walk, client: TestClient, ids: Mapping[str, Any]) -> list[str]:
    bad = []
    for route in walk.routes:
        r = walk.send(client, route, ids)
        if r.status_code != 404 or json_or_none(r) != NOT_FOUND:
            bad.append(f"{name(route)} answered {r.status_code}")
    return bad


def _set_role(app: FastAPI, space_id: int, manager: str, username: str, role: str | None) -> None:
    with app.state.session_factory() as db:
        space = db.get(Space, space_id)
        actor = db.scalar(select(User).where(User.username == manager))
        user = db.scalar(select(User).where(User.username == username))
        if space is None or actor is None or user is None:
            raise AssertionError("shared: the space or its people are gone")
        if role is None:
            spaces.remove_member(db, space, actor, user.id)
        else:
            spaces.set_member_role(db, space, actor, user.id, role)


def run_shared(case: IsolationCase, tmp_path: Path) -> None:
    """Prove a shared space is seen by its active members only and is read-only for a viewer."""
    with ExitStack() as stack:
        _run_shared(case, tmp_path, stack)


def _run_shared(case: IsolationCase, tmp_path: Path, stack: ExitStack) -> None:
    app = case.make_app(tmp_path / "shared")
    route_census(app, case.module)  # fails clearly when the module is not loaded
    module = next(m for m in app.state.modules if m.name == case.module)
    if module.spec.spaces != "shared":
        raise AssertionError(f"module {case.module!r} does not declare spaces='shared'")
    walk = _Walk(case, app)
    people = ["ann", "bob", "cat", "dan"]
    _people(app, case, people)
    space_id = share(app, "ann", ["bob"])
    with app.state.session_factory() as db:
        space = db.get(Space, space_id)
        ann_user = db.scalar(select(User).where(User.username == "ann"))
        dan_user = db.scalar(select(User).where(User.username == "dan"))
        if space is None or ann_user is None or dan_user is None:
            raise AssertionError("shared: the space or its people are gone")
        spaces.add_member(db, space, ann_user, dan_user.id)  # invited, never accepts
    headers = {**case.headers, SPACE_HEADER: str(space_id)}
    inside = {u: _client(stack, app, u, headers) for u in people}
    outside = {u: _clone(stack, inside[u], case.headers) for u in people}

    private_before = {u: _private(case, app, u) for u in ["zoe", *people]}
    ids = case.seed(inside["ann"], SHARED_TAG)
    walk.check_keys(ids)
    shared_seeded = snapshot(app, space_id)

    # 1. Members see the same.
    ann_answers, _ = walk.record(inside["ann"], ids)
    _no_server_errors("GET routes fail in the shared space:", ann_answers)
    _check_seed(case, shared_seeded, ann_answers, SHARED_TAG)
    bob_answers, _ = walk.record(inside["bob"], ids)
    _compare("shared: bob (member) does not see what ann sees:", ann_answers, bob_answers)

    # 2. A stranger and an invited person who has not accepted see nothing.
    for username in ("cat", "dan"):
        bad = _closed(walk, inside[username], ids)
        if bad:
            raise fail(f"shared: {username} (not an active member) reaches the space:", bad)
    changes = snapshot_changes(shared_seeded, snapshot(app, space_id))
    if changes:
        raise fail("shared: calls by non-members changed the space:", changes)

    # 3. Without the header nobody sees the shared rows, and the private spaces hold none.
    for username, client in outside.items():
        _, hits = walk.record(client, ids, [SHARED_TAG])
        if hits[SHARED_TAG]:
            raise fail(
                f"shared: the space's tag shows up in {username}'s private answers:",
                map(name, hits[SHARED_TAG]),
            )
    for username, dump in private_before.items():
        now = _private(case, app, username)
        if contains(now, SHARED_TAG) or now != dump:
            raise fail(
                f"shared: {username}'s private space got rows from the shared seed:",
                snapshot_changes(dump, now) or ["the tag occurs in the private rows"],
            )

    # 4. A viewer reads as before and cannot write.
    _set_role(app, space_id, "ann", "bob", "viewer")
    viewer_answers, _ = walk.record(inside["bob"], ids)
    _compare("shared: bob as viewer reads other answers:", bob_answers, viewer_answers)
    held = snapshot(app, space_id)
    bad = []
    for route in walk.unsafe:
        r = walk.send(inside["bob"], route, ids)
        if r.status_code != 403 or json_or_none(r) != READ_ONLY:
            bad.append(f"{name(route)} answered {r.status_code}")
    if bad:
        raise fail("shared: bob as viewer is not read-only:", bad)
    changes = snapshot_changes(held, snapshot(app, space_id))
    if changes:
        raise fail("shared: bob as viewer changed the space:", changes)

    # 5. A removed member sees nothing.
    _set_role(app, space_id, "ann", "bob", None)
    bad = _closed(walk, inside["bob"], ids)
    if bad:
        raise fail("shared: bob (removed) still reaches the space:", bad)
