"""Local model foundation. Nothing here downloads a model or leaves the machine."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from fastapi.testclient import TestClient

from watson.api.app import create_app
from watson.config import ROOT, Settings

DEAL_JSON = {
    "probability": 22,
    "confidence": "low",
    "assumption": "The champion has left.",
    "summary": "Confirm who owns the decision.",
}
NOTE_JSON = {
    "summary": "The stalled enterprise deal needs an owner.",
    "caution": "This note is not a forecast to book.",
}


class _LocalModel(BaseHTTPRequestHandler):
    installed = ["phi3:latest", "mistral:latest"]
    chat = DEAL_JSON
    paths: list[str] = []

    def do_GET(self):
        self.paths.append(self.path)
        if self.path.split("?", 1)[0] != "/api/tags":
            self._send(404, {"error": "missing"})
            return
        self._send(200, {"models": [{"name": name} for name in self.installed]})

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        self.rfile.read(length)
        self.paths.append(self.path)
        if self.path.split("?", 1)[0] != "/api/chat":
            self._send(404, {"error": "missing"})
            return
        content = self.chat if isinstance(self.chat, str) else json.dumps(self.chat)
        self._send(200, {"message": {"content": content}})

    def log_message(self, fmt, *args):
        return

    def _send(self, status: int, payload: dict):
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


def _serve():
    _LocalModel.paths = []
    _LocalModel.installed = ["phi3:latest", "mistral:latest"]
    _LocalModel.chat = DEAL_JSON
    server = ThreadingHTTPServer(("127.0.0.1", 0), _LocalModel)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server


def _app(tmp_path: Path, url: str, model: str = "") -> TestClient:
    settings = Settings(
        host="127.0.0.1",
        port=8741,
        open_browser=False,
        database_path=tmp_path / "command.db",
        log_level="WARNING",
        root=ROOT,
        frontend_dist=tmp_path / "dist",
        config_files=[],
        ollama_url=url,
        ollama_model=model,
    )
    app = create_app(settings)
    client = TestClient(app)
    client.app = app
    return client


def test_dashboard_starts_when_nothing_is_running(tmp_path: Path):
    client = _app(tmp_path, "http://127.0.0.1:9")
    with client:
        status = client.get("/api/ai/status")
        assert status.status_code == 200
        body = status.json()
        assert body["state"] == "not_running"
        assert body["installed"] == []
        assert "not running" in body["message"].lower()
        assert "downloaded" in body["message"].lower()
        meta = client.get("/api/meta").json()
        assert "No AI model" in meta["disclaimer"]
        assert "no model was downloaded" in meta["disclaimer"].lower()
        deal = client.get("/api/deals/opp_lumen_fleet").json()
        assert deal["simulated_forecast"]["probability"] == 20
        assert "No model was called" in deal["simulated_forecast"]["disclaimer"]
        assert deal["local_model"]["state"] == "not_running"
        forecast = client.get("/api/forecast").json()
        assert "No model was called" in forecast["disclaimer"]
        assert forecast["local_model"]["state"] == "not_running"
    client.app.state.engine.dispose()


def test_external_ai_is_refused(tmp_path: Path):
    client = _app(tmp_path, "https://api.openai.com/v1")
    with client:
        body = client.get("/api/ai/status").json()
        assert body["state"] == "refused"
        assert "External AI" in body["message"]
    client.app.state.engine.dispose()


def test_settings_lists_installed_models_and_does_not_download(tmp_path: Path):
    server = _serve()
    host, port = server.server_address
    client = _app(tmp_path, f"http://{host}:{port}")
    try:
        with client:
            status = client.get("/api/ai/status").json()
            assert status["state"] == "choose"
            assert status["installed"] == ["phi3:latest", "mistral:latest"]
            assert "download" in status["message"].lower()
            rejected = client.patch("/api/settings", json={"model": "llama3.2"})
            assert rejected.status_code == 422
            assert "not installed" in rejected.json()["detail"].lower()
            assert "downloaded" in rejected.json()["detail"].lower()
            saved = client.patch("/api/settings", json={"model": "phi3:latest"})
            assert saved.status_code == 200
            assert saved.json()["ollama_model"] == "phi3:latest"
            assert saved.json()["local_model"]["state"] == "ready"
            assert "/api/pull" not in _LocalModel.paths
    finally:
        server.shutdown()
        client.app.state.engine.dispose()


def test_chosen_model_returns_structured_output(tmp_path: Path):
    server = _serve()
    host, port = server.server_address
    client = _app(tmp_path, f"http://{host}:{port}", model="phi3:latest")
    try:
        with client:
            deal = client.get("/api/deals/opp_lumen_fleet").json()
            result = deal["local_model"]["result"]
            assert deal["local_model"]["state"] == "result"
            assert result["probability"] == 22
            assert result["summary"] == DEAL_JSON["summary"]
            assert deal["simulated_forecast"]["probability"] == 20
            _LocalModel.chat = NOTE_JSON
            forecast = client.get("/api/forecast").json()
            assert forecast["local_model"]["state"] == "result"
            assert forecast["local_model"]["result"]["caution"] == NOTE_JSON["caution"]
            assert "No model was called" in forecast["disclaimer"]
            assert "/api/pull" not in _LocalModel.paths
    finally:
        server.shutdown()
        client.app.state.engine.dispose()


def test_bad_json_and_oversized_prompt_do_not_change_figures(tmp_path: Path, monkeypatch):
    server = _serve()
    host, port = server.server_address
    _LocalModel.chat = "not json"
    client = _app(tmp_path, f"http://{host}:{port}", model="phi3:latest")
    try:
        with client:
            deal = client.get("/api/deals/opp_lumen_fleet").json()
            assert deal["local_model"]["state"] == "error"
            assert "JSON" in deal["local_model"]["message"]
            assert deal["local_model"]["result"] is None
            assert deal["simulated_forecast"]["probability"] == 20
            from watson.services.ai.limits import ProcessingLimits

            monkeypatch.setattr(
                "watson.services.ai.pipeline.LIMITS",
                ProcessingLimits(max_input_chars=20),
            )
            before = len(_LocalModel.paths)
            again = client.get("/api/deals/opp_lumen_fleet").json()
            assert again["local_model"]["state"] == "error"
            assert "limit" in again["local_model"]["message"].lower()
            assert _LocalModel.paths[before:] == ["/api/tags"]
    finally:
        server.shutdown()
        client.app.state.engine.dispose()
