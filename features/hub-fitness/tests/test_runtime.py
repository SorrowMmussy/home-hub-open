"""The fitness logic outside the web app: same answers and error codes."""

import ast
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fastapi.encoders import jsonable_encoder
from fastapi.testclient import TestClient
from homehub import migrate
from homehub.core.db import make_engine

import homehub_fitness
from homehub_fitness import MIGRATIONS
from homehub_fitness.runtime import Runtime
from homehub_fitness.schemas import ProfileIn
from homehub_fitness.services import members, plans, progress, today, workouts
from homehub_fitness.services import profile as profile_svc
from homehub_fitness.services.common import Ctx, FitnessError, require_profile
from tests.conftest import EXAMPLE, OTHER, TODAY, WEEK, Clock, login, make_settings

API = "/api/fitness"
PACKAGE = Path(homehub_fitness.__file__).parent


def test_runtime_builds_a_ctx_without_an_app(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    url = f"sqlite:///{tmp_path / 'hub.db'}"
    monkeypatch.setenv("HUB_DATABASE_URL", url)
    monkeypatch.setenv("HUB_FITNESS_PLAN_ITERATIONS", "60")
    engine = make_engine(make_settings(tmp_path, database_url=url))
    migrate.upgrade(engine, {"fitness": MIGRATIONS})
    engine.dispose()

    runtime = Runtime.from_env()
    assert runtime.config.plan_iterations == 60 and runtime.catalog.meta.catalog_version
    clock = Clock()
    with runtime.session_factory() as db:
        member = members.create_telegram(db, tg_user_id=111, display_name="Ann", now=clock.now)
        db.commit()
        ctx = runtime.ctx_for(db, member.id, today=TODAY, now=lambda: clock.now)
        assert (ctx.user_id, ctx.today, ctx.catalog) == (member.id, TODAY, runtime.catalog)
        with pytest.raises(FitnessError) as e:
            require_profile(ctx)
        assert (e.value.status, e.value.code, e.value.message) == (
            409, "no_profile", "Set up Fitness first",
        )  # fmt: skip
        body = profile_svc.setup(ctx, ProfileIn(**EXAMPLE))
        assert body["plans"] and body["program"]
        assert today.today(ctx, None)["profile"] is not None
        assert runtime.ctx_for(db, member.id).today  # today from HUB_FITNESS_TZ by default
    runtime.dispose()


def _program(ctx: Ctx) -> dict[str, Any]:
    require_profile(ctx)  # the route's profile dependency
    return workouts.get_program(ctx)


GETS: list[tuple[str, Callable[[Ctx], Any]]] = [
    ("/profile", profile_svc.get),
    ("/today", lambda ctx: today.today(ctx, None)),
    ("/progress", lambda ctx: progress.progress(ctx, "12w")),
    (f"/plans/{WEEK}", lambda ctx: plans.get_plan(ctx, require_profile(ctx), WEEK)),
    ("/program", _program),
]


def test_same_answers_and_error_codes_as_the_api(
    app: Any, client: TestClient, clock: Clock, setup_user: Callable[..., dict[str, Any]]
) -> None:
    """The bot and the CLI call the services through a Runtime; the Hub through the API."""
    setup_user()
    runtime: Runtime = app.state.fitness_runtime
    with runtime.session_factory() as db:
        alice = runtime.ctx_for(db, 1, today=clock.today, now=lambda: clock.now)
        for path, call in GETS:
            assert jsonable_encoder(call(alice)) == client.get(API + path).json(), path
    login(client, OTHER)
    for path, call in GETS:
        r = client.get(API + path)
        with runtime.session_factory() as db:
            bob = runtime.ctx_for(db, 2, today=clock.today, now=lambda: clock.now)
            try:
                got: Any = {"status": 200, "body": jsonable_encoder(call(bob))}
            except FitnessError as e:
                got = {"status": e.status, "body": {"detail": {"code": e.code,
                                                               "message": e.message}}}  # fmt: skip
        assert got == {"status": r.status_code, "body": r.json()}, path


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            found.add(node.module)
    return found


def _offenders(folder: str, banned: tuple[str, ...]) -> list[str]:
    return [
        f"{p.relative_to(PACKAGE)}: {m}"
        for p in sorted((PACKAGE / folder).rglob("*.py"))
        for m in sorted(_imports(p))
        if any(m == b or m.startswith(b + ".") for b in banned)
    ]


def test_services_and_engine_do_not_import_fastapi() -> None:
    """Services and engine run in the bot and the CLI too: no web framework in them."""
    web = ("fastapi", "starlette", "homehub_fitness.api")
    assert _offenders("services", web) == []
    assert _offenders("engine", (*web, "homehub_fitness.services", "homehub_fitness.bot")) == []
    assert _offenders("services", ("homehub_fitness.bot",)) == []
