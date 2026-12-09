import threading
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from homehub_status.models import Report, State
from homehub_status.service import StatusService, format_uptime, worst
from tests.conftest import NOW, Clock, bearer, component, iso, report


def push(client: TestClient, *components: dict[str, object]) -> None:
    r = client.post("/api/status/report", json=report(*components), headers=bearer())
    assert r.status_code == 204


def test_empty_state_before_any_report(logged_in: TestClient) -> None:
    body = logged_in.get("/api/status").json()
    assert body["overall"] == "unknown"
    assert body["message"] == "No report has arrived yet. Reports usually come every few minutes."
    assert (body["reported_at"], body["source"]) == (None, None)
    assert [c["id"] for c in body["components"]] == ["hub"]


def test_output_shape(logged_in: TestClient, clock: Clock) -> None:
    push(logged_in, component("nas"))
    clock.now += timedelta(minutes=1)
    body = logged_in.get("/api/status").json()
    assert set(body) == {"overall", "message", "reported_at", "source", "components"}
    assert body["overall"] == "operational"
    assert body["message"] is None
    assert body["source"] == "collector"
    assert body["reported_at"] == "2026-11-24T23:20:00Z"  # when the Hub received it
    nas = body["components"][0]
    assert nas == {
        "id": "nas",
        "group": "Infrastructure",
        "name": "NAS",
        "state": "operational",
        "summary": "Up 2 days · load 0.5",
        "metrics": [{"label": "RAM", "value": "2.5 / 8 GB"}],
        "checked_at": "2026-11-24T23:19:58Z",
    }


def test_hub_component(logged_in: TestClient) -> None:
    hub = logged_in.get("/api/status").json()["components"][0]
    assert hub == {
        "id": "hub",
        "group": "Services",
        "name": "Home Hub",
        "state": "operational",
        "summary": "Version 1.2.3, up 1 d 2 h 3 min",
        "metrics": [
            {"label": "Version", "value": "1.2.3"},
            {"label": "Uptime", "value": "1 d 2 h 3 min"},
        ],
        "checked_at": "2026-11-24T23:20:00Z",
    }


def test_group_order_follows_the_report(logged_in: TestClient) -> None:
    push(
        logged_in,
        component("nas", group="Infrastructure"),
        component("jobs", group="Automation"),
        component("tasks", group="Services"),
        component("vpn", group="Network"),
        component("disk", group="Infrastructure"),
    )
    got = [(c["group"], c["id"]) for c in logged_in.get("/api/status").json()["components"]]
    assert got == [
        ("Infrastructure", "nas"),
        ("Automation", "jobs"),
        ("Services", "tasks"),
        ("Services", "hub"),
        ("Network", "vpn"),
        ("Infrastructure", "disk"),
    ]


def test_services_group_is_added_last_when_not_reported(logged_in: TestClient) -> None:
    push(logged_in, component("nas"), component("vpn", group="Network"))
    got = [c["id"] for c in logged_in.get("/api/status").json()["components"]]
    assert got == ["nas", "vpn", "hub"]


def test_stale_component_becomes_unknown_and_keeps_metrics(
    logged_in: TestClient, clock: Clock
) -> None:
    old = iso(NOW - timedelta(minutes=20, seconds=30))
    push(logged_in, component("nas"), component("vpn", state="outage", checked_at=old))
    body = logged_in.get("/api/status").json()
    ts = body["components"][1]
    assert ts["state"] == "unknown"
    assert ts["summary"] == "No report for 20 min"
    assert ts["metrics"] == [{"label": "RAM", "value": "2.5 / 8 GB"}]
    assert body["components"][0]["state"] == "operational"
    assert body["overall"] == "unknown"


def test_staleness_edge_is_15_minutes(logged_in: TestClient, clock: Clock) -> None:
    push(logged_in, component("nas", checked_at=iso(NOW)))
    clock.now = NOW + timedelta(minutes=15)
    assert logged_in.get("/api/status").json()["components"][0]["state"] == "operational"
    clock.now += timedelta(seconds=1)
    nas = logged_in.get("/api/status").json()["components"][0]
    assert (nas["state"], nas["summary"]) == ("unknown", "No report for 15 min")


def test_dead_collector_turns_everything_reported_unknown(
    logged_in: TestClient, clock: Clock
) -> None:
    push(logged_in, component("nas"), component("vpn", state="degraded"))
    clock.now += timedelta(hours=2)
    body = logged_in.get("/api/status").json()
    states = {c["id"]: c["state"] for c in body["components"]}
    assert states == {"nas": "unknown", "vpn": "unknown", "hub": "operational"}
    assert body["overall"] == "unknown"
    assert body["components"][0]["summary"] == "No report for 120 min"


def test_future_checked_at_counts_as_fresh(logged_in: TestClient) -> None:
    push(logged_in, component("nas", checked_at=iso(NOW + timedelta(minutes=1))))
    assert logged_in.get("/api/status").json()["components"][0]["state"] == "operational"


def test_timezone_offsets_are_normalised_to_utc(logged_in: TestClient) -> None:
    push(logged_in, component("nas", checked_at="2026-11-25T00:19:58+01:00"))
    nas = logged_in.get("/api/status").json()["components"][0]
    assert (nas["checked_at"], nas["state"]) == ("2026-11-24T23:19:58Z", "operational")


@pytest.mark.parametrize(
    ("states", "expected"),
    [
        (["operational", "operational"], "operational"),
        (["operational", "degraded"], "degraded"),
        (["degraded", "outage", "operational"], "outage"),
        (["operational", "unknown"], "unknown"),
        (["unknown", "degraded"], "degraded"),
        (["unknown", "outage"], "outage"),
        ([], "unknown"),
    ],
)
def test_worst(states: list[State], expected: State) -> None:
    assert worst(states) == expected


def test_overall_through_the_api(logged_in: TestClient) -> None:
    push(logged_in, component("a"), component("b", state="degraded"))
    assert logged_in.get("/api/status").json()["overall"] == "degraded"
    push(logged_in, component("a", state="outage"), component("b", state="degraded"))
    assert logged_in.get("/api/status").json()["overall"] == "outage"


def test_post_to_get_path_not_allowed(logged_in: TestClient) -> None:
    assert logged_in.post("/api/status", json={}).status_code == 405


def test_store_is_thread_safe(service: StatusService) -> None:
    reports = [Report.model_validate(report(component(f"c{i}"))) for i in range(20)]
    threads = [threading.Thread(target=service.store, args=(r,)) for r in reports]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    ids = [c.id for c in service.get().components]
    assert len(ids) == 2 and ids[1] == "hub"


@pytest.mark.parametrize(
    ("seconds", "text"),
    [(0, "0 min"), (59, "0 min"), (5 * 60, "5 min"), (3600, "1 h"), (86400 + 60, "1 d 1 min")],
)
def test_uptime_leaves_out_zero_parts(seconds: float, text: str) -> None:
    assert format_uptime(seconds) == text
