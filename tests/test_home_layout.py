from pathlib import Path
from typing import Any

import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import delete, inspect, select, text

from homehub import migrate
from homehub.api.home import MAX_WIDGETS
from homehub.app import create_app
from homehub.core.db import make_engine
from homehub.core.models import HomeLayout, User
from homehub.core.security import hash_password
from tests.conftest import PASSWORD, USERNAME, make_settings

URL = "/api/home/layout"
BUDGET = {"id": "budget:budget-summary"}
TASKS = {"id": "tasks:tasks-summary"}


def login(client: TestClient, username: str = USERNAME) -> None:
    body = {"username": username, "password": PASSWORD}
    assert client.post("/api/auth/login", json=body).status_code == 200


def add_user(client: TestClient, username: str) -> None:
    with client.app.state.session_factory() as db:  # type: ignore[attr-defined]
        db.add(User(username=username, password_hash=hash_password(PASSWORD)))
        db.commit()


def test_layout_requires_login(client: TestClient) -> None:
    assert client.get(URL).status_code == 401
    assert client.put(URL, json={"widgets": [BUDGET]}).status_code == 401
    login(client)
    assert client.get(URL).json() == {"widgets": []}  # the anonymous PUT saved nothing


def test_new_user_starts_with_an_empty_home(client: TestClient) -> None:
    login(client)
    response = client.get(URL)
    assert response.status_code == 200
    assert response.json() == {"widgets": []}


def test_put_saves_the_widgets_in_order(client: TestClient) -> None:
    login(client)
    saved = client.put(URL, json={"widgets": [TASKS, BUDGET]})
    assert saved.status_code == 200
    assert saved.json() == {"widgets": [TASKS, BUDGET]}
    assert client.get(URL).json() == {"widgets": [TASKS, BUDGET]}

    # A second PUT replaces the list (reorder, then remove everything).
    assert client.put(URL, json={"widgets": [BUDGET, TASKS]}).status_code == 200
    assert client.get(URL).json() == {"widgets": [BUDGET, TASKS]}
    assert client.put(URL, json={"widgets": []}).status_code == 200
    assert client.get(URL).json() == {"widgets": []}


def test_ids_the_server_has_never_heard_of_are_stored(client: TestClient) -> None:
    # Widgets are registered by the web build, so the server checks the shape only.
    login(client)
    unknown = {"id": "not-installed:some-widget"}
    assert client.put(URL, json={"widgets": [unknown]}).status_code == 200
    assert client.get(URL).json() == {"widgets": [unknown]}


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"widgets": None},
        {"widgets": "budget:budget-summary"},
        {"widgets": ["budget:budget-summary"]},
        {"widgets": [{}]},
        {"widgets": [{"id": 7}]},
        {"widgets": [{"id": ""}]},
        {"widgets": [{"id": "budget-summary"}]},
        {"widgets": [{"id": ":budget-summary"}]},
        {"widgets": [{"id": "budget:summary:extra"}]},
        {"widgets": [{"id": "budget:<script>"}]},
        {"widgets": [{"id": "budget:a b"}]},
        {"widgets": [{"id": "budget:" + "a" * 65}]},
        {"widgets": [{"id": "budget:budget-summary", "size": "huge"}]},
        {"widgets": [BUDGET, BUDGET]},
        {"widgets": [BUDGET], "theme": "dark"},
        {"widgets": [{"id": f"demo:w{i}"} for i in range(MAX_WIDGETS + 1)]},
    ],
)
def test_put_rejects_invalid_layouts(client: TestClient, body: dict[str, Any]) -> None:
    login(client)
    assert client.put(URL, json={"widgets": [TASKS]}).status_code == 200
    assert client.put(URL, json=body).status_code == 422
    assert client.get(URL).json() == {"widgets": [TASKS]}  # the saved layout is untouched


def test_put_accepts_the_maximum_number_of_widgets(client: TestClient) -> None:
    login(client)
    widgets = [{"id": f"demo:w{i}"} for i in range(MAX_WIDGETS)]
    assert client.put(URL, json={"widgets": widgets}).status_code == 200
    assert client.get(URL).json() == {"widgets": widgets}


def test_layouts_are_per_user(client: TestClient) -> None:
    add_user(client, "bob")
    login(client)
    assert client.put(URL, json={"widgets": [BUDGET]}).status_code == 200

    bob = TestClient(client.app)  # same app, its own cookie jar
    login(bob, "bob")
    assert bob.get(URL).json() == {"widgets": []}
    assert bob.put(URL, json={"widgets": [TASKS]}).status_code == 200
    assert bob.get(URL).json() == {"widgets": [TASKS]}

    assert client.get(URL).json() == {"widgets": [BUDGET]}


def test_layout_is_deleted_with_its_user(client: TestClient) -> None:
    login(client)
    assert client.put(URL, json={"widgets": [BUDGET]}).status_code == 200
    with client.app.state.session_factory() as db:  # type: ignore[attr-defined]
        db.execute(delete(User).where(User.username == USERNAME))
        db.commit()
        assert db.scalars(select(HomeLayout)).all() == []


def test_existing_users_start_empty_after_the_upgrade(tmp_path: Path) -> None:
    # A database from before this feature (core0001) with a user in it, then the upgrade.
    settings = make_settings(tmp_path)
    engine = make_engine(settings)
    command.upgrade(migrate.make_config(engine, {}), "core0001")
    assert "core_home_layouts" not in inspect(engine).get_table_names()
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO core_users (username, password_hash, is_active, created_at) "
                "VALUES (:u, :h, 1, '2026-11-01 00:00:00')"
            ),
            {"u": USERNAME, "h": hash_password(PASSWORD)},
        )

    migrate.upgrade(engine)
    assert "core_home_layouts" in inspect(engine).get_table_names()
    with engine.connect() as conn:
        assert conn.execute(select(HomeLayout)).all() == []  # no pre-filled layout for anyone
    engine.dispose()

    with TestClient(create_app(settings, eps=[])) as c:
        assert c.get(URL).status_code == 401
        login(c)
        assert c.get(URL).json() == {"widgets": []}
