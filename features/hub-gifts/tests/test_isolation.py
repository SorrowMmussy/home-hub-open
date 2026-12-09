"""Two users, one Hub: Sam must not read, edit or delete anything of Alex's.

The suite walks the owner router itself, so a route added later is covered (or fails here)
without anyone remembering to write a test for it.
"""

import re
from typing import Any

from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from homehub.core.deps import current_user

from homehub_gifts.router import owned_calendar_dep, owned_person_dep, router
from tests.conftest import API, make_calendar, patch_door, picture, upload

NOT_FOUND = {"detail": "Not Found"}
# Routes without a calendar or a person in the path: the user's own lists and settings, and
# package data.
COLLECTION_ROUTES = {
    f"{API}/calendars",
    f"{API}/idea-seeds",
    f"{API}/birthdays",
    f"{API}/birthdays/settings",
    f"{API}/people",
}
PERSON = {"name": "Robin", "group": "family", "birth_day": 20, "birth_month": 12}


def owner_routes() -> list[APIRoute]:
    routes = [route for route in router.routes if isinstance(route, APIRoute)]
    assert len(routes) == len(router.routes)
    return routes


def dependency_calls(route: APIRoute) -> set[Any]:
    seen: set[Any] = set()
    stack = list(route.dependant.dependencies)
    while stack:
        dependant = stack.pop()
        seen.add(dependant.call)
        stack.extend(dependant.dependencies)
    return seen


def calls(routes: list[APIRoute]) -> list[tuple[str, str]]:
    """Every (method, path template), with the destructive ones last and the deepest first."""
    pairs = [(method, route.path) for route in routes for method in sorted(route.methods or ())]
    return sorted(pairs, key=lambda pair: (pair[0] == "DELETE", -len(pair[1]), pair))


def test_every_route_needs_a_session_and_calendar_routes_check_the_owner() -> None:
    routes = owner_routes()
    assert len(routes) >= 20
    for route in routes:
        used = dependency_calls(route)
        assert current_user in used, f"{route.path} has no session check"
        if "{calendar_id}" in route.path:
            assert owned_calendar_dep in used, f"{route.path} skips owned_calendar"
        elif "{person_id}" in route.path:
            assert owned_person_dep in used, f"{route.path} skips owned_person"
        else:
            assert route.path in COLLECTION_ROUTES, f"unexpected collection route {route.path}"
    # Nothing in this router may be addressed by a bare door, photo, idea or year.
    for route in routes:
        params = set(re.findall(r"{(\w+)}", route.path))
        if "person_id" in params:
            assert params <= {"person_id", "year"}
            continue
        assert params <= {"calendar_id", "day", "photo_id", "idea_id"}
        if params:
            assert "calendar_id" in params


def test_nothing_is_reachable_without_a_session(alex: TestClient, anon: TestClient) -> None:
    """There is no link, no token and no public page any more: every route wants a session."""
    cid = make_calendar(alex)["id"]
    for method, template in calls(owner_routes()):
        path = template.format(
            calendar_id=cid, day=1, photo_id=1, idea_id=1, person_id=1, year=2026
        )
        assert anon.request(method, path, json={}).status_code == 401, f"{method} {template}"
    for gone in (f"{API}/open/{'x' * 43}", f"{API}/o/{'x' * 43}", f"{API}/o/assets/index.js"):
        assert anon.get(gone).status_code == 404
    for gone in ("share-link", "preview", "preview/page", "reactions", "readiness"):
        assert alex.get(f"{API}/calendars/{cid}/{gone}").status_code == 404


