"""Local AI stays behind the provider interface. No cloud fallback."""

from pathlib import Path

from fastapi.testclient import TestClient

from watson.api.app import create_app
from watson.config import ROOT, Settings
from watson.services.ai.provider import LocalModelError, get_provider


def _settings(tmp_path: Path, provider: str = "ollama", url: str = "http://127.0.0.1:9") -> Settings:
    return Settings(
        host="127.0.0.1",
        port=8741,
        open_browser=False,
        database_path=tmp_path / "command.db",
        log_level="WARNING",
        root=ROOT,
        frontend_dist=tmp_path / "dist",
        config_files=[],
        ollama_url=url,
        ollama_model="",
        ai_provider=provider,
    )


def test_pipeline_does_not_embed_ollama_client():
    pipeline = (ROOT / "watson" / "services" / "ai" / "pipeline.py").read_text(encoding="utf-8")
    routes = (ROOT / "watson" / "api" / "routes.py").read_text(encoding="utf-8")
    assert "OllamaClient" not in pipeline
    assert "OllamaClient" not in routes
    assert "get_provider" in pipeline


def test_unknown_provider_is_refused_without_cloud_fallback(tmp_path: Path):
    settings = _settings(tmp_path, provider="openai")
    try:
        get_provider(settings)
        raise AssertionError("Unknown provider was accepted.")
    except LocalModelError as exc:
        assert exc.state == "refused"
        assert "Cloud AI" in exc.message
    app = create_app(settings)
    client = TestClient(app)
    try:
        with client:
            status = client.get("/api/ai/status").json()
            assert status["state"] == "refused"
            assert "Cloud AI" in status["message"]
            deals = client.get("/api/deals").json()["items"]
            assert any(item["id"] == "opp_lumen_fleet" for item in deals)
            overview = client.get("/api/overview").json()
            assert overview["totals"]["open_count"] == 9
    finally:
        app.state.engine.dispose()


def test_unavailable_local_provider_leaves_deterministic_pages(tmp_path: Path):
    app = create_app(_settings(tmp_path))
    client = TestClient(app)
    try:
        with client:
            status = client.get("/api/ai/status").json()
            assert status["provider"] == "ollama"
            assert status["state"] == "not_running"
            deal = client.get("/api/deals/opp_lumen_fleet").json()
            assert deal["deal"]["value"] == 890_000
            assert deal["local_model"]["state"] == "not_running"
            assert client.get("/api/system-status").json()["hubspot_connected"] is False
    finally:
        app.state.engine.dispose()
