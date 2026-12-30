"""S5 synthetic timeline demonstration. Temporary databases only."""

from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from watson.api.app import create_app
from watson.config import ROOT, Settings
from watson.db.models import (
    ActivityContext,
    Customer,
    Opportunity,
    OpportunitySnapshot,
    OpportunitySnapshotHistory,
    Recommendation,
    SyntheticDiscrepancy,
    SyntheticExcelExtract,
)
from watson.services.credentials import HUBSPOT_TOKEN, get_secret, reset_memory
from watson.services.isolation import IsolationError, assert_temporary_test_database
from watson.services.synthetic import SYNTHETIC_START_DATE, read_synthetic_timeline
from watson.services.synthetic_timeline import (
    advance_synthetic_demonstration,
    read_synthetic_demonstration,
    reset_synthetic_demonstration,
    start_synthetic_demonstration,
)
from watson.tenant import DEMO_ORG_ID, LIVE_ORG_ID, SYNTHETIC_ORG_ID

DEPLOYMENT_DB = ROOT / "data" / "command.db"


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


def _count(session, model, organisation_id: str | None = None) -> int:
    query = select(func.count()).select_from(model)
    if organisation_id is not None and hasattr(model, "organisation_id"):
        query = query.where(model.organisation_id == organisation_id)
    return int(session.scalar(query) or 0)


def _helios_fingerprint(session) -> dict:
    opportunities = list(
        session.scalars(select(Opportunity).where(Opportunity.organisation_id == DEMO_ORG_ID))
    )
    return {
        "customers": sorted(
            row.id for row in session.scalars(select(Customer).where(Customer.organisation_id == DEMO_ORG_ID))
        ),
        "opportunities": sorted(row.id for row in opportunities),
        "close_dates": sorted(str(row.close_date) for row in opportunities),
        "values": sorted(row.value for row in opportunities),
    }


def _live_fingerprint(session) -> dict:
    return {
        "snapshots": _count(session, OpportunitySnapshot, LIVE_ORG_ID),
        "activities": _count(session, ActivityContext, LIVE_ORG_ID),
        "recommendations": _count(session, Recommendation, LIVE_ORG_ID),
    }


def _activity(session, event_id: str):
    return session.scalars(
        select(ActivityContext).where(
            ActivityContext.organisation_id == SYNTHETIC_ORG_ID,
            ActivityContext.source_event_id == event_id,
        )
    ).first()


def _snapshot(session, opportunity_id: str) -> OpportunitySnapshot:
    return session.scalars(
        select(OpportunitySnapshot).where(
            OpportunitySnapshot.organisation_id == SYNTHETIC_ORG_ID,
            OpportunitySnapshot.source_opportunity_id == opportunity_id,
        )
    ).one()


def test_startup_does_not_start_the_demonstration(tmp_path: Path):
    app = _app(tmp_path)
    session = app.state.Session()
    try:
        state = read_synthetic_demonstration(session)
        assert state["loaded"] is False
        assert state["current_date"] == SYNTHETIC_START_DATE.isoformat()
        assert _count(session, OpportunitySnapshot, SYNTHETIC_ORG_ID) == 0
        assert _activity(session, "syn_em_harbour_pricing") is None
    finally:
        session.close()
        app.state.engine.dispose()


def test_start_loads_only_events_due_on_the_synthetic_start_date(tmp_path: Path):
    app = _app(tmp_path)
    session = app.state.Session()
    try:
        state = start_synthetic_demonstration(session)
        session.commit()
        assert state["loaded"] is True
        assert state["current_date"] == "2026-03-02"
        assert state["workbook_version"] == "v1"
        assert _activity(session, "syn_em_harbour_pricing") is None
        assert _activity(session, "syn_nt_westmere_later") is None
        harbour = _snapshot(session, "syn_dl_harbour_plant")
        assert harbour.outstanding_action_status == "no next action recorded"
        torvik = session.scalars(
            select(SyntheticExcelExtract).where(
                SyntheticExcelExtract.excel_opportunity_id == "syn_xl_torvik_camera"
            )
        ).one()
        assert torvik.deal_value == "67000"
        westmere = _snapshot(session, "syn_dl_westmere_berth")
        assert westmere.last_customer_engagement_at.startswith("2026-02-27")
        ready = {item["id"]: item["ready"] for item in state["scenarios"]}
        assert ready["new_customer_interaction"] is False
        assert ready["stale_or_attention"] is False
        assert ready["missing_next_action_recorded"] is False
        upcoming = {item["id"] for item in state["upcoming_events"]}
        assert "syn_em_harbour_pricing" in upcoming
        assert "excel:v2" in upcoming
    finally:
        session.close()
        app.state.engine.dispose()