def test_sam_gets_the_same_404_on_every_route_of_alexs_calendar(
    alex: TestClient, sam: TestClient
) -> None:
    cid = make_calendar(alex)["id"]
    photo_id = upload(alex, cid, picture(), day=1).json()["id"]
    patch_door(alex, cid, 1, gift_name="Scarf", price_cents=2500, notes="top shelf")
    idea_id = alex.post(f"{API}/calendars/{cid}/ideas", json={"text": "A tea pot"}).json()["id"]
    snapshot = alex.get(f"{API}/calendars/{cid}").json()
    ideas = alex.get(f"{API}/calendars/{cid}/ideas").json()
    sams_own = make_calendar(sam, title="Sam's own")["id"]
    sams_idea = sam.post(f"{API}/calendars/{sams_own}/ideas", json={"text": "Mine"}).json()["id"]

    walked = calls([route for route in owner_routes() if "{calendar_id}" in route.path])
    assert len(walked) >= 13

    def fill(template: str, calendar_id: int) -> str:
        return template.format(calendar_id=calendar_id, day=1, photo_id=photo_id, idea_id=idea_id)

    for method, template in walked:
        bodies: list[dict[str, Any]] = [
            {"json": {}},
            {"content": picture()},
            {"json": {"day": 1}},
            {"json": {"text": "x"}},
            {"json": {"a": 5, "b": 6}},
        ]
        for body in bodies:
            theirs = sam.request(method, fill(template, cid), params={"day": 1}, **body)
            assert theirs.status_code == 404, f"{method} {template} -> {theirs.status_code}"
            assert theirs.json() == NOT_FOUND
            # A calendar that does not exist answers exactly the same: no "it exists" signal.
            missing = sam.request(method, fill(template, 987654), params={"day": 1}, **body)
            assert (missing.status_code, missing.json()) == (404, NOT_FOUND)

    # Sam's own calendar with Alex's photo and idea ids: also nothing.
    for method in ("GET", "DELETE"):
        crossed = sam.request(method, f"{API}/calendars/{sams_own}/photos/{photo_id}")
        assert (crossed.status_code, crossed.json()) == (404, NOT_FOUND)
    assert sam.delete(f"{API}/calendars/{sams_own}/ideas/{idea_id}").status_code == 404
    crossed = sam.post(f"{API}/calendars/{sams_own}/ideas/{idea_id}/use", json={"day": 1})
    assert (crossed.status_code, crossed.json()) == (404, NOT_FOUND)
    # And the other way round: Alex's calendar cannot be written through Sam's idea.
    assert (
        alex.post(f"{API}/calendars/{cid}/ideas/{sams_idea}/use", json={"day": 2}).status_code
        == 404
    )
    stolen = sam.patch(f"{API}/calendars/{sams_own}/doors/1", json={"photo_id": photo_id})
    unknown = sam.patch(f"{API}/calendars/{sams_own}/doors/1", json={"photo_id": 987654})
    assert stolen.status_code == unknown.status_code == 422
    assert stolen.json() == unknown.json()

    # Nothing of Alex's moved: same calendar, same days, same ideas, same photo.
    assert alex.get(f"{API}/calendars/{cid}").json() == snapshot
    assert alex.get(f"{API}/calendars/{cid}/ideas").json() == ideas
    assert alex.get(f"{API}/calendars/{cid}/photos/{photo_id}").status_code == 200

    # The walk was real: the same requests from the owner reach the routes.
    for method, template in walked:
        body = (
            {"day": 1}
            if template.endswith("/use")
            else {"a": 5, "b": 6}
            if template.endswith("/swap")
            else {"text": "x"}
        )
        mine = alex.request(method, fill(template, cid), params={"day": 1}, json=body)
        assert mine.status_code not in (401, 404), f"{method} {template} -> {mine.status_code}"
    assert alex.get(f"{API}/calendars/{cid}").status_code == 404  # the last call deleted it


