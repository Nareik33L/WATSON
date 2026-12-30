"""S8.5.1A local inference reliability. Temporary databases and loopback stand-ins only."""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from fastapi.testclient import TestClient

from watson.api.app import create_app
from watson.config import ROOT, Settings
from watson.services.ai.inference import generation_in_flight, wait_for_idle
from watson.services.credentials import reset_memory
from watson.services.isolation import assert_temporary_test_database

DEPLOYMENT_DB = ROOT / "data" / "command.db"


class _StandIn(BaseHTTPRequestHandler):
    installed = ["phi3:latest"]
    chat: dict | str = {"actions": []}
    paths: list[str] = []
    list_delay = 0.0
    chat_delay = 0.0
    chat_status = 200

    def do_GET(self):
        self.paths.append(self.path.split("?", 1)[0])
        if self.list_delay:
            time.sleep(self.list_delay)
        if self.path.split("?", 1)[0] != "/api/tags":
            self._send(404, {"error": "missing"})
            return
        self._send(200, {"models": [{"name": name} for name in self.installed]})

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        self.rfile.read(length)
        self.paths.append(self.path.split("?", 1)[0])
        if self.chat_delay:
            time.sleep(self.chat_delay)
        if self.path.split("?", 1)[0] != "/api/chat":
            self._send(404, {"error": "missing"})
            return
        if self.chat_status != 200:
            self._send(self.chat_status, {"error": "failed"})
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
    _StandIn.paths = []
    _StandIn.list_delay = 0.0
    _StandIn.chat_delay = 0.0
    _StandIn.chat_status = 200
    _StandIn.chat = {"actions": []}
    server = ThreadingHTTPServer(("127.0.0.1", 0), _StandIn)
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
        ollama_model="phi3:latest",
        ai_model="phi3:latest",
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
    for _ in range(80):
        payload = client.get("/api/synthetic/today").json()
        if payload.get("ai_used") or payload.get("ai_state") in {
            "ready",
            "failed",
            "invalid",
            "timeout",
            "unavailable",
        }:
            return payload
        time.sleep(0.05)
    return payload


def _chat_count() -> int:
    return _StandIn.paths.count("/api/chat")


def test_connection_refused_stays_not_running(tmp_path: Path):
    client = _client(tmp_path)
    try:
        with client:
            status = client.get("/api/ai/status").json()
            assert status["state"] == "not_running"
            assert "not running" in status["message"].lower()
            client.post("/api/synthetic/timeline/start")
            today = client.get("/api/synthetic/today").json()
            assert today["ai_state"] == "unavailable"
            assert today["ai_used"] is False
            assert today["actions"]
    finally:
        client.app.state.engine.dispose()


def test_slow_model_list_under_new_timeout_still_lists(tmp_path: Path):
    server = _serve()
    host, port = server.server_address
    _StandIn.list_delay = 0.6
    client = _client(tmp_path, ollama_url=f"http://{host}:{port}")
    try:
        with client:
            status = client.get("/api/ai/status").json()
            assert status["state"] == "ready"
            assert status["installed"] == ["phi3:latest"]
    finally:
        server.shutdown()
        client.app.state.engine.dispose()


def test_model_list_timeout_is_not_reported_as_not_running(tmp_path: Path, monkeypatch):
    server = _serve()
    host, port = server.server_address
    monkeypatch.setenv("WATSON_AI_LIST_TIMEOUT_SECONDS", "0.2")
    _StandIn.list_delay = 0.6
    client = _client(tmp_path, ollama_url=f"http://{host}:{port}")
    try:
        with client:
            status = client.get("/api/ai/status").json()
            assert status["state"] == "timeout"
            assert status["state"] != "not_running"
            assert "timed out" in status["message"].lower() or "in time" in status["message"].lower()
            client.post("/api/synthetic/timeline/start")
            today = client.get("/api/synthetic/today").json()
            assert today["ai_state"] == "timeout"
            assert today["ai_used"] is False
            assert today["actions"]
            assert _chat_count() == 0
    finally:
        _StandIn.list_delay = 0.0
        server.shutdown()
        client.app.state.engine.dispose()


def test_completion_timeout_is_cached_and_not_retried(tmp_path: Path, monkeypatch):
    server = _serve()
    host, port = server.server_address
    monkeypatch.setenv("WATSON_AI_TIMEOUT_SECONDS", "0.3")
    _StandIn.chat_delay = 1.0
    client = _client(tmp_path, ollama_url=f"http://{host}:{port}")
    try:
        with client:
            client.post("/api/synthetic/timeline/start")
            started = time.perf_counter()
            first = client.get("/api/synthetic/today").json()
            elapsed = time.perf_counter() - started
            assert elapsed < 1.0
            assert first["ai_used"] is False
            assert first["actions"]
            timed_out = _await_today(client)
            assert timed_out["ai_state"] == "timeout"
            assert timed_out["ai_used"] is False
            assert timed_out["actions"]
            chats = _chat_count()
            assert chats == 1
            again = client.get("/api/synthetic/today").json()
            assert again["ai_state"] == "timeout"
            assert _chat_count() == chats
            assert "/api/pull" not in _StandIn.paths
    finally:
        _StandIn.chat_delay = 0.0
        wait_for_idle(2)
        server.shutdown()
        client.app.state.engine.dispose()