def test_advance_releases_scheduled_activity_and_does_not_duplicate(tmp_path: Path):
    app = _app(tmp_path)
    session = app.state.Session()
    try:
        start_synthetic_demonstration(session)
        session.commit()
        first_activities = _count(session, ActivityContext, SYNTHETIC_ORG_ID)
        advanced = advance_synthetic_demonstration(session, days=4)
        session.commit()
        assert advanced["current_date"] == "2026-03-06"
        arrived = _activity(session, "syn_em_harbour_pricing")
        assert arrived is not None
        assert arrived.measure == "customer_engagement"
        assert arrived.organisation_id == SYNTHETIC_ORG_ID
        assert _activity(session, "syn_nt_westmere_later") is None
        after_first = _count(session, ActivityContext, SYNTHETIC_ORG_ID)
        assert after_first > first_activities
        start_synthetic_demonstration(session)
        session.commit()
        assert _count(session, ActivityContext, SYNTHETIC_ORG_ID) == after_first
        copies = list(
            session.scalars(
                select(ActivityContext).where(ActivityContext.source_event_id == "syn_em_harbour_pricing")
            )
        )
        assert len(copies) == 1
        released = read_synthetic_timeline(session).released_event_ids
        assert released.count("syn_em_harbour_pricing") == 1
        ready = {item["id"]: item["ready"] for item in advanced["scenarios"]}
        assert ready["new_customer_interaction"] is True
        attention_ids = {item["id"] for item in advanced["attention"]}
        assert "quill_overdue" not in attention_ids
        overdue = advance_synthetic_demonstration(session, days=1)
        session.commit()
        assert overdue["current_date"] == "2026-03-07"
        assert "quill_overdue" in {item["id"] for item in overdue["attention"]}
    finally:
        session.close()
        app.state.engine.dispose()


def test_advance_records_missing_next_action_and_marks_westmere_stale(tmp_path: Path):
    app = _app(tmp_path)
    session = app.state.Session()
    try:
        start_synthetic_demonstration(session)
        session.commit()
        engagement_before = _snapshot(session, "syn_dl_harbour_plant").last_customer_engagement_at
        advance_synthetic_demonstration(session, days=7)
        session.commit()
        harbour = _snapshot(session, "syn_dl_harbour_plant")
        assert harbour.outstanding_action_status == "recorded"
        assert harbour.last_customer_engagement_at.startswith("2026-03-06")
        assert harbour.last_customer_engagement_at != engagement_before
        history = list(
            session.scalars(
                select(OpportunitySnapshotHistory).where(
                    OpportunitySnapshotHistory.source_opportunity_id == "syn_dl_harbour_plant"
                )
            )
        )
        assert history
        state = read_synthetic_demonstration(session)
        ready = {item["id"]: item["ready"] for item in state["scenarios"]}
        assert ready["missing_next_action_recorded"] is True
        later = advance_synthetic_demonstration(session, days=4)
        session.commit()
        assert later["current_date"] == "2026-03-13"
        ready = {item["id"]: item["ready"] for item in later["scenarios"]}
        assert ready["stale_or_attention"] is True
        westmere = _snapshot(session, "syn_dl_westmere_berth")
        assert westmere.last_customer_engagement_at.startswith("2026-02-27")
    finally:
        session.close()
        app.state.engine.dispose()


