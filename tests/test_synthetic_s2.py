"""S2 synthetic HubSpot adapter. Temporary databases only. No Excel workbook."""

from __future__ import annotations

import inspect
from pathlib import Path

from sqlalchemy import func, select

from watson.api.app import create_app
from watson.config import ROOT, Settings
from watson.db.models import (
    ActivityContext,
    ContextSource,
    Customer,
    CustomerContext,
    Opportunity,
    OpportunitySnapshot,
    OpportunitySnapshotHistory,
    SourceCheckpoint,
    SourceRef,
)
from watson.seed.synthetic_hubspot import COMPANIES, DEALS
from watson.services.credentials import HUBSPOT_TOKEN, get_secret, reset_memory
from watson.services.isolation import IsolationError, assert_temporary_test_database
from watson.services.synthetic import SYNTHETIC_START_DATE, advance_synthetic_timeline
from watson.services.synthetic_hubspot import extract_synthetic_hubspot, load_synthetic_hubspot
from watson.tenant import (
    DEMO_ORG_ID,
    LIVE_ORG_ID,
    SYNTHETIC_EXCEL_SOURCE,
    SYNTHETIC_HUBSPOT_SOURCE,
    SYNTHETIC_ORG_ID,
)

DEPLOYMENT_DB = ROOT / "data" / "command.db"
HELIOS_NAMES = {
    "Helios Industrial",
    "Northwind Fabrication",
    "Plant retrofit",
}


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
    return {
        "customers": sorted(
            row.id for row in session.scalars(select(Customer).where(Customer.organisation_id == DEMO_ORG_ID))
        ),
        "opportunities": sorted(
            row.id
            for row in session.scalars(select(Opportunity).where(Opportunity.organisation_id == DEMO_ORG_ID))
        ),
    }


def _live_fingerprint(session) -> dict:
    return {
        "snapshots": _count(session, OpportunitySnapshot, LIVE_ORG_ID),
        "customers": _count(session, CustomerContext, LIVE_ORG_ID),
        "activities": _count(session, ActivityContext, LIVE_ORG_ID),
        "checkpoints": [
            (row.source_key, row.cursor, row.watermark)
            for row in session.scalars(
                select(SourceCheckpoint)
                .where(SourceCheckpoint.organisation_id == LIVE_ORG_ID)
                .order_by(SourceCheckpoint.source_key)
            )
        ],
    }


def test_adapter_has_no_hubspot_client_or_credentials():
    import watson.services.synthetic_hubspot as adapter

    source = inspect.getsource(adapter)
    assert "HubSpotClient" not in source
    assert "get_secret" not in source
    assert "api.hubapi.com" not in source
    assert "WATSON_HUBSPOT_URL" not in source
    extracted = extract_synthetic_hubspot(SYNTHETIC_START_DATE)
    assert extracted["events"]
    assert extracted["pack"] == "synthetic-hubspot-s2"
    assert all(str(event.get("source_event_id") or "").startswith("syn_") for event in extracted["events"])
    assert all("hubspot.com" not in str((event.get("source_ref") or {}).get("deep_link") or "") for event in extracted["events"])


