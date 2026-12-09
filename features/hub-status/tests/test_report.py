from typing import Any

import pytest
from fastapi.testclient import TestClient

from homehub_status import MAX_BODY_BYTES
from homehub_status.service import StatusService
from tests.conftest import bearer, component, report


def post(client: TestClient, body: dict[str, Any]) -> int:
    r = client.post("/api/status/report", json=body, headers=bearer())
    return int(r.status_code)


@pytest.mark.parametrize(
    "bad",
    [
        {"id": "NAS"},
        {"id": "1nas"},
        {"id": "nas_box"},
        {"id": "a" * 33},
        {"id": "nas\n"},
        {"group": ""},
        {"group": "g" * 41},
        {"name": "   "},
        {"name": "n" * 41},
        {"state": "unknown"},
        {"state": "ok"},
        {"summary": "s" * 201},
        {"metrics": [{"label": "l", "value": "v"}] * 9},
        {"metrics": [{"label": "l" * 25, "value": "v"}]},
        {"metrics": [{"label": "", "value": "v"}]},
        {"metrics": [{"label": "l", "value": "v" * 61}]},
        {"metrics": [{"label": "l", "value": "v", "extra": 1}]},
        {"checked_at": "2026-11-24T23:19:58"},  # no timezone
        {"checked_at": "yesterday"},
        {"colour": "red"},
    ],
)
def test_component_limits(client: TestClient, service: StatusService, bad: dict[str, Any]) -> None:
    assert post(client, report(component(**bad))) == 422
    assert service.get().reported_at is None


def test_limits_at_the_edge_are_accepted(client: TestClient) -> None:
    edge = component(
        id="a" + "b" * 31,
        group="g" * 40,
        name="n" * 40,
        summary="s" * 200,
        metrics=[{"label": "l" * 24, "value": "v" * 60}] * 8,
    )
    assert post(client, report(edge)) == 204
    assert post(client, report(*[component(f"c{i}") for i in range(30)])) == 204


@pytest.mark.parametrize(
    "bad",
    [
        {"components": []},
        {"components": [component(f"c{i}") for i in range(31)]},
        {"components": [component("nas"), component("nas")]},
        {"source": ""},
        {"generated_at": "2026-11-24T23:20:00"},
        {"extra": True},
    ],
)
def test_report_limits(client: TestClient, bad: dict[str, Any]) -> None:
    assert post(client, report(**bad)) == 422


def test_missing_fields_and_bad_json_are_422(client: TestClient) -> None:
    assert post(client, {"source": "x"}) == 422
    r = client.post("/api/status/report", content=b"{not json", headers=bearer())
    assert r.status_code == 422


def test_body_over_64kb_is_413(client: TestClient, service: StatusService) -> None:
    body = b'{"source": "x", "pad": "' + b"x" * MAX_BODY_BYTES + b'"}'
    r = client.post("/api/status/report", content=body, headers=bearer())
    assert r.status_code == 413
    assert service.get().reported_at is None


def test_body_over_64kb_without_content_length_is_413(client: TestClient) -> None:
    def chunks() -> Any:
        for _ in range(70):
            yield b"x" * 1024

    r = client.post("/api/status/report", content=chunks(), headers=bearer())
    assert r.status_code == 413


def test_new_report_replaces_the_previous_one(client: TestClient, service: StatusService) -> None:
    assert post(client, report(component("nas"), component("vpn"))) == 204
    assert post(client, report(component("vpn", state="outage"), source="probe-2")) == 204
    status = service.get()
    assert status.source == "probe-2"
    assert [(c.id, c.state) for c in status.components] == [
        ("vpn", "outage"),
        ("hub", "operational"),
    ]


def test_text_is_trimmed(client: TestClient, service: StatusService) -> None:
    assert post(client, report(component(name="  NAS  ", summary=" fine "))) == 204
    nas = service.get().components[0]
    assert (nas.name, nas.summary) == ("NAS", "fine")


def test_reported_hub_is_replaced_by_the_hub_itself(
    client: TestClient, service: StatusService
) -> None:
    fake = component("hub", group="Services", state="outage", summary="from the probe")
    assert post(client, report(component("nas"), fake)) == 204
    hubs = [c for c in service.get().components if c.id == "hub"]
    assert len(hubs) == 1
    assert hubs[0].state == "operational"