def test_workbook_release_and_hubspot_only_change_refresh_discrepancies(tmp_path: Path):
    app = _app(tmp_path)
    session = app.state.Session()
    try:
        start_synthetic_demonstration(session)
        session.commit()
        torvik_before = session.scalars(
            select(SyntheticDiscrepancy).where(
                SyntheticDiscrepancy.excel_ref == "syn_xl_torvik_camera",
                SyntheticDiscrepancy.field_name == "deal_value",
                SyntheticDiscrepancy.status != "resolved",
            )
        ).first()
        assert torvik_before is None
        westmere = session.scalars(
            select(SyntheticDiscrepancy).where(
                SyntheticDiscrepancy.excel_ref == "syn_xl_westmere_berth",
                SyntheticDiscrepancy.field_name == "close_date",
            )
        ).one()
        assert westmere.status == "new"
        v2 = advance_synthetic_demonstration(session, days=14)
        session.commit()
        assert v2["current_date"] == "2026-03-16"
        assert v2["workbook_version"] == "v2"
        torvik_excel = session.scalars(
            select(SyntheticExcelExtract).where(
                SyntheticExcelExtract.excel_opportunity_id == "syn_xl_torvik_camera"
            )
        ).one()
        assert torvik_excel.deal_value == "79000"
        torvik_hubspot = _snapshot(session, "syn_dl_torvik_camera")
        assert torvik_hubspot.value == "67000"
        torvik_finding = session.scalars(
            select(SyntheticDiscrepancy).where(
                SyntheticDiscrepancy.excel_ref == "syn_xl_torvik_camera",
                SyntheticDiscrepancy.field_name == "deal_value",
                SyntheticDiscrepancy.status != "resolved",
            )
        ).one()
        assert torvik_finding.status == "new"
        assert torvik_finding.hubspot_value == "67000"
        assert torvik_finding.excel_value == "79000"
        ready = {item["id"]: item["ready"] for item in v2["scenarios"]}
        assert ready["excel_change_hubspot_unchanged"] is True
        northline_before = _snapshot(session, "syn_dl_northline_fleet")
        assert northline_before.value == "198000"
        hubspot_change = advance_synthetic_demonstration(session, days=2)
        session.commit()
        assert hubspot_change["current_date"] == "2026-03-18"
        northline = _snapshot(session, "syn_dl_northline_fleet")
        northline_excel = session.scalars(
            select(SyntheticExcelExtract).where(
                SyntheticExcelExtract.excel_opportunity_id == "syn_xl_northline_fleet"
            )
        ).one()
        assert northline.value == "186000"
        assert northline_excel.deal_value == "198000"
        northline_finding = session.scalars(
            select(SyntheticDiscrepancy).where(
                SyntheticDiscrepancy.excel_ref == "syn_xl_northline_fleet",
                SyntheticDiscrepancy.field_name == "deal_value",
                SyntheticDiscrepancy.status != "resolved",
            )
        ).one()
        assert northline_finding.status == "new"
        assert northline_finding.hubspot_value == "186000"
        assert northline_finding.excel_value == "198000"
        ready = {item["id"]: item["ready"] for item in hubspot_change["scenarios"]}
        assert ready["hubspot_change_excel_unchanged"] is True
        v3 = advance_synthetic_demonstration(session, days=5)
        session.commit()
        assert v3["workbook_version"] == "v3"
        westmere = session.scalars(
            select(SyntheticDiscrepancy).where(
                SyntheticDiscrepancy.excel_ref == "syn_xl_westmere_berth",
                SyntheticDiscrepancy.field_name == "close_date",
                SyntheticDiscrepancy.status != "resolved",
            )
        ).one()
        assert westmere.excel_value == "2026-05-01"
        assert westmere.status == "changed"
        ready = {item["id"]: item["ready"] for item in v3["scenarios"]}
        assert ready["discrepancy_emerges_or_changes"] is True
        torvik_again = session.scalars(
            select(SyntheticDiscrepancy).where(
                SyntheticDiscrepancy.excel_ref == "syn_xl_torvik_camera",
                SyntheticDiscrepancy.field_name == "deal_value",
                SyntheticDiscrepancy.status != "resolved",
            )
        ).one()
        assert torvik_again.status == "existing"
    finally:
        session.close()
        app.state.engine.dispose()


