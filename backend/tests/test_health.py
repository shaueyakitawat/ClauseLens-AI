"""Health endpoint, startup resilience, and pending route tests."""

from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.main import create_app


def test_health_endpoint_works() -> None:
    app = create_app()
    client = TestClient(app)

    response = client.get("/api/health")
    assert response.status_code == 200
    data = response.json()

    assert data["service"] == "ClauseLens AI"
    assert data["version"] == "1.0.0"
    assert data["status"] == "ok"
    assert "environment" in data
    assert isinstance(data["ai_provider_configured"], bool)
    assert "llm_api_key" not in data
    assert "api_key" not in data


def test_incomplete_ai_config_allows_startup(monkeypatch) -> None:
    # Provide partial credentials (provider without API key or model), isolated from local .env.
    partial_settings = Settings(
        _env_file=None,
        llm_provider="gemini",
        llm_api_key=None,
        gemini_api_key=None,
        llm_model=None,
    )
    assert partial_settings.ai_provider_configured is False

    import app.api.routes.health as health_route

    monkeypatch.setattr(health_route, "get_settings", lambda: partial_settings)
    app = create_app()
    client = TestClient(app)
    response = client.get("/api/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["ai_provider_configured"] is False
    assert data["ai_provider_verified"] is False


def test_missing_review_endpoints_return_404() -> None:
    app = create_app()
    client = TestClient(app)

    assert client.get("/api/reviews/rev-does-not-exist").status_code == 404
    assert client.get("/api/reviews/rev-does-not-exist/trace").status_code == 404
    assert client.get("/api/reviews/rev-does-not-exist/summary").status_code == 404
    assert client.get("/api/reviews/rev-does-not-exist/preview").status_code == 404
    assert (
        client.patch(
            "/api/reviews/rev-does-not-exist/findings/f-1",
            json={"action": "ACCEPT"},
        ).status_code
        == 404
    )
    assert (
        client.post(
            "/api/reviews/rev-does-not-exist/export",
            json={"format": "docx"},
        ).status_code
        == 404
    )
    assert (
        client.post(
            "/api/reviews/rev-does-not-exist/simulate",
            json={"changes": [{"rule_id": "R006", "constraint_id": "R006_C1", "value": 45}]},
        ).status_code
        == 404
    )
