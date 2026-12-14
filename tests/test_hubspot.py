"""HubSpot stays read-only, local, and separate from the demo portfolio."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from fastapi.testclient import TestClient

from watson.api.app import create_app
from watson.config import ROOT, Settings

TOKEN = "pat-na1-test-token-value-123456"
PORTAL = {
    "owners": {
        "results": [{"id": "55", "email": "sam@example.com", "firstName": "Sam", "lastName": "Okoye"}]
    },
    "pipelines": {
        "results": [
            {
                "id": "default",
                "label": "Sales Pipeline",
                "stages": [
                    {
                        "id": "stage1",
                        "label": "Proposal",
                        "displayOrder": 1,
                        "metadata": {"probability": "0.4"},
                    }
                ],
            }
        ]
    },
    "companies": {
        "results": [
            {
                "id": "9",
                "properties": {
                    "name": "Northwind",
                    "domain": "northwind.example",
                    "industry": "Logistics",
                    "hubspot_owner_id": "55",
                },
                "associations": {"contacts": {"results": [{"id": "4", "type": "company_to_contact"}]}},
            }
        ]
    },
    "contacts": {
        "results": [
            {
                "id": "4",
                "properties": {
                    "firstname": "Ada",
                    "lastname": "Lovelace",
                    "email": "ada@northwind.example",
                    "phone": "+44 20 0000 0000",
                    "jobtitle": "Buyer",
                    "company": "Northwind",
                    "hubspot_owner_id": "55",
                },
                "associations": {"companies": {"results": [{"id": "9", "type": "contact_to_company"}]}},
            }
        ]
    },
    "deals": {
        "results": [
            {
                "id": "77",
                "properties": {
                    "dealname": "Northwind fleet",
                    "amount": "125000",
                    "dealstage": "stage1",
                    "closedate": "2026-06-30T00:00:00.000Z",
                    "pipeline": "default",
                    "hubspot_owner_id": "55",
                    "hs_forecast_category": "BEST_CASE",
                    "deal_currency_code": "GBP",
                    "hs_deal_stage_probability": "0.4",
                },
                "associations": {
                    "companies": {"results": [{"id": "9", "type": "deal_to_company"}]},
                    "contacts": {"results": [{"id": "4", "type": "deal_to_contact"}]},
                },
            }
        ]
    },
}


class _Portal(BaseHTTPRequestHandler):
    paths: list[str] = []
    methods: list[str] = []
    refuse: bool = False

    def do_GET(self):
        self.methods.append(self.command)
        path = self.path.split("?", 1)[0]
        self.paths.append(path)
        if self.refuse:
            body = json.dumps({"message": f"rejected {TOKEN}"}).encode("utf-8")
            self.send_response(401)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path.endswith("/owners"):
            payload = PORTAL["owners"]
        elif path.endswith("/pipelines/deals"):
            payload = PORTAL["pipelines"]
        elif path.endswith("/companies"):
            payload = PORTAL["companies"]
        elif path.endswith("/contacts"):
            payload = PORTAL["contacts"]
        elif path.endswith("/deals"):
            payload = PORTAL["deals"]
        else:
            self.send_response(404)
            self.end_headers()
            return
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_POST(self):
        self.methods.append("POST")
        self.paths.append(self.path)
        self.send_response(500)
        self.end_headers()

    def log_message(self, fmt, *args):
        return


def _serve() -> ThreadingHTTPServer:
    _Portal.paths = []
    _Portal.methods = []
    _Portal.refuse = False
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Portal)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def _client(tmp_path: Path, base_url: str) -> TestClient:
    settings = Settings(
        host="127.0.0.1",
        port=8741,
        open_browser=False,
        database_path=tmp_path / "command.db",
        log_level="WARNING",
        root=ROOT,
        frontend_dist=tmp_path / "dist",
        config_files=[],
        ollama_url="http://127.0.0.1:9",
        hubspot_base_url=base_url,
    )
    app = create_app(settings)
    client = TestClient(app)
    client.app = app
    return client


def test_dashboard_starts_when_hubspot_is_not_connected(tmp_path: Path):
    server = _serve()
    host, port = server.server_address
    client = _client(tmp_path, f"http://{host}:{port}")
    try:
        with client:
            meta = client.get("/api/meta").json()
            assert "HubSpot is not connected" in meta["disclaimer"]
            assert "No AI model" in meta["disclaimer"]
            body = client.get("/api/hubspot").json()
            assert body["connected"] is False
            assert body["deals"] == []
            assert body["message"] == "HubSpot is not connected."
            refresh = client.post("/api/integrations/hubspot/refresh")
            assert refresh.status_code == 200
            assert "not connected" in refresh.json()["job"]["message"].lower()
            assert refresh.json()["job"]["records_processed"] == 0
            assert _Portal.paths == []
            deals = client.get("/api/deals").json()["items"]
            assert any(item["id"] == "opp_lumen_fleet" for item in deals)
    finally:
        server.shutdown()
        client.app.state.engine.dispose()


def test_token_stays_local_and_refresh_reads_without_writing_back(tmp_path: Path):
    server = _serve()
    host, port = server.server_address
    client = _client(tmp_path, f"http://{host}:{port}")
    try:
        with client:
            saved = client.patch("/api/settings", json={"hubspot_token": TOKEN})
            assert saved.status_code == 200
            encoded = json.dumps(saved.json())
            assert TOKEN not in encoded
            assert saved.json()["hubspot"]["connected"] is True
            activity = json.dumps(client.get("/api/activity").json())
            assert TOKEN not in activity
            refresh = client.post("/api/integrations/hubspot/refresh")
            assert refresh.status_code == 200
            job = refresh.json()["job"]
            assert job["records_processed"] == 3
            assert "Nothing was written back" in job["message"]
            assert TOKEN not in job["message"]
            assert set(_Portal.methods) == {"GET"}
            assert "/crm/v3/objects/deals" in _Portal.paths
            assert "/crm/v3/objects/companies" in _Portal.paths
            assert "/crm/v3/objects/contacts" in _Portal.paths
            live = client.get("/api/hubspot").json()
            deal = live["deals"][0]
            assert deal["name"] == "Northwind fleet"
            assert deal["stage"] == "Proposal"
            assert deal["amount"] == "125000"
            assert deal["currency"] == "GBP"
            assert deal["close_date"] == "2026-06-30"
            assert deal["forecast_category"] == "Best case"
            assert deal["owner_name"] == "Sam Okoye"
            assert deal["companies"] == ["Northwind"]
            assert deal["contacts"] == ["Ada Lovelace"]
            assert deal["data_origin"] == "hubspot"
            assert live["contacts"][0]["companies"] == ["Northwind"]
            assert live["stages"][0]["label"] == "Proposal"
            assert live["separate_from_demo"] is True
            demo = client.get("/api/deals").json()["items"]
            assert all(item["name"] != "Northwind fleet" for item in demo)
            assert any(item["customer_name"] == "Lumen Rail" for item in demo)
            assert client.get("/api/customers").json()["count"] == 11
    finally:
        server.shutdown()
        client.app.state.engine.dispose()


def test_refused_token_and_foreign_host_do_not_leak_or_replace_demo(tmp_path: Path):
    server = _serve()
    host, port = server.server_address
    _Portal.refuse = True
    client = _client(tmp_path, f"http://{host}:{port}")
    foreign = _client(tmp_path / "other", "https://api.openai.com")
    try:
        with client:
            client.patch("/api/settings", json={"hubspot_token": TOKEN})
            failed = client.post("/api/integrations/hubspot/refresh").json()["job"]
            assert failed["status"] == "failed"
            assert TOKEN not in failed["message"]
            assert "refused the token" in failed["message"]
            assert client.get("/api/hubspot").json()["deals"] == []
        with foreign:
            foreign.patch("/api/settings", json={"hubspot_token": TOKEN})
            blocked = foreign.post("/api/integrations/hubspot/refresh").json()["job"]
            assert blocked["status"] == "failed"
            assert "not sent" in blocked["message"]
            assert TOKEN not in blocked["message"]
    finally:
        server.shutdown()
        client.app.state.engine.dispose()
        foreign.app.state.engine.dispose()


def test_demo_reset_keeps_the_hubspot_snapshot_and_token(tmp_path: Path):
    server = _serve()
    host, port = server.server_address
    client = _client(tmp_path, f"http://{host}:{port}")
    try:
        with client:
            client.patch("/api/settings", json={"hubspot_token": TOKEN})
            client.post("/api/integrations/hubspot/refresh")
            client.post("/api/approvals/apr_ashcombe_contact/decision", json={"action": "approve"})
            assert client.post("/api/demo/reset").status_code == 200
            restored = client.get("/api/approvals").json()["items"]
            ashcombe = next(item for item in restored if item["id"] == "apr_ashcombe_contact")
            assert ashcombe["status"] == "pending"
            assert client.get("/api/settings").json()["hubspot"]["connected"] is True
            assert client.get("/api/hubspot").json()["deals"][0]["name"] == "Northwind fleet"
            assert TOKEN not in json.dumps(client.get("/api/settings").json())
    finally:
        server.shutdown()
        client.app.state.engine.dispose()