def test_week_advance_and_reset_restore_the_start_demonstration(tmp_path: Path):
    app = _app(tmp_path)
    session = app.state.Session()
    try:
        start_synthetic_demonstration(session)
        session.commit()
        start_activities = _count(session, ActivityContext, SYNTHETIC_ORG_ID)
        start_recommendations = _count(session, Recommendation, SYNTHETIC_ORG_ID)
        weekly = advance_synthetic_demonstration(session, weeks=2)
        session.commit()
        assert weekly["current_date"] == "2026-03-16"
        assert weekly["last_advance_unit"] == "weeks"
        assert weekly["workbook_version"] == "v2"
        restored = reset_synthetic_demonstration(session)
        session.commit()
        assert restored["current_date"] == SYNTHETIC_START_DATE.isoformat()
        assert restored["workbook_version"] == "v1"
        assert restored["loaded"] is True
        assert _activity(session, "syn_em_harbour_pricing") is None
        harbour = _snapshot(session, "syn_dl_harbour_plant")
        assert harbour.outstanding_action_status == "no next action recorded"
        torvik = session.scalars(
            select(SyntheticExcelExtract).where(
                SyntheticExcelExtract.excel_opportunity_id == "syn_xl_torvik_camera"
            )
        ).one()
        assert torvik.deal_value == "67000"
        northline = _snapshot(session, "syn_dl_northline_fleet")
        assert northline.value == "198000"
        assert _count(session, ActivityContext, SYNTHETIC_ORG_ID) == start_activities
        assert _count(session, Recommendation, SYNTHETIC_ORG_ID) == start_recommendations
        timeline = read_synthetic_timeline(session)
        assert timeline.current_date == SYNTHETIC_START_DATE
        assert "syn_em_harbour_pricing" not in (timeline.released_event_ids or [])
    finally:
        session.close()
        app.state.engine.dispose()


def test_timeline_demonstration_stays_isolated(tmp_path: Path):
    app = _app(tmp_path)
    client = TestClient(app)
    session = app.state.Session()
    other = tmp_path / "other-test"
    other.mkdir()
    standin_app = _app(other)
    standin_session = standin_app.state.Session()
    try:
        with client:
            helios_before = _helios_fingerprint(session)
            live_before = _live_fingerprint(session)
            overview_before = client.get("/api/overview").json()["totals"]
            token_before = get_secret(HUBSPOT_TOKEN)
            clock_before = datetime.now(timezone.utc)
            wall_before = date.today()
            standin_before = read_synthetic_timeline(standin_session).current_date

            started = client.post("/api/synthetic/timeline/start")
            assert started.status_code == 200
            advanced = client.post("/api/synthetic/timeline/advance", json={"days": 7})
            assert advanced.status_code == 200
            weekly = client.post("/api/synthetic/timeline/advance", json={"weeks": 1})
            assert weekly.status_code == 200
            reset = client.post("/api/synthetic/timeline/reset")
            assert reset.status_code == 200
            assert reset.json()["current_date"] == SYNTHETIC_START_DATE.isoformat()
            refused = client.post("/api/synthetic/timeline/advance", json={"days": 1, "weeks": 1})
            assert refused.status_code == 400

            session.expire_all()
            standin_session.expire_all()
            assert _helios_fingerprint(session) == helios_before
            assert _live_fingerprint(session) == live_before
            assert client.get("/api/overview").json()["totals"] == overview_before
            deals = client.get("/api/deals").json()
            assert all(item.get("data_origin") == "demo" for item in deals["items"])
            assert get_secret(HUBSPOT_TOKEN) == token_before
            assert date.today() == wall_before
            assert (datetime.now(timezone.utc) - clock_before).total_seconds() < 30
            assert read_synthetic_timeline(standin_session).current_date == standin_before
            assert _count(session, OpportunitySnapshot, LIVE_ORG_ID) == 0
            assert _count(session, Recommendation, DEMO_ORG_ID) == _count(session, Recommendation, DEMO_ORG_ID)
            synthetic_recs = list(
                session.scalars(select(Recommendation).where(Recommendation.organisation_id == SYNTHETIC_ORG_ID))
            )
            assert synthetic_recs
            assert all(row.data_origin == "synthetic" for row in synthetic_recs)
            try:
                advance_synthetic_demonstration(session, days=0, weeks=0)
                raise AssertionError("empty advance should have been refused")
            except IsolationError:
                session.rollback()
    finally:
        session.close()
        standin_session.close()
        app.state.engine.dispose()
        standin_app.state.engine.dispose()
