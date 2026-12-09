"""A body the models refuse answers 422 with ``type``, ``loc`` and ``msg`` only.

FastAPI's own handler echoes the input back. Python's JSON parser takes ``NaN`` and ``Infinity``,
the response encoder refuses them, so such a body used to answer 500. Raw bytes are sent on
purpose: ``json=`` would refuse to encode NaN in the client and prove nothing.
"""

from collections.abc import Iterator
from importlib.metadata import EntryPoint
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from httpx import Response

from homehub import migrate
from homehub.app import create_app, validation_detail
from homehub.core.db import make_engine, make_session_factory
from homehub.core.models import User
from homehub.core.security import hash_password
from tests.conftest import PASSWORD, USERNAME, make_settings

FAKE = EntryPoint("fake", "tests.fake_module:register_open", "homehub.modules")
JSON = {"content-type": "application/json"}
LAYOUT = "/api/home/layout"
AMOUNT = "/api/fake/amount"


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    settings = make_settings(tmp_path)
    engine = make_engine(settings)
    migrate.upgrade(engine)
    with make_session_factory(engine)() as db:
        db.add(User(username=USERNAME, password_hash=hash_password(PASSWORD)))
        db.commit()
    engine.dispose()
    with TestClient(create_app(settings, eps=[FAKE]), raise_server_exceptions=False) as c:
        r = c.post("/api/auth/login", json={"username": USERNAME, "password": PASSWORD})
        assert r.status_code == 200
        yield c


def assert_clean_422(r: Response, *bad: str) -> list[dict[str, Any]]:
    assert r.status_code == 422, r.text
    detail = r.json()["detail"]
    assert isinstance(detail, list) and detail
    for error in detail:
        assert set(error) == {"type", "loc", "msg"}
        assert isinstance(error["msg"], str) and error["msg"]
    for word in ("input", "ctx", "url", *bad):
        assert word not in r.text
    return detail


def test_core_route_nan_body_is_422(client: TestClient) -> None:
    r = client.put(LAYOUT, content=b'{"widgets": NaN}', headers=JSON)
    detail = assert_clean_422(r, "NaN", "nan")
    assert detail[0]["loc"] == ["body", "widgets"]
    assert client.get(LAYOUT).json() == {"widgets": []}


@pytest.mark.parametrize(
    "raw", [b'{"amount": NaN}', b'{"amount": -Infinity}', b'{"amount": [NaN, Infinity]}']
)
def test_module_route_nan_or_infinity_is_422(client: TestClient, raw: bytes) -> None:
    r = client.post(AMOUNT, content=raw, headers=JSON)
    detail = assert_clean_422(r, "NaN", "Infinity", "inf")
    assert detail[0]["loc"] == ["body", "amount"]


def test_module_route_valid_body_still_works(client: TestClient) -> None:
    r = client.post(AMOUNT, content=b'{"amount": 12.5}', headers=JSON)
    assert (r.status_code, r.json()) == (200, {"amount": 12.5})


def test_normal_validation_error_keeps_a_readable_msg(client: TestClient) -> None:
    r = client.put(LAYOUT, content=b'{"widgets": "x"}', headers=JSON)
    detail = assert_clean_422(r)
    assert detail == [
        {"type": "list_type", "loc": ["body", "widgets"], "msg": "Input should be a valid list"}
    ]


def test_body_is_not_echoed_back(client: TestClient) -> None:
    """The input is gone from the answer, so a secret typed into a wrong field is not mirrored."""
    r = client.post(AMOUNT, content=b'{"amount": "hunter2-secret"}', headers=JSON)
    assert_clean_422(r, "hunter2-secret")


def test_broken_json_uses_the_same_shape(client: TestClient) -> None:
    r = client.put(LAYOUT, content=b'{"widgets": [', headers=JSON)
    detail = assert_clean_422(r)
    assert detail[0]["type"] == "json_invalid"
    assert detail[0]["loc"][0] == "body"


def test_validation_detail_keeps_three_fields() -> None:
    errors = [
        {
            "type": "greater_than_equal",
            "loc": ("body", "items", 0, "amount"),
            "msg": "Input should be greater than or equal to 0",
            "input": float("nan"),
            "ctx": {"ge": 0},
            "url": "https://errors.pydantic.dev/",
        }
    ]
    assert validation_detail(errors) == [
        {
            "type": "greater_than_equal",
            "loc": ["body", "items", 0, "amount"],
            "msg": "Input should be greater than or equal to 0",
        }
    ]
