"""Full S8 synthetic sales intelligence. Temporary databases only. No live sources."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from watson.api.app import create_app
from watson.config import ROOT, Settings
from watson.services.credentials import reset_memory
from watson.services.isolation import assert_temporary_test_database
from watson.services.synthetic_today_ai import _validated_rewrite

DEPLOYMENT_DB = ROOT / "data" / "command.db"
HELIOS_MARKERS = ("Lumen Rail", "Helios Industrial", "Alex Harrington", "opp_lumen_fleet")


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


def _findings(client: TestClient) -> list[dict]:
    return client.get("/api/synthetic/monitoring?include_resolved=true").json()["findings"]


def _by_kind(findings: list[dict], kind: str, opportunity_ref: str) -> list[dict]:
    return [row for row in findings if row["kind"] == kind and row["opportunity_ref"] == opportunity_ref]


def test_conversation_intelligence_uses_stored_evidence_only(tmp_path: Path):
    client = _client(tmp_path)
    client.post("/api/synthetic/timeline/start")
    findings = _findings(client)
    quill = _by_kind(findings, "explicit_commitment", "syn_dl_quill_energy")
    assert quill
    assert "security pack" in quill[0]["facts"].lower()
    assert "explicit" in quill[0]["what_happened"].lower()
    redfern = _by_kind(findings, "explicit_commitment", "syn_dl_redfern_quality")
    assert redfern
    assert "validation outline" in redfern[0]["facts"].lower()
    booked = _by_kind(findings, "booked_meeting_not_engagement", "syn_dl_alder_pilot")
    assert booked
    assert "not completed customer engagement" in booked[0]["what_happened"].lower()
    activity = client.get("/api/synthetic/activity").json()["items"]
    alder_meeting = next(row for row in activity if row["source_event_id"] == "syn_mt_alder_booked")
    assert alder_meeting["measure"] != "customer_engagement"
    torvik = _by_kind(findings, "unanswered_question", "syn_dl_torvik_camera")
    assert torvik
    assert "questions" in torvik[0]["facts"].lower()
    note = next(row for row in activity if row["source_event_id"] == "syn_nt_redfern_objection")
    assert note["measure"] == "internal_activity"
    stored_ids = {row["source_event_id"] for row in activity}
    for row in findings:
        if row["kind"] in {
            "explicit_commitment",
            "implied_follow_up",
            "unanswered_question",
            "buying_signal",
            "conversation_blocker",
            "booked_meeting_not_engagement",
            "missed_promised_follow_up",
        }:
            ids = [part for part in (row.get("evidence_ids") or "").split(",") if part]
            assert ids
            assert all(item in stored_ids or item.startswith("syn_tk_") for item in ids)
            assert row["what_happened"] and row["facts"] and row["possible_explanations"]
    today = client.get("/api/synthetic/today").json()
    redfern = next(item for item in today["actions"] if "condition" in item["what_to_do"].lower())
    assert redfern["why_now"].count("Stored customer activity") == 0
    assert "objection" in redfern["why_now"].lower() or "validation outline" in redfern["why_now"].lower()
    blob = str(today).lower()
    assert "invented" not in blob
    assert "syn_invented" not in blob
    assert all(marker not in str(today) for marker in HELIOS_MARKERS)
    client.close()


def test_implied_follow_up_is_not_an_explicit_commitment(tmp_path: Path):
    client = _client(tmp_path)
    client.post("/api/synthetic/timeline/start")
    client.post("/api/synthetic/timeline/advance", json={"days": 18})
    findings = _findings(client)
    implied = _by_kind(findings, "implied_follow_up", "syn_dl_westmere_berth")
    assert implied
    assert "not a recorded promise" in implied[0]["what_happened"].lower() or "inference" in implied[0]["possible_explanations"].lower()
    assert not _by_kind(findings, "explicit_commitment", "syn_dl_westmere_berth")
    westmere = client.get("/api/synthetic/opportunities/syn_dl_westmere_berth").json()
    follow = [row for row in westmere["recommended_actions"] if row["group"] == "overdue"]
    assert follow
    assert "implied_follow_up" in follow[0]["finding_kinds"] or any("voicemail" in (row.get("facts") or "").lower() for row in implied)
    client.close()


def test_missed_promise_internal_activity_and_source_conflict(tmp_path: Path):
    client = _client(tmp_path)
    client.post("/api/synthetic/timeline/start")
    start = _findings(client)
    assert not _by_kind(start, "missed_promised_follow_up", "syn_dl_quill_energy")
    client.post("/api/synthetic/timeline/advance", json={"days": 7})
    week = _findings(client)
    missed = _by_kind(week, "missed_promised_follow_up", "syn_dl_quill_energy")
    assert missed
    harbour_signal = _by_kind(week, "buying_signal", "syn_dl_harbour_plant")
    assert harbour_signal
    assert "three-year price" in harbour_signal[0]["facts"].lower()
    assert "forecast" not in harbour_signal[0]["what_happened"].lower()
    quill = client.get("/api/synthetic/opportunities/syn_dl_quill_energy").json()["recommended_actions"]
    overdue = [row for row in quill if row["group"] == "overdue"]
    assert len(overdue) == 1
    assert "missed_promised_follow_up" in overdue[0]["finding_kinds"]
    spreadsheet = [row for row in week if row["kind"] == "spreadsheet_not_engagement"]
    for row in spreadsheet:
        assert "not customer engagement" in row["why_it_matters"].lower()
    westmere = client.get("/api/synthetic/opportunities/syn_dl_westmere_berth").json()
    assert any(row["kind"] == "source_discrepancy" for row in westmere["findings"])
    assert any(row["group"] == "needs_decision" and "close date" in row["what_to_do"] for row in westmere["recommended_actions"])
    today = client.get("/api/synthetic/today").json()
    assert len(today["actions"]) <= 8
    ids = [row["id"] for row in today["actions"]]
    assert len(ids) == len(set(ids))
    client.close()


def test_momentum_does_not_treat_excel_or_notes_as_engagement(tmp_path: Path):
    client = _client(tmp_path)
    client.post("/api/synthetic/timeline/start")
    client.post("/api/synthetic/timeline/advance", json={"days": 14})
    findings = _findings(client)
    stale = _by_kind(findings, "stale_engagement", "syn_dl_westmere_berth")
    assert stale
    assert "not counted as engagement" in stale[0]["facts"].lower() or "not engagement" in stale[0]["facts"].lower()
    declining = _by_kind(findings, "declining_momentum", "syn_dl_westmere_berth")
    if declining:
        assert "internal" in declining[0]["what_happened"].lower() or "record" in declining[0]["what_happened"].lower()
    today = client.get("/api/synthetic/today").json()
    assert today["ai_used"] is False
    assert today["actions"]
    assert all(item["facts"] and item["evidence"] for item in today["actions"])
    client.close()


def test_learning_explains_reconsideration_and_survives_restart(tmp_path: Path):
    client = _client(tmp_path)
    client.post("/api/synthetic/timeline/start")
    today = client.get("/api/synthetic/today").json()
    redfern = next(item for item in today["actions"] if "condition" in item["what_to_do"].lower())
    edited = "Ask Redfern who will send the validation outline."
    assert client.post(
        f"/api/synthetic/today/actions/{redfern['recommendation_id']}/decision",
        json={"decision": "edit", "edited_text": edited},
    ).status_code == 200
    northline = next(item for item in today["actions"] if "decision criteria" in item["what_to_do"].lower())
    rejected = client.post(
        f"/api/synthetic/today/actions/{northline['recommendation_id']}/decision",
        json={"decision": "reject", "reason": "Not today"},
    ).json()
    assert rejected["status"] == "rejected"
    other = next(
        item
        for item in today["actions"]
        if item["recommendation_id"] not in {redfern["recommendation_id"], northline["recommendation_id"]}
    )
    completed = client.post(
        f"/api/synthetic/today/actions/{other['recommendation_id']}/decision",
        json={"decision": "complete"},
    ).json()
    assert completed["confirmed"] is True
    assert "does not mean the customer was contacted" in completed["note"]
    accepted = client.post(
        f"/api/synthetic/today/actions/{next(item['recommendation_id'] for item in today['actions'] if item['recommendation_id'] not in {redfern['recommendation_id'], northline['recommendation_id'], other['recommendation_id']})}/decision",
        json={"decision": "accept"},
    ).json()
    assert accepted["status"] != "completed"
    assert "does not mean the customer was contacted" in accepted["note"]
    client.close()

    restarted = _client(tmp_path)
    persisted = restarted.get("/api/synthetic/today").json()
    kept = next(item for item in persisted["actions"] if item["recommendation_id"] == redfern["recommendation_id"])
    assert kept["what_to_do"] == edited
    assert all(item["recommendation_id"] != northline["recommendation_id"] for item in persisted["actions"])
    assert all(item["recommendation_id"] != other["recommendation_id"] for item in persisted["actions"])
    restarted.post("/api/synthetic/timeline/advance", json={"days": 14})
    later = restarted.get("/api/synthetic/today").json()
    later_detail = restarted.get("/api/synthetic/opportunities/syn_dl_northline_fleet").json()["recommended_actions"]
    returned = [
        item
        for item in later["actions"] + later_detail
        if item["recommendation_id"] == northline["recommendation_id"] or "decision criteria" in item["what_to_do"].lower()
    ]
    if returned:
        assert returned[0].get("reconsideration_note")
        assert "previously" in returned[0]["reconsideration_note"].lower()
    first = restarted.get("/api/synthetic/today").json()
    second = restarted.get("/api/synthetic/today").json()
    assert [row["id"] for row in first["actions"]] == [row["id"] for row in second["actions"]]
    helios = restarted.get("/api/overview").json()
    assert "Westmere" not in str(helios)
    live = restarted.get("/api/live/recommendations").json()
    assert "Westmere" not in str(live)
    restarted.close()


def test_model_rewrite_rejects_truncated_or_cross_action_text():
    redfern = {
        "id": "objection:redfern",
        "what_to_do": "Resolve the outstanding customer condition on Redfern Clinics Quality Suite — clean rooms.",
        "why_now": "Stored activity on Quality Suite — clean rooms records a customer objection or a missing validation outline.",
        "next_step": "Agree who will provide the outstanding customer condition.",
        "customer_name": "Redfern Clinics",
        "opportunity_name": "Quality Suite — clean rooms",
        "evidence": "Please send the validation outline",
        "interpretation": "Inference: the outline may already have been answered outside the stored record.",
    }
    torvik = {
        "id": "unanswered_question:torvik",
        "what_to_do": "Answer the stored customer question from Torvik Marine on Berth camera upgrade.",
        "why_now": "Stored customer activity on Berth camera upgrade records a question with no later stored reply.",
        "next_step": "Answer the stored question or record that it was answered outside this evidence.",
        "customer_name": "Torvik Marine",
        "opportunity_name": "Berth camera upgrade",
        "evidence": "Camera coverage questions from operations",
        "interpretation": "Inference: a reply may have happened outside the stored record.",
    }
    rewritten = _validated_rewrite(
        torvik,
        {
            "what_to_do": torvik["what_to_do"],
            "why_now": "Stored customer activity on Berth camera upgrade records a question with no later stored…",
            "next_step": redfern["next_step"],
            "interpretation": "",
        },
        [redfern, torvik],
    )
    assert rewritten["why_now"] == torvik["why_now"]
    assert rewritten["next_step"] == torvik["next_step"]
    assert "syn_invented_call" not in rewritten["what_to_do"]


def test_no_ai_fallback_keeps_short_today_and_detail_actions(tmp_path: Path):
    client = _client(tmp_path)
    client.post("/api/synthetic/timeline/start")
    today = client.get("/api/synthetic/today").json()
    assert today["ai_used"] is False
    assert today["ai_state"] == "unavailable"
    assert len(today["actions"]) <= 8
    assert today["remaining_count"] > 0
    assert "opportunity detail" in today["remaining_note"]
    assert "totals" not in today
    westmere = client.get("/api/synthetic/opportunities/syn_dl_westmere_berth").json()
    assert westmere["recommended_actions"]
    client.close()
