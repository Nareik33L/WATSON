"""Local AI provider foundation. Temporary databases and loopback stand-ins only."""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import select, text

from watson.api.app import create_app
from watson.config import ROOT, Settings
from watson.db.models import Setting
from watson.services.ai.provider import LocalModelError, get_provider
from watson.services.credentials import reset_memory
from watson.services.isolation import assert_temporary_test_database

DEPLOYMENT_DB = ROOT / "data" / "command.db"


class _OllamaStandIn(BaseHTTPRequestHandler):
    installed = ["phi3:latest"]
    chat: dict | str = {"actions": []}
    paths: list[str] = []
    delay = 0.0

    def do_GET(self):
        self.paths.append(self.path.split("?", 1)[0])
        if self.path.split("?", 1)[0] != "/api/tags":
            self._send(404, {"error": "missing"})
            return
        self._send(200, {"models": [{"name": name} for name in self.installed]})

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        self.rfile.read(length)
        self.paths.append(self.path.split("?", 1)[0])
        if self.delay:
            time.sleep(self.delay)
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


class _OpenAIStandIn(BaseHTTPRequestHandler):
    installed = ["local-instruct"]
    chat: dict | str = {"ok": True}
    paths: list[str] = []

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        self.paths.append(path)
        if path != "/v1/models":
            self._send(404, {"error": "missing"})
            return
        self._send(200, {"data": [{"id": name} for name in self.installed]})

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        self.rfile.read(length)
        path = self.path.split("?", 1)[0]
        self.paths.append(path)
        if path != "/v1/chat/completions":
            self._send(404, {"error": "missing"})
            return
        content = self.chat if isinstance(self.chat, str) else json.dumps(self.chat)
        self._send(200, {"choices": [{"message": {"content": content}}]})

    def log_message(self, fmt, *args):
        return

    def _send(self, status: int, payload: dict):
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


def _serve(handler):
    handler.paths = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server


def _settings(tmp_path: Path, **overrides) -> Settings:
    database_path = tmp_path / "command.db"
    assert_temporary_test_database(database_path, DEPLOYMENT_DB)
    values = dict(
        host="127.0.0.1",
        port=8741,
        open_browser=False,
        database_path=database_path,
        log_level="WARNING",
        root=ROOT,
        frontend_dist=tmp_path / "dist",
        config_files=[],
        ollama_url="http://127.0.0.1:9",
        ollama_model="",
        ai_provider="ollama",
        ai_deployment="development",
    )
    values.update(overrides)
    return Settings(**values)


def _client(tmp_path: Path, **overrides) -> TestClient:
    reset_memory()
    app = create_app(_settings(tmp_path, **overrides))
    client = TestClient(app)
    client.app = app
    return client


def _await_today(client: TestClient) -> dict:
    payload = {}
    for _ in range(40):
        payload = client.get("/api/synthetic/today").json()
        if payload.get("ai_used") or payload.get("ai_state") in {"ready", "failed", "invalid", "timeout", "unavailable"}:
            return payload
        time.sleep(0.05)
    return payload


def test_openai_compatible_adapter_lists_and_completes(tmp_path: Path):
    server = _serve(_OpenAIStandIn)
    host, port = server.server_address
    settings = _settings(
        tmp_path,
        ai_provider="omlx",
        ollama_url=f"http://{host}:{port}/v1",
        ai_model="local-instruct",
    )
    try:
        provider = get_provider(settings)
        assert provider.name == "omlx"
        assert provider.list_models() == ["local-instruct"]
        assert json.loads(provider.complete("local-instruct", "Return JSON.")) == {"ok": True}
        assert "/v1/models" in _OpenAIStandIn.paths
        assert "/v1/chat/completions" in _OpenAIStandIn.paths
        assert "/admin" not in "".join(_OpenAIStandIn.paths)
        assert "/models/create" not in "".join(_OpenAIStandIn.paths)
    finally:
        server.shutdown()


def test_docker_model_runner_reuses_ollama_compatible_api(tmp_path: Path):
    server = _serve(_OllamaStandIn)
    host, port = server.server_address
    settings = _settings(
        tmp_path,
        ai_provider="docker_model_runner",
        ollama_url=f"http://{host}:{port}",
        ai_model="phi3:latest",
    )
    try:
        provider = get_provider(settings)
        assert provider.name == "docker_model_runner"
        assert provider.list_models() == ["phi3:latest"]
        provider.complete("phi3:latest", "Return JSON.")
        assert "/api/tags" in _OllamaStandIn.paths
        assert "/api/chat" in _OllamaStandIn.paths
        assert "/models/create" not in _OllamaStandIn.paths
        assert "/api/pull" not in _OllamaStandIn.paths
    finally:
        server.shutdown()


def test_cloud_and_non_loopback_are_refused(tmp_path: Path):
    settings = _settings(tmp_path, ai_provider="openai")
    try:
        get_provider(settings)
        raise AssertionError("Cloud provider was accepted.")
    except LocalModelError as exc:
        assert exc.state == "refused"
        assert "Cloud AI" in exc.message
    remote = _settings(tmp_path, ai_provider="omlx", ollama_url="https://api.openai.com/v1")
    try:
        get_provider(remote)
        raise AssertionError("Non-loopback URL was accepted.")
    except LocalModelError as exc:
        assert exc.state == "refused"
        assert "External AI" in exc.message


