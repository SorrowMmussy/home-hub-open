"""Out-of-range input answers 422, never 500."""

import pytest
from fastapi.testclient import TestClient

API = "/api/fitness"
BIG = 2**64
SET = {"workout_exercise_id": 1, "set_index": 0, "done": True, "client_ts": 1}


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("GET", f"/workouts/{BIG}", None),
        ("PATCH", f"/workouts/1/exercises/{BIG}", {"note": "x"}),
        ("PATCH", f"/program/slots/{BIG}", {"sets": 3}),
        ("POST", f"/suggestions/{BIG}/dismiss", None),
        ("DELETE", f"/logs/2026-11-30/extras/{BIG}", None),
        (
            "PUT",
            "/logs/2026-11-30/lunch",
            {"status": "skipped", "client_id": "a", "client_ts": 2**63},
        ),
        ("PUT", "/workouts/1/sets/x", {**SET, "workout_exercise_id": BIG}),
        ("POST", "/workouts", {"date": "2026-11-30", "client_id": "w", "program_day_id": BIG}),
        ("POST", "/workouts", {"date": "9999-12-31", "client_id": "w"}),
        ("GET", "/workouts/plan?date=9999-12-31", None),
        ("GET", "/today?date=0001-01-01", None),
        ("PUT", "/logs/0001-01-01/lunch", {"status": "skipped", "client_id": "a", "client_ts": 1}),
        ("PUT", "/weights/9999-12-31", {"kg": 80}),
        ("POST", "/program/generate", {"starts_on": "0001-01-01"}),
        (
            "PUT",
            "/prices/salt",
            {"price_eur": 1, "amount": 1000, "unit": "g", "observed_on": "0001-01-01"},
        ),
    ],
)
def test_out_of_range_numbers_and_dates_are_422(
    ready: TestClient, method: str, path: str, body: dict[str, object] | None
) -> None:
    r = ready.request(method, API + path, json=body)
    assert r.status_code == 422, (method, path, r.status_code, r.text[:200])


def test_infinity_is_refused_and_the_export_stays_strict_json(ready: TestClient) -> None:
    """Infinity in checked_amount was stored and made the export invalid JSON (R7).

    (The 422 body echoing Infinity back is a core error-handler issue, so this checks the
    model directly.)"""
    import json

    from pydantic import ValidationError

    from homehub_fitness.schemas import ShoppingItemIn

    for raw in (
        '{"checked_amount": Infinity, "client_ts": 1}',
        '{"checked_amount": NaN, "client_ts": 1}',
    ):
        with pytest.raises(ValidationError):
            ShoppingItemIn.model_validate_json(raw)
    big = {"checked": True, "checked_amount": 1e300, "client_ts": 2}
    assert ready.put(f"{API}/shopping/2026-W49/items/salt", json=big).status_code == 422
    json.loads(ready.get(f"{API}/export").text, parse_constant=lambda c: pytest.fail(c))
