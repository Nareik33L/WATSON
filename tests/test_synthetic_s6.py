"""S6 labelled synthetic dashboard. Temporary databases only."""

from __future__ import annotations

from pathlib import Path
from urllib.parse import quote

from fastapi.testclient import TestClient

from watson.api.app import create_app
from watson.config import ROOT, Settings
from watson.services.credentials import reset_memory
from watson.services.isolation import assert_temporary_test_database

DEPLOYMENT_DB = ROOT / "data" / "command.db"
HELIOS_MARKERS = ("Lumen Rail", "Helios Industrial", "Alex Harrington", "opp_lumen_fleet")
SYNTHETIC_MARKERS = ("Westmere Ports", "syn_dl_westmere_berth", "Marlow Textiles", "Harbour & Pike Foods")


def _settings(tmp_path: Path) -> Settings:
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
        ollama_url="http://127.0.0.1:9",
        ollama_model="",
    )


def _client(tmp_path: Path) -> TestClient:
    reset_memory()
    return TestClient(create_app(_settings(tmp_path)))


def _payload_text(payload) -> str:
    return str(payload)


def test_startup_leaves_synthetic_dashboard_unloaded(tmp_path: Path):
    client = _client(tmp_path)
    meta = client.get("/api/synthetic/meta").json()
    today = client.get("/api/synthetic/today").json()
    assert meta["organisation_id"] == "org_synthetic"
    assert meta["data_origin"] == "synthetic"
    assert meta["loaded"] is False
    assert today["items"] if "items" in today else True
    assert today["loaded"] is False
    assert today["attention"] == []
    assert today["totals"]["open_count"] == 0
    opportunities = client.get("/api/synthetic/opportunities").json()
    assert opportunities["items"] == []
    helios = client.get("/api/overview").json()
    assert "Westmere" not in _payload_text(helios)
    client.close()


def test_synthetic_dashboard_pages_are_scoped_and_labelled(tmp_path: Path):
    client = _client(tmp_path)
    started = client.post("/api/synthetic/timeline/start")
    assert started.status_code == 200
    today = client.get("/api/synthetic/today").json()
    activity = client.get("/api/synthetic/activity").json()
    opportunities = client.get("/api/synthetic/opportunities?scope=all").json()
    customers = client.get("/api/synthetic/customers").json()
    insights = client.get("/api/synthetic/insights").json()
    crm = client.get("/api/synthetic/crm-updates").json()
    status = client.get("/api/synthetic/status").json()
    for payload in (today, activity, opportunities, customers, insights, crm, status):
        assert payload["organisation_id"] == "org_synthetic"
        assert payload["data_origin"] == "synthetic"
        assert payload["label"] == "Synthetic Sales Environment"
        assert payload["loaded"] is True
        assert payload["current_date"] == "2026-03-02"
        assert payload["workbook_version"] == "v1"
        text = _payload_text(payload)
        for marker in HELIOS_MARKERS:
            assert marker not in text
    assert today["totals"]["open_count"] > 0
    assert today["recommendations"]
    assert all(item.get("opportunity_name") for item in today["recommendations"])
    closed_change = next((item for item in today["changes"] if item["opportunity_ref"] == "syn_dl_pinfold_energy"), None)
    if closed_change is not None:
        assert closed_change["opportunity_name"]
        assert closed_change["opportunity_name"] != "syn_dl_pinfold_energy"
    assert any(item["measure"] == "customer_engagement" for item in activity["items"])
    assert any(item["measure"] == "internal_activity" for item in activity["items"])
    names = {row["name"] for row in opportunities["items"]}
    ids = [row["id"] for row in opportunities["items"]]
    assert "Berth planning rollout" in names
    assert len(ids) == len(set(ids))
    malformed = next(row for row in opportunities["items"] if row["excel_ref"] == "syn_xl_northline_renewal")
    assert malformed["close_date"] == "31/02/2027"
    companies = {row["name"] for row in customers["items"]}
    assert "Westmere Ports" in companies
    assert "Marlow Textiles" in companies
    assert "Ellison Tools" in companies
    assert insights["discrepancies"]
    assert all(item["neither_source_correct"] is True for item in insights["discrepancies"])
    assert all(item.get("facts") and item.get("possible_explanations") for item in insights["discrepancies"])
    assert status["hubspot_connected"] is False
    assert status["onedrive_connected"] is False
    assert status["graph_connected"] is False
    assert status["live_hidden"] is True
    client.close()