def test_production_allowlist_ignores_development_settings(tmp_path: Path):
    server = _serve(_OllamaStandIn)
    host, port = server.server_address
    client = _client(
        tmp_path,
        ollama_url=f"http://{host}:{port}",
        ollama_model="phi3:latest",
        ai_model="phi3:latest",
        ai_deployment="production",
        ai_development_providers=("ollama",),
        ai_development_models=("phi3:latest",),
        ai_approved_providers=(),
        ai_approved_models=(),
    )
    try:
        with client:
            status = client.get("/api/ai/status").json()
            assert status["state"] == "refused"
            assert "Production local AI is not approved" in status["message"]
            assert "Development settings do not grant production approval" in status["message"]
            health = client.get("/api/health").json()
            assert health["external_ai"] == "disabled"
            settings = client.get("/api/settings").json()
            assert settings["token_save_allowed"] is False
            assert settings["live_context_visible"] is False
    finally:
        server.shutdown()
        client.app.state.engine.dispose()


def test_production_accepts_only_approved_runtime_and_model(tmp_path: Path):
    server = _serve(_OllamaStandIn)
    host, port = server.server_address
    refused = _client(
        tmp_path,
        ollama_url=f"http://{host}:{port}",
        ai_model="phi3:latest",
        ai_deployment="production",
        ai_approved_providers=("omlx",),
        ai_approved_models=("phi3:latest",),
    )
    try:
        with refused:
            status = refused.get("/api/ai/status").json()
            assert status["state"] == "refused"
            assert "not an approved production runtime" in status["message"]
    finally:
        refused.app.state.engine.dispose()

    approved = _client(
        tmp_path / "approved",
        ollama_url=f"http://{host}:{port}",
        ai_model="phi3:latest",
        ai_deployment="production",
        ai_approved_providers=("ollama",),
        ai_approved_models=("phi3:latest",),
    )
    try:
        with approved:
            status = approved.get("/api/ai/status").json()
            assert status["state"] == "ready"
            assert status["provider"] == "ollama"
    finally:
        server.shutdown()
        approved.app.state.engine.dispose()


def test_model_selection_is_not_stored_as_helios_sales_data(tmp_path: Path):
    server = _serve(_OllamaStandIn)
    host, port = server.server_address
    client = _client(tmp_path, ollama_url=f"http://{host}:{port}")
    try:
        with client:
            saved = client.patch("/api/settings", json={"model": "phi3:latest"})
            assert saved.status_code == 200
            assert saved.json()["ai_model"] == "phi3:latest"
            assert saved.json()["ollama_model"] == "phi3:latest"
            runtime = tmp_path / "ai-runtime.json"
            assert runtime.is_file()
            stored = json.loads(runtime.read_text(encoding="utf-8"))
            assert stored["model"] == "phi3:latest"
            session = client.app.state.Session()
            try:
                row = session.scalars(
                    select(Setting).where(Setting.organisation_id == "org_helios", Setting.key == "ollama_model")
                ).first()
                assert row is None
            finally:
                session.close()
    finally:
        server.shutdown()
        client.app.state.engine.dispose()


def test_today_does_not_wait_for_slow_inference_and_keeps_user_edit(tmp_path: Path):
    server = _serve(_OllamaStandIn)
    host, port = server.server_address
    _OllamaStandIn.delay = 1.2
    client = _client(tmp_path, ollama_url=f"http://{host}:{port}", ollama_model="phi3:latest", ai_model="phi3:latest")
    try:
        with client:
            client.post("/api/synthetic/timeline/start")
            started = time.perf_counter()
            first = client.get("/api/synthetic/today").json()
            elapsed = time.perf_counter() - started
            assert elapsed < 1.0
            assert first["ai_used"] is False
            assert first["ai_state"] in {"processing", "busy"}
            assert first["actions"]
            assert len(first["actions"]) <= 8
            target = first["actions"][0]
            edited = "Keep this edited Today action."
            assert client.post(
                f"/api/synthetic/today/actions/{target['recommendation_id']}/decision",
                json={"decision": "edit", "edited_text": edited},
            ).status_code == 200
            _OllamaStandIn.delay = 0.0
            _OllamaStandIn.chat = {
                "actions": [
                    {
                        "id": target["id"],
                        "what_to_do": "Rewritten by the model.",
                        "why_now": target["why_now"],
                        "next_step": target["next_step"],
                        "interpretation": "Inference only.",
                    }
                ]
            }
            ready = _await_today(client)
            edited_row = next(
                row for row in ready["actions"] if row["recommendation_id"] == target["recommendation_id"]
            )
            assert edited_row["what_to_do"] == edited
            assert edited_row["original_text"] == target["original_text"]
            count_before = client.get("/api/synthetic/today").json()
            ids = [row["recommendation_id"] for row in count_before["actions"]]
            assert len(ids) == len(set(ids))
            session = client.app.state.Session()
            try:
                versions = {row[0] for row in session.execute(text("SELECT version FROM schema_migrations"))}
                assert "003_recommendation_decisions" in versions
                assert "010_local_ai_cache" in versions
            finally:
                session.close()
    finally:
        _OllamaStandIn.delay = 0.0
        server.shutdown()
        client.app.state.engine.dispose()


def test_unavailable_ai_leaves_deterministic_today(tmp_path: Path):
    client = _client(tmp_path)
    try:
        with client:
            client.post("/api/synthetic/timeline/start")
            today = client.get("/api/synthetic/today").json()
            assert today["ai_used"] is False
            assert today["actions"]
            assert today["ai_state"] == "unavailable"
            assert "short prioritised list" in today["ai_message"]
            live = client.get("/api/live/recommendations").json()
            assert live.get("visible") is False or "Westmere" not in str(live)
    finally:
        client.app.state.engine.dispose()
