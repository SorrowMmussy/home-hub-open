from fastapi.testclient import TestClient

from homehub.core.config import Settings


def test_health_needs_no_auth_and_leaks_nothing(client: TestClient, settings: Settings) -> None:
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert str(settings.database_url.get_secret_value()) not in response.text
