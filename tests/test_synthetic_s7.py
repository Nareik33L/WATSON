"""S7 deterministic synthetic monitoring. Temporary databases only."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from watson.api.app import create_app
from watson.config import ROOT, Settings
from watson.db.models import (
    ActivityContext,
    HubSpotActivityCoverage,
    MonitorFinding,
    OpportunitySnapshot,
)
from watson.services.credentials import reset_memory
from watson.services.isolation import assert_temporary_test_database
from watson.services.synthetic_monitor import run_synthetic_monitoring
from watson.services.synthetic_timeline import advance_synthetic_demonstration, start_synthetic_demonstration
from watson.tenant import DEMO_ORG_ID, LIVE_ORG_ID, SYNTHETIC_ORG_ID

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


def _app(tmp_path: Path):
    reset_memory()
    return create_app(_settings(tmp_path))


def _client(tmp_path: Path) -> TestClient:
    return TestClient(_app(tmp_path))


def _findings(payload: dict) -> list[dict]:
    return payload["findings"]


def _by_kind(findings: list[dict], kind: str, opportunity_ref: str = "") -> list[dict]:
    return [
        row
        for row in findings
        if row["kind"] == kind and (not opportunity_ref or row["opportunity_ref"] == opportunity_ref)
    ]


def _count(session, model, organisation_id: str | None = None) -> int:
    query = select(func.count()).select_from(model)
    if organisation_id is not None and hasattr(model, "organisation_id"):
        query = query.where(model.organisation_id == organisation_id)
    return int(session.scalar(query) or 0)


def test_startup_does_not_create_monitoring_findings(tmp_path: Path):
    client = _client(tmp_path)
    monitoring = client.get("/api/synthetic/monitoring").json()
    today = client.get("/api/synthetic/today").json()
    assert monitoring["loaded"] is False
    assert monitoring["findings"] == []
    assert today["actions"] == []
    helios = client.get("/api/overview").json()
    assert "Westmere" not in str(helios)
    client.close()


def test_start_findings_cover_health_engagement_and_sources(tmp_path: Path):
    client = _client(tmp_path)
    assert client.post("/api/synthetic/timeline/start").status_code == 200
    payload = client.get("/api/synthetic/monitoring?include_resolved=true").json()
    findings = _findings(payload)
    assert payload["organisation_id"] == "org_synthetic"
    assert payload["data_origin"] == "synthetic"
    assert payload["current_date"] == "2026-03-02"
    assert _by_kind(findings, "no_next_action", "syn_dl_harbour_plant")
    assert _by_kind(findings, "objection", "syn_dl_redfern_quality")
    assert _by_kind(findings, "competitor", "syn_dl_northline_fleet")
    assert _by_kind(findings, "incomplete_task", "syn_dl_quill_energy")
    assert _by_kind(findings, "hubspot_only", "syn_dl_ellison_quality")
    assert any(row["kind"] == "excel_only" and "marlow" in (row["opportunity_ref"] + row["opportunity_name"]).lower() for row in findings)
    assert _by_kind(findings, "source_discrepancy", "syn_dl_harbour_plant")
    assert not _by_kind(findings, "stale_engagement", "syn_dl_westmere_berth")
    assert not _by_kind(findings, "stale_engagement", "syn_dl_alder_pilot")
    assert not _by_kind(findings, "pricing_request", "syn_dl_harbour_plant")
    westmere_activity = client.get("/api/synthetic/activity").json()["items"]
    booked = next(row for row in westmere_activity if row["source_event_id"] == "syn_mt_alder_booked")
    assert booked["measure"] != "customer_engagement"
    unknown = next(row for row in westmere_activity if row["source_event_id"] == "syn_mt_alder_unknown")
    assert unknown["measure"] == "unknown"
    discovery = _by_kind(findings, "no_customer_engagement", "syn_dl_alder_discovery")
    assert discovery
    for row in findings:
        assert row["what_happened"]
        assert row["opportunity_ref"]
        assert row["why_it_matters"]
        assert row["evidence"]
        assert row["action"]
        assert row["consequence"]
        assert row["facts"]
        assert row["possible_explanations"]
        assert row["neither_source_correct"] is True
        assert "correct source" not in row["action"].lower()
    client.close()


def test_repeated_runs_do_not_duplicate_or_resurface_unchanged_findings(tmp_path: Path):
    app = _app(tmp_path)
    session = app.state.Session()
    try:
        start_synthetic_demonstration(session)
        session.commit()
        first = list(session.scalars(select(MonitorFinding).where(MonitorFinding.organisation_id == SYNTHETIC_ORG_ID)))
        first_ids = sorted(row.id for row in first)
        first_keys = sorted(row.identity_key for row in first)
        run_synthetic_monitoring(session)
        session.commit()
        second = list(session.scalars(select(MonitorFinding).where(MonitorFinding.organisation_id == SYNTHETIC_ORG_ID)))
        assert sorted(row.id for row in second) == first_ids
        assert sorted(row.identity_key for row in second) == first_keys
        assert all(row.surface is False for row in second if row.status != "resolved")
        assert all(row.status in {"existing", "resolved"} for row in second)
    finally:
        session.close()
        app.state.engine.dispose()


def test_timeline_changes_update_resolve_and_preserve_history(tmp_path: Path):
    client = _client(tmp_path)
    client.post("/api/synthetic/timeline/start")
    start = client.get("/api/synthetic/monitoring?include_resolved=true").json()
    harbour_missing = _by_kind(start["findings"], "no_next_action", "syn_dl_harbour_plant")[0]
    client.post("/api/synthetic/timeline/advance", json={"days": 7})
    after_week = client.get("/api/synthetic/monitoring?include_resolved=true").json()
    assert after_week["current_date"] == "2026-03-09"
    assert _by_kind(after_week["findings"], "pricing_request", "syn_dl_harbour_plant")
    assert _by_kind(after_week["findings"], "overdue_task", "syn_dl_quill_energy")
    resolved_missing = next(row for row in after_week["findings"] if row["id"] == harbour_missing["id"])
    assert resolved_missing["status"] == "resolved"
    assert resolved_missing["resolved_date"] == "2026-03-09"
    client.post("/api/synthetic/timeline/advance", json={"days": 7})
    after_stale = client.get("/api/synthetic/monitoring?include_resolved=true").json()
    assert after_stale["current_date"] == "2026-03-16"
    stale = _by_kind(after_stale["findings"], "stale_engagement", "syn_dl_westmere_berth")
    assert stale and stale[0]["status"] != "resolved"
    assert "2026-02-27" in stale[0]["facts"]
    alder_stale = _by_kind(
        [row for row in after_stale["findings"] if row["status"] != "resolved"],
        "stale_engagement",
        "syn_dl_alder_pilot",
    )
    assert alder_stale
    assert "syn_mt_alder_booked" not in alder_stale[0]["evidence_ids"]
    client.post("/api/synthetic/timeline/advance", json={"days": 7})
    later = client.get("/api/synthetic/monitoring?include_resolved=true").json()
    assert later["current_date"] == "2026-03-23"
    westmere = client.get("/api/synthetic/opportunities/syn_dl_westmere_berth").json()
    assert any(row["kind"] == "spreadsheet_not_engagement" for row in westmere["findings"])
    assert any(row["kind"] == "declining_momentum" for row in westmere["findings"])
    note = next(
        row
        for row in client.get("/api/synthetic/activity").json()["items"]
        if row["source_event_id"] == "syn_nt_westmere_later"
    )
    assert note["measure"] == "internal_activity"
    history_ids = {row["id"] for row in later["findings"]}
    assert harbour_missing["id"] in history_ids
    today = client.get("/api/synthetic/today").json()
    insights = client.get("/api/synthetic/insights").json()
    assert today["actions"]
    assert insights["findings"]
    assert all(item["what_to_do"] and item["why_now"] and item["evidence"] and item["next_step"] for item in today["actions"])
    helios = client.get("/api/overview").json()
    assert all(marker not in str(today) for marker in HELIOS_MARKERS)
    assert "Westmere" not in str(helios)
    client.close()


def test_incomplete_coverage_is_unknown_not_inactivity(tmp_path: Path):
    app = _app(tmp_path)
    session = app.state.Session()
    try:
        start_synthetic_demonstration(session)
        session.commit()
        advance_synthetic_demonstration(session, days=14)
        session.commit()
        for row in session.scalars(
            select(HubSpotActivityCoverage).where(HubSpotActivityCoverage.organisation_id == SYNTHETIC_ORG_ID)
        ):
            if row.activity_type == "meetings":
                row.available = False
                row.unavailable_reason = "test incomplete coverage"
        snapshot = session.scalars(
            select(OpportunitySnapshot).where(
                OpportunitySnapshot.organisation_id == SYNTHETIC_ORG_ID,
                OpportunitySnapshot.source_opportunity_id == "syn_dl_westmere_berth",
            )
        ).one()
        snapshot.coverage = "incomplete"
        session.commit()
        run_synthetic_monitoring(session)
        session.commit()
        findings = list(
            session.scalars(
                select(MonitorFinding).where(
                    MonitorFinding.organisation_id == SYNTHETIC_ORG_ID,
                    MonitorFinding.opportunity_ref == "syn_dl_westmere_berth",
                )
            )
        )
        kinds = {row.kind for row in findings if row.status != "resolved"}
        assert "coverage_unknown" in kinds
        assert "stale_engagement" not in kinds
    finally:
        session.close()
        app.state.engine.dispose()


def test_monitoring_stays_on_org_synthetic(tmp_path: Path):
    app = _app(tmp_path)
    session = app.state.Session()
    try:
        start_synthetic_demonstration(session)
        session.commit()
        assert _count(session, MonitorFinding, SYNTHETIC_ORG_ID) > 0
        assert _count(session, MonitorFinding, DEMO_ORG_ID) == 0
        assert _count(session, MonitorFinding, LIVE_ORG_ID) == 0
        assert all(
            row.data_origin == "synthetic"
            for row in session.scalars(select(MonitorFinding).where(MonitorFinding.organisation_id == SYNTHETIC_ORG_ID))
        )
        helios_before = _count(session, OpportunitySnapshot, DEMO_ORG_ID)
        run_synthetic_monitoring(session)
        session.commit()
        assert _count(session, OpportunitySnapshot, DEMO_ORG_ID) == helios_before
        assert _count(session, ActivityContext, LIVE_ORG_ID) == 0
    finally:
        session.close()
        app.state.engine.dispose()


def test_resolved_finding_reopens_only_when_circumstances_return(tmp_path: Path):
    app = _app(tmp_path)
    session = app.state.Session()
    try:
        start_synthetic_demonstration(session)
        session.commit()
        finding = session.scalars(
            select(MonitorFinding).where(
                MonitorFinding.organisation_id == SYNTHETIC_ORG_ID,
                MonitorFinding.kind == "no_next_action",
                MonitorFinding.opportunity_ref == "syn_dl_harbour_plant",
            )
        ).one()
        finding_id = finding.id
        advance_synthetic_demonstration(session, days=7)
        session.commit()
        resolved = session.get(MonitorFinding, finding_id)
        assert resolved is not None
        assert resolved.status == "resolved"
        run_synthetic_monitoring(session)
        session.commit()
        still = session.get(MonitorFinding, finding_id)
        assert still is not None
        assert still.status == "resolved"
        snapshot = session.scalars(
            select(OpportunitySnapshot).where(
                OpportunitySnapshot.organisation_id == SYNTHETIC_ORG_ID,
                OpportunitySnapshot.source_opportunity_id == "syn_dl_harbour_plant",
            )
        ).one()
        snapshot.outstanding_action_status = "no next action recorded"
        session.commit()
        run_synthetic_monitoring(session)
        session.commit()
        reopened = session.get(MonitorFinding, finding_id)
        assert reopened is not None
        assert reopened.status == "new"
        assert reopened.surface is True
        assert session.scalars(
            select(func.count()).select_from(MonitorFinding).where(
                MonitorFinding.organisation_id == SYNTHETIC_ORG_ID,
                MonitorFinding.identity_key == reopened.identity_key,
            )
        ).one() == 1
    finally:
        session.close()
        app.state.engine.dispose()