def test_sam_gets_the_same_404_on_every_route_of_alexs_person(
    alex: TestClient, sam: TestClient
) -> None:
    """The Birthdays list: a spouse must never find their own gift, or that they are on a list."""
    pid = alex.post(f"{API}/people", json=PERSON | {"ideas": "A surprise trip"}).json()["id"]
    assert alex.patch(f"{API}/people/{pid}/years/2026", json={"gift": "Scarf"}).status_code == 200
    snapshot = alex.get(f"{API}/birthdays").json()
    sams_own = sam.post(f"{API}/people", json=PERSON | {"name": "Sam's own"}).json()["id"]
    assert sams_own != pid

    walked = calls([route for route in owner_routes() if "{person_id}" in route.path])
    assert len(walked) == 3
    for method, template in walked:
        bodies: list[dict[str, Any]] = [
            {},
            {"name": "x"},
            {"bought": True},
            {"gift": "x"},
            {"gift_on": False},
        ]
        for body in bodies:
            for year in (2026, 2027, 10**20):
                theirs = sam.request(method, template.format(person_id=pid, year=year), json=body)
                assert theirs.status_code == 404, f"{method} {template} -> {theirs.status_code}"
                assert theirs.json() == NOT_FOUND
                # A person that does not exist answers exactly the same.
                missing = sam.request(
                    method, template.format(person_id=987654, year=year), json=body
                )
                assert (missing.status_code, missing.json()) == (404, NOT_FOUND)

    # Sam's list and settings show nothing of Alex's, and Alex's did not move.
    theirs = sam.get(f"{API}/birthdays").json()
    assert [p["id"] for p in theirs["people"]] == [sams_own]
    assert "Scarf" not in sam.get(f"{API}/birthdays").text
    assert sam.patch(f"{API}/birthdays/settings", json={"window_days": 5}).status_code == 200
    assert alex.get(f"{API}/birthdays").json() == snapshot

    # The walk was real: the same requests from the owner reach the routes.
    for method, template in walked:
        mine = alex.request(method, template.format(person_id=pid, year=2026), json={})
        assert mine.status_code in (200, 204), f"{method} {template} -> {mine.status_code}"
    assert alex.get(f"{API}/birthdays").json()["people"] == []  # the last call deleted them


def test_lists_and_creates_are_scoped_to_the_user(alex: TestClient, sam: TestClient) -> None:
    mine = make_calendar(alex, title="Alex's")
    assert sam.get(f"{API}/calendars").json() == []
    theirs = make_calendar(sam, title="Sam's")
    assert [c["id"] for c in alex.get(f"{API}/calendars").json()] == [mine["id"]]
    assert [c["id"] for c in sam.get(f"{API}/calendars").json()] == [theirs["id"]]
    assert sam.get(f"{API}/calendars/{theirs['id']}").status_code == 200
    assert sam.get(f"{API}/calendars/{mine['id']}").status_code == 404


HUGE = 10**20  # wider than any database integer (SQLite and Postgres stop at 2**63 - 1)


def test_ids_too_big_for_the_database_are_a_404_not_a_500(alex: TestClient) -> None:
    """A number the database cannot even hold must answer like any missing id."""
    cid = make_calendar(alex)["id"]
    walked = calls([route for route in owner_routes() if "{calendar_id}" in route.path])
    for method, template in walked:
        ids = {"calendar_id": cid, "day": 1, "photo_id": 1, "idea_id": 1}
        cases = [{**ids, "calendar_id": HUGE}]
        cases += [
            {**ids, key: HUGE} for key in ("day", "photo_id", "idea_id") if f"{{{key}}}" in template
        ]
        body = {"day": 1} if template.endswith("/use") else {}
        for case in cases:
            response = alex.request(method, template.format(**case), params={"day": 1}, json=body)
            assert (response.status_code, response.json()) == (404, NOT_FOUND), (
                f"{method} {template} {case}"
            )
    for value in (HUGE, 2**63, -(2**63) - 1):
        patched = alex.patch(f"{API}/calendars/{cid}/doors/1", json={"photo_id": value})
        assert patched.status_code == 422
    assert alex.get(f"{API}/calendars/{cid}").status_code == 200


def test_person_ids_and_years_too_big_for_the_database_are_a_404(alex: TestClient) -> None:
    pid = alex.post(f"{API}/people", json=PERSON).json()["id"]
    walked = calls([route for route in owner_routes() if "{person_id}" in route.path])
    for method, template in walked:
        cases = [{"person_id": HUGE, "year": 2026}, {"person_id": -1, "year": 2026}]
        if "{year}" in template:
            cases += [{"person_id": pid, "year": HUGE}, {"person_id": pid, "year": -HUGE}]
        for case in cases:
            response = alex.request(method, template.format(**case), json={})
            assert (response.status_code, response.json()) == (404, NOT_FOUND), (
                f"{method} {template} {case}"
            )
    assert [p["id"] for p in alex.get(f"{API}/birthdays").json()["people"]] == [pid]