def test_invalid_output_is_distinct_from_timeout_and_cached(tmp_path: Path):
    server = _serve()
    host, port = server.server_address
    _StandIn.chat = "not a today list"
    client = _client(tmp_path, ollama_url=f"http://{host}:{port}")
    try:
        with client:
            client.post("/api/synthetic/timeline/start")
            invalid = _await_today(client)
            assert invalid["ai_state"] == "invalid"
            assert invalid["ai_used"] is False
            chats = _chat_count()
            again = client.get("/api/synthetic/today").json()
            assert again["ai_state"] == "invalid"
            assert _chat_count() == chats
    finally:
        server.shutdown()
        client.app.state.engine.dispose()


def test_explicit_retry_starts_one_new_generation_after_timeout(tmp_path: Path, monkeypatch):
    server = _serve()
    host, port = server.server_address
    monkeypatch.setenv("WATSON_AI_TIMEOUT_SECONDS", "0.3")
    _StandIn.chat_delay = 1.0
    client = _client(tmp_path, ollama_url=f"http://{host}:{port}")
    try:
        with client:
            client.post("/api/synthetic/timeline/start")
            timed_out = _await_today(client)
            assert timed_out["ai_state"] == "timeout"
            assert _chat_count() == 1
            retried = client.post("/api/synthetic/today/retry").json()
            assert retried["ai_state"] in {"processing", "busy", "timeout"}
            settled = _await_today(client)
            assert settled["ai_state"] == "timeout"
            assert _chat_count() == 2
            again = client.get("/api/synthetic/today").json()
            assert again["ai_state"] == "timeout"
            assert _chat_count() == 2
    finally:
        _StandIn.chat_delay = 0.0
        wait_for_idle(2)
        server.shutdown()
        client.app.state.engine.dispose()


def test_helios_deal_is_busy_while_today_generation_runs(tmp_path: Path):
    server = _serve()
    host, port = server.server_address
    _StandIn.chat_delay = 1.2
    client = _client(tmp_path, ollama_url=f"http://{host}:{port}")
    try:
        with client:
            client.post("/api/synthetic/timeline/start")
            first = client.get("/api/synthetic/today").json()
            assert first["ai_state"] in {"processing", "busy"}
            deal = client.get("/api/deals/opp_lumen_fleet").json()
            assert deal["local_model"]["state"] == "busy"
            assert deal["deal"]["value"] == 890_000
            assert _chat_count() == 1
            wait_for_idle(3)
    finally:
        _StandIn.chat_delay = 0.0
        server.shutdown()
        client.app.state.engine.dispose()


def test_today_stays_responsive_and_busy_while_helios_generation_runs(tmp_path: Path):
    server = _serve()
    host, port = server.server_address
    _StandIn.chat_delay = 1.2
    _StandIn.chat = {
        "probability": 22,
        "confidence": "low",
        "assumption": "The champion has left.",
        "summary": "Confirm who owns the decision.",
    }
    client = _client(tmp_path, ollama_url=f"http://{host}:{port}")
    result: dict = {}

    def _deal():
        result["deal"] = client.get("/api/deals/opp_lumen_fleet").json()

    try:
        with client:
            client.post("/api/synthetic/timeline/start")
            worker = threading.Thread(target=_deal)
            worker.start()
            deadline = time.time() + 1.0
            while _chat_count() == 0 and time.time() < deadline:
                time.sleep(0.02)
            started = time.perf_counter()
            today = client.get("/api/synthetic/today").json()
            elapsed = time.perf_counter() - started
            worker.join(3)
            assert elapsed < 1.0
            assert today["ai_used"] is False
            assert today["actions"]
            assert today["ai_state"] in {"busy", "processing", "unavailable"}
            assert _chat_count() == 1
            assert result["deal"]["local_model"]["state"] == "result"
    finally:
        _StandIn.chat_delay = 0.0
        wait_for_idle(3)
        server.shutdown()
        client.app.state.engine.dispose()


def test_superseded_today_job_stops_without_waiting_for_the_old_timeout(tmp_path: Path):
    server = _serve()
    host, port = server.server_address
    _StandIn.chat_delay = 2.0
    client = _client(tmp_path, ollama_url=f"http://{host}:{port}")
    try:
        with client:
            client.post("/api/synthetic/timeline/start")
            first = client.get("/api/synthetic/today").json()
            assert first["ai_state"] in {"processing", "busy"}
            started = time.perf_counter()
            client.post("/api/synthetic/timeline/advance", json={"days": 7})
            later = client.get("/api/synthetic/today").json()
            assert later["current_date"] != first.get("current_date") or later["actions"]
            assert later["ai_used"] is False
            wait_for_idle(1.0)
            elapsed = time.perf_counter() - started
            assert elapsed < 1.5
            assert generation_in_flight() is False
    finally:
        _StandIn.chat_delay = 0.0
        wait_for_idle(3)
        server.shutdown()
        client.app.state.engine.dispose()
