"""The widget's whole contract: it registers, it works, people stay apart, purge cleans up."""

from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from homehub.app import create_app
from homehub.core.purge import purge_space
from homehub.testing import add_user, assert_no_raw_sql, client_for, personal_space, snapshot
from homehub.testing.isolation import IsolationCase, run_isolation

import homehub_hello
from tests.conftest import API, EP, make_app, make_settings


def test_register_declares_the_rules_and_mounts_the_routes(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    [module] = app.state.modules
    assert (module.name, module.migrations) == ("hello", homehub_hello.MIGRATIONS)
    spec = module.spec
    assert (spec.access, spec.spaces) == ("all", "personal")
    assert spec.purge_space is homehub_hello.purge_space
    assert API in app.openapi()["paths"]


def test_the_hub_runs_without_the_widget(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, modules_disabled=["hello"])
    with TestClient(create_app(settings, eps=[EP])) as client:
        assert client.get("/api/health").status_code == 200
        assert client.get(API).status_code == 404


def test_add_and_list_notes(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    add_user(app, "zoe", role="owner")
    with client_for(app, "zoe") as zoe:
        assert zoe.get(API).json() == []
        first = zoe.post(API, json={"text": "  buy milk "})
        assert first.status_code == 201
        assert first.json()["text"] == "buy milk"
        zoe.post(API, json={"text": "call mum"})
        assert [n["text"] for n in zoe.get(API).json()] == ["call mum", "buy milk"]
        assert zoe.post(API, json={"text": "   "}).status_code == 422
        assert zoe.post(API, json={"text": "x" * 201}).status_code == 422


def test_logged_out_gets_nothing(tmp_path: Path) -> None:
    with TestClient(make_app(tmp_path)) as client:
        assert client.get(API).status_code == 401


# The core's isolation kit walks every route of the widget with two people ("ann" and "bob").
# A new route is walked too, so add it to `bodies` (and `seed`/`mutate`) when you add one.


def seed(client: TestClient, tag: str) -> dict[str, Any]:
    response = client.post(API, json={"text": f"note {tag}"})
    assert response.status_code == 201
    return {}  # ids the routes' path parameters need; this widget has none


def mutate(client: TestClient, ids: dict[str, Any]) -> None:
    assert client.post(API, json={"text": "another"}).status_code == 201


def test_two_people_never_see_each_others_notes(tmp_path: Path) -> None:
    case = IsolationCase(
        module="hello",
        make_app=make_app,
        seed=seed,
        mutate=mutate,
        bodies={("POST", API): {"text": "x"}},
    )
    run_isolation(case, tmp_path)


def test_no_raw_sql() -> None:
    # Raw SQL would skip the core's space guard; only migrations may use it.
    assert_no_raw_sql(Path(homehub_hello.__file__).parent)


def test_purge_deletes_one_persons_notes_only(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    add_user(app, "zoe", role="owner")
    add_user(app, "ann")
    with client_for(app, "zoe") as zoe, client_for(app, "ann") as ann:
        seed(zoe, "ZOE")
        seed(ann, "ANN")
    zoe_space, ann_space = personal_space(app, "zoe"), personal_space(app, "ann")
    kept = snapshot(app, zoe_space)
    assert all(snapshot(app, ann_space).values())
    purge_space(app.state.session_factory, app.state.modules, ann_space)
    assert snapshot(app, ann_space) == {table: [] for table in kept}
    assert snapshot(app, zoe_space) == kept