def test_synthetic_hubspot_pack_loads_only_into_org_synthetic(tmp_path: Path):
    app = _app(tmp_path)
    session = app.state.Session()
    try:
        helios_before = _helios_fingerprint(session)
        live_before = _live_fingerprint(session)
        token_before = get_secret(HUBSPOT_TOKEN)
        result = load_synthetic_hubspot(session)
        session.commit()
        assert result["ok"] is True
        assert result["organisation_id"] == SYNTHETIC_ORG_ID
        assert result["source"] == SYNTHETIC_HUBSPOT_SOURCE
        assert result["as_of"] == SYNTHETIC_START_DATE.isoformat()
        snapshots = list(
            session.scalars(
                select(OpportunitySnapshot).where(OpportunitySnapshot.organisation_id == SYNTHETIC_ORG_ID)
            )
        )
        customers = list(
            session.scalars(
                select(CustomerContext).where(CustomerContext.organisation_id == SYNTHETIC_ORG_ID)
            )
        )
        activities = list(
            session.scalars(
                select(ActivityContext).where(ActivityContext.organisation_id == SYNTHETIC_ORG_ID)
            )
        )
        refs = list(session.scalars(select(SourceRef).where(SourceRef.organisation_id == SYNTHETIC_ORG_ID)))
        assert len(snapshots) == len(DEALS)
        assert len(customers) == len(COMPANIES)
        assert activities
        assert refs
        assert all(row.source_system == SYNTHETIC_HUBSPOT_SOURCE for row in snapshots)
        assert all(row.source_system == SYNTHETIC_HUBSPOT_SOURCE for row in customers)
        assert all(row.source_system == SYNTHETIC_HUBSPOT_SOURCE for row in activities)
        assert all(row.source_system == SYNTHETIC_HUBSPOT_SOURCE for row in refs)
        assert all(row.source_opportunity_id.startswith("syn_") for row in snapshots)
        assert all(row.source_customer_id.startswith("syn_") for row in customers)
        assert all(row.external_id.startswith("syn_") for row in refs)
        assert all("hubspot.com" not in (row.deep_link or "") for row in refs)
        names = {row.display_name for row in customers}
        assert "Westmere Ports" in names
        assert "Harbour & Pike Foods" in names
        assert names.isdisjoint(HELIOS_NAMES)
        source = session.scalars(
            select(ContextSource).where(
                ContextSource.organisation_id == SYNTHETIC_ORG_ID,
                ContextSource.key == SYNTHETIC_HUBSPOT_SOURCE,
            )
        ).one()
        excel = session.scalars(
            select(ContextSource).where(
                ContextSource.organisation_id == SYNTHETIC_ORG_ID,
                ContextSource.key == SYNTHETIC_EXCEL_SOURCE,
            )
        ).one()
        assert source.status == "loaded"
        assert excel.status == "not_loaded"
        excel_checkpoint = session.scalars(
            select(SourceCheckpoint).where(
                SourceCheckpoint.organisation_id == SYNTHETIC_ORG_ID,
                SourceCheckpoint.source_key == SYNTHETIC_EXCEL_SOURCE,
            )
        ).one()
        hubspot_checkpoint = session.scalars(
            select(SourceCheckpoint).where(
                SourceCheckpoint.organisation_id == SYNTHETIC_ORG_ID,
                SourceCheckpoint.source_key == SYNTHETIC_HUBSPOT_SOURCE,
            )
        ).one()
        assert hubspot_checkpoint.cursor
        assert excel_checkpoint.cursor == ""
        live_hubspot = session.scalars(
            select(SourceCheckpoint).where(
                SourceCheckpoint.organisation_id == LIVE_ORG_ID,
                SourceCheckpoint.source_key == "hubspot",
            )
        ).one()
        assert live_hubspot.cursor == ""
        assert _helios_fingerprint(session) == helios_before
        assert _live_fingerprint(session) == live_before
        assert get_secret(HUBSPOT_TOKEN) == token_before
        assert _count(session, OpportunitySnapshot, LIVE_ORG_ID) == 0
        helios_opp_ids = {
            row.id for row in session.scalars(select(Opportunity).where(Opportunity.organisation_id == DEMO_ORG_ID))
        }
        assert helios_opp_ids.isdisjoint({row.source_opportunity_id for row in snapshots})
    finally:
        session.close()
        app.state.engine.dispose()


def test_synthetic_hubspot_exercises_four_activity_measures(tmp_path: Path):
    app = _app(tmp_path)
    session = app.state.Session()
    try:
        load_synthetic_hubspot(session)
        session.commit()
        measures = {
            row.measure
            for row in session.scalars(
                select(ActivityContext).where(ActivityContext.organisation_id == SYNTHETIC_ORG_ID)
            )
        }
        assert "customer_engagement" in measures
        assert "internal_activity" in measures
        assert "record_update" in measures
        westmere = session.scalars(
            select(OpportunitySnapshot).where(
                OpportunitySnapshot.organisation_id == SYNTHETIC_ORG_ID,
                OpportunitySnapshot.source_opportunity_id == "syn_dl_westmere_berth",
            )
        ).one()
        assert westmere.last_progression_at
        assert westmere.close_date == "2026-04-24"
        history = list(
            session.scalars(
                select(OpportunitySnapshotHistory).where(
                    OpportunitySnapshotHistory.organisation_id == SYNTHETIC_ORG_ID,
                    OpportunitySnapshotHistory.source_opportunity_id == "syn_dl_westmere_berth",
                )
            )
        )
        assert history
        alder = session.scalars(
            select(OpportunitySnapshot).where(
                OpportunitySnapshot.source_opportunity_id == "syn_dl_alder_pilot"
            )
        ).one()
        assert alder.last_customer_engagement_at.startswith("2026-03-01")
        redfern_note = session.scalars(
            select(ActivityContext).where(ActivityContext.source_event_id == "syn_nt_redfern_objection")
        ).one()
        assert redfern_note.measure == "internal_activity"
        redfern = session.scalars(
            select(OpportunitySnapshot).where(
                OpportunitySnapshot.source_opportunity_id == "syn_dl_redfern_quality"
            )
        ).one()
        assert redfern.last_customer_engagement_at
        assert redfern.last_internal_activity_at
        unknown = session.scalars(
            select(ActivityContext).where(ActivityContext.source_event_id == "syn_mt_alder_unknown")
        ).one()
        assert unknown.measure == "unknown"
        booked = session.scalars(
            select(ActivityContext).where(ActivityContext.source_event_id == "syn_mt_alder_booked")
        ).one()
        assert booked.measure == "unverified"
        open_task = session.scalars(
            select(ActivityContext).where(ActivityContext.source_event_id == "syn_tk_quill_pack")
        ).one()
        assert open_task.measure == "unverified"
        harbour = session.scalars(
            select(OpportunitySnapshot).where(
                OpportunitySnapshot.source_opportunity_id == "syn_dl_harbour_plant"
            )
        ).one()
        assert harbour.outstanding_action_status == "no next action recorded"
        training = session.scalars(
            select(OpportunitySnapshot).where(
                OpportunitySnapshot.source_opportunity_id == "syn_dl_redfern_training"
            )
        ).one()
        assert training.display_name == "Quality Suite training add-on"
        assert training.last_progression_at == ""
        assert training.last_record_update_at
    finally:
        session.close()
        app.state.engine.dispose()


