"""Home layout with a space per widget; byte-compatible without one."""

from pathlib import Path

import pytest

from homehub.core import spaces
from homehub.core.models import HomeLayout, User
from tests.test_family_api_support import Hub

URL = "/api/home/layout"
BUDGET = {"id": "budget:budget-summary"}
TASKS = {"id": "tasks:tasks-summary"}


@pytest.fixture
def hub(tmp_path: Path) -> Hub:
    hub = Hub(tmp_path)
    hub.add_user("ana")
    hub.add_user("zed")
    return hub


def shared_space(hub: Hub, manager: str, *invited: str, accept: bool = True) -> int:
    with hub.factory() as db:
        maker = db.get_one(User, hub.user(manager).id)
        ids = [hub.user(name).id for name in invited]
        space = spaces.create_shared(db, maker, "Home", ids)
        if accept:
            for user_id in ids:
                spaces.accept(db, space.id, db.get_one(User, user_id))
        return space.id


def stored(hub: Hub, username: str) -> object:
    with hub.factory() as db:
        row = db.get(HomeLayout, hub.user(username).id)
        return None if row is None else row.widgets


def test_old_bodies_answer_byte_for_byte_as_before(hub: Hub) -> None:
    ana = hub.login("ana")
    assert ana.get(URL).content == b'{"widgets":[]}'
    r = ana.put(URL, json={"widgets": [TASKS, BUDGET]})
    expected = b'{"widgets":[{"id":"tasks:tasks-summary"},{"id":"budget:budget-summary"}]}'
    assert r.content == expected
    assert ana.get(URL).content == expected
    assert stored(hub, "ana") == [TASKS, BUDGET]
    # An explicit null is the same as leaving it out.
    assert ana.put(
        URL, json={"widgets": [{"id": "tasks:tasks-summary", "space_id": None}]}
    ).content == (b'{"widgets":[{"id":"tasks:tasks-summary"}]}')


def test_a_widget_pinned_to_my_shared_space(hub: Hub) -> None:
    sid = shared_space(hub, "ana")
    ana = hub.login("ana")
    body = {"widgets": [BUDGET, {"id": BUDGET["id"], "space_id": sid}]}
    r = ana.put(URL, json=body)
    assert r.status_code == 200
    assert r.json() == body
    assert ana.get(URL).json() == body
    assert stored(hub, "ana") == body["widgets"]


def test_the_same_pair_twice_is_refused(hub: Hub) -> None:
    sid = shared_space(hub, "ana")
    ana = hub.login("ana")
    pinned = {"id": BUDGET["id"], "space_id": sid}
    assert ana.put(URL, json={"widgets": [pinned, pinned]}).status_code == 422
    assert ana.put(URL, json={"widgets": [BUDGET, BUDGET]}).status_code == 422


def test_my_private_space_is_accepted(hub: Hub) -> None:
    ana = hub.login("ana")
    private = ana.get("/api/auth/me").json()["spaces"][0]["id"]
    assert ana.put(URL, json={"widgets": [{**BUDGET, "space_id": private}]}).status_code == 200


@pytest.mark.parametrize("which", ["foreign", "invited", "archived", "private", "missing"])
def test_a_space_i_am_not_active_in_is_422(hub: Hub, which: str) -> None:
    if which == "foreign":
        sid = shared_space(hub, "zed")
    elif which == "invited":
        sid = shared_space(hub, "zed", "ana", accept=False)
    elif which == "archived":
        sid = shared_space(hub, "ana")
        hub.login("ana").delete(f"/api/spaces/{sid}")
    elif which == "private":
        with hub.factory() as db:
            found = spaces.personal_space_id(db, hub.user("zed").id)
            assert found is not None
            sid = found
    else:
        sid = 9999
    ana = hub.login("ana")
    ana.put(URL, json={"widgets": [TASKS]})
    r = ana.put(URL, json={"widgets": [{**BUDGET, "space_id": sid}]})
    assert r.status_code == 422
    assert stored(hub, "ana") == [TASKS]


@pytest.mark.parametrize("value", [0, -1, "x", 2**63, 1.5])
def test_space_id_shape(hub: Hub, value: object) -> None:
    r = hub.login("ana").put(URL, json={"widgets": [{**BUDGET, "space_id": value}]})
    assert r.status_code == 422


def test_after_leaving_the_space_the_entry_is_gone_from_get(hub: Hub) -> None:
    sid = shared_space(hub, "zed", "ana")
    ana = hub.login("ana")
    pinned = {**BUDGET, "space_id": sid}
    assert ana.put(URL, json={"widgets": [TASKS, pinned]}).status_code == 200
    assert ana.delete(f"/api/spaces/{sid}/members/{hub.user('ana').id}").status_code == 204
    assert ana.get(URL).content == b'{"widgets":[{"id":"tasks:tasks-summary"}]}'
    assert stored(hub, "ana") == [TASKS, pinned]  # the row is not rewritten
