"""Today action list assembled from stored synthetic findings. Temporary databases only."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from watson.api.app import create_app
from watson.config import ROOT, Settings
from watson.services.credentials import reset_memory
from watson.services.isolation import assert_temporary_test_database

DEPLOYMENT_DB = ROOT / "data" / "command.db"
HELIOS_MARKERS = ("Lumen Rail", "Helios Industrial", "Alex Harrington", "opp_lumen_fleet")
REQUIRED = ("what_to_do", "customer_name", "opportunity_name", "why_now", "evidence", "next_step", "opportunity_ref")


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


def _actions(payload: dict) -> list[dict]:
    return payload["actions"]


def _for_opportunity(actions: list[dict], opportunity_ref: str) -> list[dict]:
    return [row for row in actions if row["opportunity_ref"] == opportunity_ref]


def _detail_actions(client: TestClient, opportunity_ref: str) -> list[dict]:
    return client.get(f"/api/synthetic/opportunities/{opportunity_ref}").json()["recommended_actions"]


def test_today_is_a_prioritised_action_list_without_dashboard_totals(tmp_path: Path):
    client = _client(tmp_path)
    client.post("/api/synthetic/timeline/start")
    today = client.get("/api/synthetic/today").json()
    monitoring = client.get("/api/synthetic/monitoring").json()
    assert today["organisation_id"] == "org_synthetic"
    assert today["data_origin"] == "synthetic"
    assert today["question"].startswith("What should I do today")
    assert "does not contact the customer" in today["control_note"]
    assert today["groups"]
    assert len(today["actions"]) <= 8
    assert [group["id"] for group in today["groups"]] == [group_id for group_id in ("overdue", "do_today", "needs_decision") if any(item["group"] == group_id for item in today["actions"])]
    assert "totals" not in today
    assert "findings" not in today
    assert "recommendations" not in today
    assert "changes" not in today
    assert monitoring["findings"]
    for item in _actions(today):
        for field in REQUIRED:
            assert item[field]
        assert "review this" not in item["what_to_do"].lower()
        assert item["data_origin"] == "synthetic"
    blob = str(today).lower()
    assert "forecast_category" not in blob
    assert "open pipeline" not in blob
    helios = client.get("/api/overview").json()
    assert "Westmere" not in str(helios)
    assert all(marker not in str(today) for marker in HELIOS_MARKERS)
    client.close()


def test_start_keeps_not_yet_due_tasks_and_field_differences_off_today(tmp_path: Path):
    client = _client(tmp_path)
    client.post("/api/synthetic/timeline/start")
    today = client.get("/api/synthetic/today").json()
    monitoring = client.get("/api/synthetic/monitoring").json()
    assert any(row["kind"] == "incomplete_task" and row["opportunity_ref"] == "syn_dl_quill_energy" for row in monitoring["findings"])
    assert len(today["actions"]) <= 8
    quill_actions = [row for row in _detail_actions(client, "syn_dl_quill_energy") if "estate" in row["opportunity_name"]]
    assert quill_actions
    assert all("security pack" not in row["what_to_do"].lower() for row in quill_actions)
    assert all("incomplete_task" not in row["finding_kinds"] for row in quill_actions)
    westmere = _detail_actions(client, "syn_dl_westmere_berth")
    assert westmere
    assert all(row["group"] == "needs_decision" for row in westmere)
    assert any("close date" in row["what_to_do"] for row in westmere)
    harbour = _detail_actions(client, "syn_dl_harbour_plant")
    assert any("next action" in row["what_to_do"].lower() and "match" in row["what_to_do"].lower() for row in harbour)
    assert any("deal value" in row["what_to_do"] for row in harbour)
    assert any("Redfern" in row["customer_name"] and "condition" in row["what_to_do"].lower() for row in today["actions"])
    assert any("Northline" in row["customer_name"] and "decision criteria" in row["what_to_do"].lower() for row in today["actions"])
    assert not any(group["id"] == "overdue" for group in today["groups"])
    shown = {row["id"] for row in today["actions"]}
    remaining = [row for row in westmere + harbour + quill_actions if row["id"] not in shown]
    assert remaining
    assert today["remaining_count"] >= len(remaining)
    client.close()


def test_related_findings_combine_and_overdue_work_comes_first(tmp_path: Path):
    client = _client(tmp_path)
    client.post("/api/synthetic/timeline/start")
    client.post("/api/synthetic/timeline/advance", json={"days": 7})
    week = client.get("/api/synthetic/today").json()
    assert week["current_date"] == "2026-03-09"
    assert len(week["actions"]) <= 8
    assert week["groups"][0]["id"] == "overdue"
    quill = [row for row in _detail_actions(client, "syn_dl_quill_energy") if row["group"] == "overdue"]
    assert len(quill) == 1
    assert "overdue_task" in quill[0]["finding_kinds"]
    assert "overdue_follow_up" in quill[0]["finding_kinds"]
    assert any(row["kind"] == "pricing_request" for row in client.get("/api/synthetic/monitoring").json()["findings"])
    harbour_actions = _detail_actions(client, "syn_dl_harbour_plant")
    assert any("commercial option" in row["what_to_do"].lower() for row in harbour_actions)
    harbour_missing = [
        row
        for row in harbour_actions
        if "next action" in row["what_to_do"].lower()
    ]
    assert harbour_missing == []
    client.post("/api/synthetic/timeline/advance", json={"days": 7})
    stale = client.get("/api/synthetic/today").json()
    assert stale["current_date"] == "2026-03-16"
    assert len(stale["actions"]) <= 8
    westmere = _detail_actions(client, "syn_dl_westmere_berth")
    follow = [row for row in westmere if row["group"] == "overdue"]
    decision = [row for row in westmere if row["group"] == "needs_decision"]
    assert len(follow) == 1
    assert {"stale_engagement", "overdue_follow_up", "incomplete_task"} <= set(follow[0]["finding_kinds"])
    assert decision and "close date" in decision[0]["what_to_do"]
    assert stale["actions"][0]["group"] == "overdue"
    westmere_detail = client.get("/api/synthetic/opportunities/syn_dl_westmere_berth").json()
    kinds = {row["kind"] for row in westmere_detail["findings"]}
    assert {"stale_engagement", "overdue_follow_up", "incomplete_task", "source_discrepancy"} <= kinds
    client.close()


def test_insights_stays_a_support_view_and_reset_restores_today(tmp_path: Path):
    client = _client(tmp_path)
    client.post("/api/synthetic/timeline/start")
    insights = client.get("/api/synthetic/insights").json()
    assert insights["discrepancies"]
    assert all(row["field_name"] in {"deal_value", "stage", "close_date", "closed_status", "match_unconfirmed", "hubspot_only", "excel_only"} or row["field_name"].endswith("_only_change") for row in insights["discrepancies"])
    assert insights["field_discrepancy_count"] > 0
    assert "daily to-do list is on Today" in insights["note"]
    client.post("/api/synthetic/timeline/advance", json={"days": 14})
    later = client.get("/api/synthetic/today").json()
    assert later["current_date"] == "2026-03-16"
    assert any(row["group"] == "overdue" for row in later["actions"])
    client.post("/api/synthetic/timeline/reset")
    client.post("/api/synthetic/timeline/start")
    restored = client.get("/api/synthetic/today").json()
    assert restored["current_date"] == "2026-03-02"
    assert not any(row["group"] == "overdue" for row in restored["actions"])
    helios = client.get("/api/overview").json()
    assert "Westmere" not in str(helios)
    client.close()