def test_future_synthetic_events_wait_for_the_synthetic_date(tmp_path: Path):
    app = _app(tmp_path)
    session = app.state.Session()
    try:
        load_synthetic_hubspot(session)
        session.commit()
        missing = session.scalars(
            select(ActivityContext).where(ActivityContext.source_event_id == "syn_em_harbour_pricing")
        ).first()
        later_note = session.scalars(
            select(ActivityContext).where(ActivityContext.source_event_id == "syn_nt_westmere_later")
        ).first()
        assert missing is None
        assert later_note is None
        advance_synthetic_timeline(session, days=5)
        load_synthetic_hubspot(session)
        session.commit()
        arrived = session.scalars(
            select(ActivityContext).where(ActivityContext.source_event_id == "syn_em_harbour_pricing")
        ).one()
        assert arrived.measure == "customer_engagement"
        assert arrived.organisation_id == SYNTHETIC_ORG_ID
        still_later = session.scalars(
            select(ActivityContext).where(ActivityContext.source_event_id == "syn_nt_westmere_later")
        ).first()
        assert still_later is None
    finally:
        session.close()
        app.state.engine.dispose()


def test_unchanged_reload_creates_no_duplicates(tmp_path: Path):
    app = _app(tmp_path)
    session = app.state.Session()
    try:
        load_synthetic_hubspot(session)
        session.commit()
        first = {
            "snapshots": _count(session, OpportunitySnapshot, SYNTHETIC_ORG_ID),
            "history": _count(session, OpportunitySnapshotHistory, SYNTHETIC_ORG_ID),
            "activities": _count(session, ActivityContext, SYNTHETIC_ORG_ID),
            "customers": _count(session, CustomerContext, SYNTHETIC_ORG_ID),
        }
        load_synthetic_hubspot(session)
        session.commit()
        assert _count(session, OpportunitySnapshot, SYNTHETIC_ORG_ID) == first["snapshots"]
        assert _count(session, OpportunitySnapshotHistory, SYNTHETIC_ORG_ID) == first["history"]
        assert _count(session, ActivityContext, SYNTHETIC_ORG_ID) == first["activities"]
        assert _count(session, CustomerContext, SYNTHETIC_ORG_ID) == first["customers"]
    finally:
        session.close()
        app.state.engine.dispose()


def test_synthetic_hubspot_load_refuses_other_organisations(tmp_path: Path):
    app = _app(tmp_path)
    session = app.state.Session()
    try:
        for organisation_id in (DEMO_ORG_ID, LIVE_ORG_ID):
            try:
                load_synthetic_hubspot(session, organisation_id=organisation_id)
                raise AssertionError("synthetic HubSpot loaded outside org_synthetic")
            except IsolationError:
                session.rollback()
        assert _count(session, OpportunitySnapshot, SYNTHETIC_ORG_ID) == 0
        assert _count(session, OpportunitySnapshot, LIVE_ORG_ID) == 0
    finally:
        session.close()
        app.state.engine.dispose()


def test_startup_still_does_not_load_the_synthetic_pack(tmp_path: Path):
    app = _app(tmp_path)
    session = app.state.Session()
    try:
        source = session.scalars(
            select(ContextSource).where(
                ContextSource.organisation_id == SYNTHETIC_ORG_ID,
                ContextSource.key == SYNTHETIC_HUBSPOT_SOURCE,
            )
        ).one()
        assert source.status == "not_loaded"
        assert _count(session, OpportunitySnapshot, SYNTHETIC_ORG_ID) == 0
        assert _count(session, ActivityContext, SYNTHETIC_ORG_ID) == 0
    finally:
        session.close()
        app.state.engine.dispose()
