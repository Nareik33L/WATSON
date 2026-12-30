"""S8 local-AI Today refinement and decision learning. Temporary databases only."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from watson.api.app import create_app
from watson.config import ROOT, Settings
from watson.db.models import Recommendation
from watson.db.session import make_engine, make_session_factory
from watson.services.credentials import reset_memory
from watson.services.isolation import assert_temporary_test_database

DEPLOYMENT_DB = ROOT / "data" / "command.db"
HELIOS_MARKERS = ("Lumen Rail", "Helios Industrial", "Alex Harrington", "opp_lumen_fleet")


class _LocalModel(BaseHTTPRequestHandler):
    chat: dict | str = {}
    prompts: list[str] = []

    def do_GET(self):
        if self.path.split("?", 1)[0] != "/api/tags":
            self._send(404, {"error": "missing"})
            return
        self._send(200, {"models": [{"name": "phi3:latest"}]})

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length)
        self.prompts.append(raw.decode("utf-8"))
        content = self.chat if isinstance(self.chat, str) else json.dumps(self.chat)
        self._send(200, {"message": {"content": content}})

    def log_message(self, fmt, *args):
        return

    def _send(self, status: int, payload: dict):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def _serve():
    _LocalModel.prompts = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), _LocalModel)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server


def _settings(tmp_path: Path, url: str = "http://127.0.0.1:9", model: str = "") -> Settings:
    database_path = tmp_path / "command.db"
    assert_temporary_test_database(database_path, DEPLOYMENT_DB)
    return Settings(
        host="127.0.0.1",
        port=8741,
        open_browser=False,
        database_path=database_path,
        log_level="WARNING",
        root=ROOT,
        frontend_dist=tmp_path / "dist",
        config_files=[],
        ollama_url=url,
        ollama_model=model,
    )


def _client(tmp_path: Path, url: str = "http://127.0.0.1:9", model: str = "") -> TestClient:
    reset_memory()
    return TestClient(create_app(_settings(tmp_path, url, model)))


def _recommendation_count(tmp_path: Path) -> int:
    engine = make_engine(tmp_path / "command.db")
    factory = make_session_factory(engine)
    with factory() as session:
        return int(
            session.scalar(
                select(func.count()).select_from(Recommendation).where(
                    Recommendation.organisation_id == "org_synthetic",
                    Recommendation.kind == "today_action",
                )
            )
            or 0
        )


def test_no_model_keeps_deterministic_today_and_drops_background_matches(tmp_path: Path):
    client = _client(tmp_path)
    client.post("/api/synthetic/timeline/start")
    today = client.get("/api/synthetic/today").json()
    assert today["ai_used"] is False
    assert "Deterministic actions" in today["ai_message"]
    assert today["actions"]
    assert today["groups"]
    assert all(item.get("recommendation_id") for item in today["actions"])
    assert all(item["what_to_do"] and item["why_now"] and item["evidence"] and item["next_step"] for item in today["actions"])
    assert not any("should be matched to a HubSpot deal" in item["what_to_do"] for item in today["actions"])
    assert not any("Excel row should exist" in item["what_to_do"] for item in today["actions"])
    assert any("Redfern" in item["customer_name"] for item in today["actions"])
    assert any("close date" in item["what_to_do"] for item in today["actions"])
    first = _recommendation_count(tmp_path)
    client.get("/api/synthetic/today")
    assert _recommendation_count(tmp_path) == first
    helios = client.get("/api/overview").json()
    assert "Westmere" not in str(helios)
    assert all(marker not in str(today) for marker in HELIOS_MARKERS)
    client.close()


def test_local_model_refines_today_and_invented_evidence_is_rejected(tmp_path: Path):
    server = _serve()
    host, port = server.server_address
    try:
        client = _client(tmp_path, f"http://{host}:{port}", "phi3:latest")
        client.post("/api/synthetic/timeline/start")
        baseline = client.get("/api/synthetic/today").json()
        chosen = baseline["actions"][:2]
        _LocalModel.chat = {
            "actions": [
                {
                    "id": chosen[0]["id"],
                    "what_to_do": chosen[0]["what_to_do"],
                    "why_now": chosen[0]["why_now"],
                    "next_step": chosen[0]["next_step"],
                    "interpretation": "This is the most urgent customer condition.",
                },
                {
                    "id": chosen[1]["id"],
                    "what_to_do": "Call the customer about a meeting that is not in the pack syn_invented_call.",
                    "why_now": chosen[1]["why_now"],
                    "next_step": chosen[1]["next_step"],
                    "interpretation": "Invented.",
                },
            ]
        }
        refined = client.get("/api/synthetic/today").json()
        assert refined["ai_used"] is True
        assert len(refined["actions"]) == 2
        assert refined["actions"][0]["interpretation"] == "This is the most urgent customer condition."
        assert "syn_invented_call" not in refined["actions"][1]["what_to_do"]
        assert refined["actions"][1]["what_to_do"] == chosen[1]["what_to_do"]
        prompt = " ".join(_LocalModel.prompts)
        assert "org_helios" not in prompt
        assert "Lumen Rail" not in prompt
        assert "HubSpot token" not in prompt
        client.close()
    finally:
        server.shutdown()


def test_decisions_persist_and_return_only_when_evidence_changes(tmp_path: Path):
    client = _client(tmp_path)
    client.post("/api/synthetic/timeline/start")
    today = client.get("/api/synthetic/today").json()
    harbour = next(item for item in today["actions"] if item["opportunity_ref"] == "syn_dl_harbour_plant" and "next action" in item["what_to_do"].lower())
    westmere = next(item for item in today["actions"] if item["opportunity_ref"] == "syn_dl_westmere_berth")
    redfern = next(item for item in today["actions"] if "condition" in item["what_to_do"].lower())
    northline = next(item for item in today["actions"] if "decision criteria" in item["what_to_do"].lower())

    edited = "Ask Harbour who owns the next customer meeting."
    assert client.post(
        f"/api/synthetic/today/actions/{harbour['recommendation_id']}/decision",
        json={"decision": "edit", "edited_text": edited},
    ).status_code == 200
    assert client.post(
        f"/api/synthetic/today/actions/{westmere['recommendation_id']}/decision",
        json={"decision": "reject", "reason": "Not today"},
    ).status_code == 200
    assert client.post(
        f"/api/synthetic/today/actions/{redfern['recommendation_id']}/decision",
        json={"decision": "defer", "defer_days": 7},
    ).status_code == 200
    assert client.post(
        f"/api/synthetic/today/actions/{northline['recommendation_id']}/decision",
        json={"decision": "complete"},
    ).status_code == 200

    after = client.get("/api/synthetic/today").json()
    harbour_after = next(item for item in after["actions"] if item["recommendation_id"] == harbour["recommendation_id"])
    assert harbour_after["what_to_do"] == edited
    assert harbour_after["original_text"] == harbour["what_to_do"]
    assert all(item["recommendation_id"] != westmere["recommendation_id"] for item in after["actions"])
    assert all(item["recommendation_id"] != redfern["recommendation_id"] for item in after["actions"])
    assert all(item["recommendation_id"] != northline["recommendation_id"] for item in after["actions"])
    client.close()

    restarted = _client(tmp_path)
    persisted = restarted.get("/api/synthetic/today").json()
    harbour_persisted = next(item for item in persisted["actions"] if item["recommendation_id"] == harbour["recommendation_id"])
    assert harbour_persisted["what_to_do"] == edited
    assert harbour_persisted["original_text"] == harbour["what_to_do"]
    assert all(item["recommendation_id"] != westmere["recommendation_id"] for item in persisted["actions"])
    assert all(item["recommendation_id"] != northline["recommendation_id"] for item in persisted["actions"])

    restarted.post("/api/synthetic/timeline/advance", json={"days": 7})
    week = restarted.get("/api/synthetic/today").json()
    assert any(item["recommendation_id"] == redfern["recommendation_id"] or "condition" in item["what_to_do"].lower() for item in week["actions"])
    restarted.post("/api/synthetic/timeline/advance", json={"days": 14})
    later = restarted.get("/api/synthetic/today").json()
    assert later["current_date"] == "2026-03-23"
    assert any(item["opportunity_ref"] == "syn_dl_westmere_berth" and item["group"] == "needs_decision" for item in later["actions"])
    helios = restarted.get("/api/overview").json()
    assert "Westmere" not in str(helios)
    live = restarted.get("/api/live/recommendations").json()
    assert "Westmere" not in str(live)
    restarted.close()


def test_accept_is_not_treated_as_completed_customer_work(tmp_path: Path):
    client = _client(tmp_path)
    client.post("/api/synthetic/timeline/start")
    today = client.get("/api/synthetic/today").json()
    item = today["actions"][0]
    response = client.post(
        f"/api/synthetic/today/actions/{item['recommendation_id']}/decision",
        json={"decision": "accept"},
    ).json()
    assert response["status"] == "accepted"
    assert "does not mean the customer was contacted" in response["note"]
    again = client.get("/api/synthetic/today").json()
    assert all(row["recommendation_id"] != item["recommendation_id"] for row in again["actions"])
    monitoring = client.get("/api/synthetic/monitoring").json()
    assert monitoring["findings"]
    client.close()