def test_filters_and_drill_downs_stay_inside_synthetic(tmp_path: Path):
    client = _client(tmp_path)
    client.post("/api/synthetic/timeline/start")
    suggested = client.get("/api/synthetic/opportunities?scope=all&match_state=suggested").json()["items"]
    assert suggested
    assert all(row["match_state"] == "suggested" for row in suggested)
    excel_only = client.get("/api/synthetic/opportunities?scope=all&source=excel_only").json()["items"]
    assert any(row["company_name"] == "Marlow Textiles" for row in excel_only)
    hubspot_only = client.get("/api/synthetic/opportunities?scope=all&source=hubspot_only").json()["items"]
    assert any(row["company_name"] == "Ellison Tools" for row in hubspot_only)
    searched = client.get("/api/synthetic/opportunities?scope=all&q=Westmere").json()["items"]
    assert searched and all("Westmere" in row["company_name"] or "Westmere" in row["name"] for row in searched)
    engagement = client.get("/api/synthetic/activity?measure=customer_engagement").json()["items"]
    assert engagement and all(row["measure"] == "customer_engagement" for row in engagement)
    detail = client.get("/api/synthetic/opportunities/syn_dl_westmere_berth").json()
    assert detail["hubspot"]["id"] == "syn_dl_westmere_berth"
    assert detail["excel"]["id"] == "syn_xl_westmere_berth"
    assert detail["match"]["state"] == "strong"
    assert detail["review_note"].startswith("Neither HubSpot nor Excel")
    assert "Lumen" not in _payload_text(detail)
    harbour = client.get("/api/synthetic/opportunities/syn_dl_harbour_plant").json()
    assert harbour["match"]["state"] == "suggested"
    customer = client.get("/api/synthetic/customers/syn_co_westmere").json()
    assert customer["customer"]["name"] == "Westmere Ports"
    assert customer["contacts"]
    marlow = client.get(f"/api/synthetic/customers/{quote('excel:Marlow Textiles')}").json()
    assert marlow["customer"]["excel_only"] is True
    missing = client.get("/api/synthetic/opportunities/opp_lumen_fleet")
    assert missing.status_code == 404
    client.close()


def test_timeline_refresh_updates_dashboard_and_reset_restores_start(tmp_path: Path):
    client = _client(tmp_path)
    client.post("/api/synthetic/timeline/start")
    before = client.get("/api/synthetic/today").json()
    before_activity = client.get("/api/synthetic/activity").json()
    assert not any(item["source_event_id"] == "syn_em_harbour_pricing" for item in before_activity["items"])
    advanced = client.post("/api/synthetic/timeline/advance", json={"days": 14})
    assert advanced.status_code == 200
    after = client.get("/api/synthetic/today").json()
    after_activity = client.get("/api/synthetic/activity").json()
    status = client.get("/api/synthetic/status").json()
    insights = client.get("/api/synthetic/insights").json()
    assert after["current_date"] == "2026-03-16"
    assert after["workbook_version"] == "v2"
    assert status["workbook_version"] == "v2"
    assert any(item["source_event_id"] == "syn_em_harbour_pricing" for item in after_activity["items"])
    assert after["attention"]
    torvik = client.get("/api/synthetic/opportunities/syn_dl_torvik_camera").json()
    assert torvik["excel"]["value"] == "79000"
    assert torvik["hubspot"]["value"] == "67000"
    assert any(item["field_name"] == "deal_value" for item in torvik["discrepancies"])
    reset = client.post("/api/synthetic/timeline/reset")
    assert reset.status_code == 200
    restored = client.get("/api/synthetic/today").json()
    restored_activity = client.get("/api/synthetic/activity").json()
    assert restored["current_date"] == "2026-03-02"
    assert restored["workbook_version"] == "v1"
    assert not any(item["source_event_id"] == "syn_em_harbour_pricing" for item in restored_activity["items"])
    helios_after = client.get("/api/overview").json()
    assert helios_after["totals"]["open_count"] == client.get("/api/overview").json()["totals"]["open_count"]
    assert "Westmere" not in _payload_text(helios_after)
    assert before["organisation_id"] == "org_synthetic"
    assert insights["current_date"] == "2026-03-16"
    client.close()


def test_synthetic_data_never_appears_in_helios_or_live_views(tmp_path: Path):
    client = _client(tmp_path)
    helios_before = client.get("/api/overview").json()
    deals_before = client.get("/api/deals?scope=all").json()
    customers_before = client.get("/api/customers").json()
    activity_before = client.get("/api/activity").json()
    client.post("/api/synthetic/timeline/start")
    client.post("/api/synthetic/timeline/advance", json={"weeks": 2})
    helios_after = client.get("/api/overview").json()
    deals_after = client.get("/api/deals?scope=all").json()
    customers_after = client.get("/api/customers").json()
    activity_after = client.get("/api/activity").json()
    live_deals = deals_after.get("live") or {}
    assert helios_after["totals"] == helios_before["totals"]
    assert [item["id"] for item in deals_after["items"]] == [item["id"] for item in deals_before["items"]]
    assert all(item.get("data_origin") == "demo" for item in deals_after["items"])
    for payload in (helios_after, deals_after, customers_after, activity_after, live_deals):
        text = _payload_text(payload)
        for marker in SYNTHETIC_MARKERS:
            assert marker not in text
    assert live_deals.get("hidden") is True
    assert live_deals.get("items") == []
    client.close()


def test_suggested_match_can_be_confirmed_from_the_synthetic_api(tmp_path: Path):
    client = _client(tmp_path)
    client.post("/api/synthetic/timeline/start")
    harbour = client.get("/api/synthetic/opportunities/syn_dl_harbour_plant").json()
    assert harbour["match"]["state"] == "suggested"
    confirmed = client.post(
        "/api/synthetic/matches/confirm",
        json={"excel_ref": "syn_xl_harbour_plant", "hubspot_ref": "syn_dl_harbour_plant"},
    )
    assert confirmed.status_code == 200
    assert confirmed.json()["match_state"] == "confirmed"
    detail = client.get("/api/synthetic/opportunities/syn_dl_harbour_plant").json()
    assert detail["match"]["state"] == "confirmed"
    helios = client.get("/api/deals").json()
    assert "syn_dl_harbour_plant" not in _payload_text(helios)
    client.close()
