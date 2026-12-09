"""The kit catches every planted bug of the fake module, and passes on the clean one."""

from importlib.metadata import EntryPoint
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from homehub import migrate
from homehub.app import create_app
from homehub.core.db import make_engine
from homehub.modules import GROUP
from homehub.testing import add_user, client_for
from homehub.testing.isolation import IsolationCase, run_isolation, run_shared
from tests.conftest import make_settings
from tests.fake_scoped_module import PREFIX
from tests.fake_scoped_module.case import AGENT, make_app, make_case

NOTES = f"GET {PREFIX}/notes"


def fails(run: object, case: IsolationCase, tmp_path: Path, *needles: str) -> str:
    assert callable(run)
    with pytest.raises(AssertionError) as info:
        run(case, tmp_path)
    message = str(info.value)
    for needle in needles:
        assert needle in message, message
    return message


def test_clean_module_passes_both_runs(tmp_path: Path) -> None:
    run_isolation(make_case(), tmp_path / "private")
    run_shared(make_case(), tmp_path / "shared")


def test_unscoped_list_fails_reads(tmp_path: Path) -> None:
    message = fails(run_isolation, make_case("unscoped_list"), tmp_path, "reads interfere", NOTES)
    assert "ANN-91c4" not in message and "shopping" not in message  # no row values


def test_count_all_fails_reads(tmp_path: Path) -> None:
    fails(run_isolation, make_case("count_all"), tmp_path, "reads interfere", f"GET {PREFIX}/count")


def test_get_by_id_fails_foreign_ids(tmp_path: Path) -> None:
    fails(
        run_isolation,
        make_case("get_by_id"),
        tmp_path,
        "foreign ids",
        f"GET {PREFIX}/notes/{{note_id}} answered 200",
    )


def test_bulk_delete_fails_writes(tmp_path: Path) -> None:
    message = fails(
        run_isolation,
        make_case("bulk_delete"),
        tmp_path,
        "writes interfere",
        "fakescoped_notes: 2 rows before, 1 after",
    )
    assert "chores" not in message


def test_foreign_parent_fails_foreign_bodies(tmp_path: Path) -> None:
    fails(
        run_isolation,
        make_case("foreign_parent"),
        tmp_path,
        "foreign ids",
        f"POST {PREFIX}/lines answered 201 to a body with ann's ids",
    )


def test_new_route_fails_census(tmp_path: Path) -> None:
    route = f"POST {PREFIX}/notes/{{note_id}}/archive"
    fails(run_isolation, make_case("new_route"), tmp_path, "census", route, "neither walked")
    fails(run_shared, make_case("new_route"), tmp_path / "s", "census", route)


def test_stale_exemption_fails_census(tmp_path: Path) -> None:
    exempt = {AGENT: "agent token", ("GET", f"{PREFIX}/gone"): "removed long ago"}
    fails(
        run_isolation, make_case(exempt=exempt), tmp_path, "census", f"GET {PREFIX}/gone", "stale"
    )


def test_unknown_module_and_missing_seed_key_fail_census(tmp_path: Path) -> None:
    fails(run_isolation, make_case(module="nope"), tmp_path / "a", "'nope' is not loaded")
    fails(
        run_isolation,
        make_case(param_keys={("DELETE", f"{PREFIX}/notes/{{note_id}}"): {"note_id": "nope"}}),
        tmp_path / "b",
        "census",
        f"DELETE {PREFIX}/notes/{{note_id}}: path parameter {{note_id}} needs key 'nope'",
    )
    seed = make_case().seed
    fails(
        run_isolation,
        make_case(seed=lambda c, t: {k: v for k, v in seed(c, t).items() if k != "line_id"}),
        tmp_path / "c",
        "{line_id}",
    )


def test_nondeterministic_seed_fails(tmp_path: Path) -> None:
    seed = make_case().seed
    calls: list[int] = []

    def drifting(client: TestClient, tag: str) -> dict[str, object]:
        calls.append(1)
        if len(calls) == 2:  # world 2, bob: one extra note shifts every id
            client.post(f"{PREFIX}/notes", json={"title": tag})
        return seed(client, tag)

    fails(run_isolation, make_case(seed=drifting), tmp_path, "seed is not deterministic")


def test_seed_must_fill_every_table(tmp_path: Path) -> None:
    def notes_only(client: TestClient, tag: str) -> dict[str, object]:
        r = client.post(f"{PREFIX}/notes", json={"title": tag})
        return {"note_id": r.json()["id"], "done_id": r.json()["id"], "line_id": 1}

    fails(run_isolation, make_case(seed=notes_only), tmp_path, "fakescoped_note_lines")


def test_viewer_write_fails_shared_step_4(tmp_path: Path) -> None:
    run_isolation(make_case("viewer_write"), tmp_path / "private")  # private spaces are fine
    fails(
        run_shared,
        make_case("viewer_write"),
        tmp_path / "shared",
        "viewer is not read-only",
        f"PATCH {PREFIX}/notes/{{note_id}} answered 200",
    )


def test_ignores_header_fails_shared_step_2(tmp_path: Path) -> None:
    run_isolation(make_case("ignores_header"), tmp_path / "private")
    fails(
        run_shared,
        make_case("ignores_header"),
        tmp_path / "shared",
        "cat (not an active member) reaches the space",
        f"GET {PREFIX}/count answered 200",
    )


def test_private_leak_fails_shared_step_3(tmp_path: Path) -> None:
    run_isolation(make_case("private_leak"), tmp_path / "private")
    message = fails(
        run_shared,
        make_case("private_leak"),
        tmp_path / "shared",
        "the space's tag shows up in ann's private answers",
        NOTES,
    )
    assert "shopping" not in message


def test_cached_member_fails_shared_step_5(tmp_path: Path) -> None:
    run_isolation(make_case("cached_member"), tmp_path / "private")
    fails(
        run_shared,
        make_case("cached_member"),
        tmp_path / "shared",
        "bob (removed) still reaches the space",
        f"{NOTES} answered 200",
    )


def test_shared_needs_a_shared_module(tmp_path: Path) -> None:
    def plain(folder: Path) -> FastAPI:
        settings = make_settings(folder)
        engine = make_engine(settings)
        migrate.upgrade(engine)
        engine.dispose()
        return create_app(
            settings, eps=[EntryPoint("fake", "tests.fake_module:register_open", GROUP)]
        )

    fails(run_shared, make_case(module="fake", make_app=plain), tmp_path, "spaces='shared'")
    fails(run_shared, make_case(module="nope"), tmp_path / "b", "not loaded")


def test_agent_route(tmp_path: Path) -> None:
    """The exempt route: an agent token only, never a login."""
    app = make_app()(tmp_path)
    add_user(app, "zoe", role="owner")
    add_user(app, "ann")
    ann = client_for(app, "ann")
    assert ann.get(AGENT[1]).status_code in (401, 503)
