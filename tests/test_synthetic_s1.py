"""S1 isolation contract. Temporary databases only. No portfolio load."""

from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import func, select, text

from watson.api.app import create_app
from watson.config import ROOT, Settings
from watson.db.models import (
    ActivityContext,
    ContextSource,
    Customer,
    CustomerContext,
    Opportunity,
    OpportunitySnapshot,
    Organisation,
    Recommendation,
    SourceCheckpoint,
    SyntheticTimeline,
)
from watson.services.credentials import HUBSPOT_TOKEN, get_secret, reset_memory
from watson.services.hubspot.ingest import refresh_hubspot
from watson.services.isolation import IsolationError, assert_temporary_test_database
from watson.services.recommendations import record_recommendation
from watson.services.snapshots import upsert_opportunity_snapshot
from watson.services.sync_worker import commit_batch, ensure_foundation
from watson.services.synthetic import (
    SYNTHETIC_START_DATE,
    advance_synthetic_timeline,
    ensure_synthetic_environment,
    read_synthetic_timeline,
    reset_synthetic,
    reset_synthetic_timeline,
    write_synthetic_snapshot,
)
from watson.tenant import (
    DEMO_ORG_ID,
    LIVE_ORG_ID,
    SYNTHETIC_EXCEL_SOURCE,
    SYNTHETIC_HUBSPOT_SOURCE,
    SYNTHETIC_ORG_ID,
)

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
    customers = list(session.scalars(select(Customer).where(Customer.organisation_id == DEMO_ORG_ID)))
    opportunities = list(
        session.scalars(select(Opportunity).where(Opportunity.organisation_id == DEMO_ORG_ID))
    )
    return {
        "customers": len(customers),
        "opportunities": len(opportunities),
        "customer_ids": sorted(row.id for row in customers),
        "opportunity_ids": sorted(row.id for row in opportunities),
        "close_dates": sorted(str(row.close_date) for row in opportunities),
        "values": sorted(row.value for row in opportunities),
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
        "recommendations": _count(session, Recommendation, LIVE_ORG_ID),
    }


def test_migration_registers_synthetic_isolation_schema(tmp_path: Path):
    app = _app(tmp_path)
    try:
        with app.state.engine.connect() as connection:
            versions = {row[0] for row in connection.execute(text("SELECT version FROM schema_migrations"))}
            tables = {
                row[0]
                for row in connection.execute(text("SELECT name FROM sqlite_master WHERE type='table'"))
            }
        assert "005_synthetic_isolation" in versions
        assert "synthetic_timeline" in tables
    finally:
        app.state.engine.dispose()


def test_startup_registers_empty_synthetic_environment(tmp_path: Path):
    app = _app(tmp_path)
    session = app.state.Session()
    try:
        org = session.get(Organisation, SYNTHETIC_ORG_ID)
        assert org is not None
        assert org.data_origin == "synthetic"
        assert org.name == "Synthetic sales environment"
        sources = {
            row.key: row
            for row in session.scalars(
                select(ContextSource).where(ContextSource.organisation_id == SYNTHETIC_ORG_ID)
            )
        }
        assert set(sources) == {SYNTHETIC_HUBSPOT_SOURCE, SYNTHETIC_EXCEL_SOURCE}
        assert sources[SYNTHETIC_HUBSPOT_SOURCE].status == "not_loaded"
        assert sources[SYNTHETIC_EXCEL_SOURCE].status == "not_loaded"
        assert "hubspot" not in sources
        assert "excel_graph" not in sources
        timeline = read_synthetic_timeline(session)
        assert timeline.organisation_id == SYNTHETIC_ORG_ID
        assert timeline.data_origin == "synthetic"
        assert timeline.start_date == SYNTHETIC_START_DATE
        assert timeline.current_date == SYNTHETIC_START_DATE
        assert _count(session, OpportunitySnapshot, SYNTHETIC_ORG_ID) == 0
        assert _count(session, CustomerContext, SYNTHETIC_ORG_ID) == 0
        assert _count(session, ActivityContext, SYNTHETIC_ORG_ID) == 0
        helios = session.get(Organisation, DEMO_ORG_ID)
        live = session.get(Organisation, LIVE_ORG_ID)
        assert helios is not None and helios.data_origin == "demo"
        assert live is None or live.data_origin == "live"
    finally:
        session.close()
        app.state.engine.dispose()


def test_helios_dashboard_totals_ignore_synthetic_registration(tmp_path: Path):
    app = _app(tmp_path)
    client = TestClient(app)
    try:
        with client:
            before = client.get("/api/overview").json()
            session = app.state.Session()
            write_synthetic_snapshot(
                session,
                source_system=SYNTHETIC_HUBSPOT_SOURCE,
                source_opportunity_id="syn_probe_deal",
                display_name="Isolation probe",
            )
            session.commit()
            session.close()
            after = client.get("/api/overview").json()
            assert after["totals"] == before["totals"]
            deals = client.get("/api/deals").json()
            assert all(item.get("data_origin") == "demo" for item in deals["items"])
            live = deals["live"]
            assert live["hidden"] is True
            assert live["items"] == []
    finally:
        app.state.engine.dispose()


def test_synthetic_writes_cannot_enter_helios_or_live(tmp_path: Path):
    app = _app(tmp_path)
    session = app.state.Session()
    try:
        for organisation_id in (DEMO_ORG_ID, LIVE_ORG_ID):
            for source in (SYNTHETIC_HUBSPOT_SOURCE, SYNTHETIC_EXCEL_SOURCE):
                try:
                    upsert_opportunity_snapshot(
                        session,
                        organisation_id=organisation_id,
                        source_system=source,
                        source_opportunity_id="syn_cross_write",
                        fields={"display_name": "Must not land"},
                    )
                    raise AssertionError("synthetic source wrote outside org_synthetic")
                except IsolationError:
                    session.rollback()
        try:
            record_recommendation(
                session,
                organisation_id=LIVE_ORG_ID,
                opportunity_ref="deal-1",
                customer_ref="co-1",
                action_key="review",
                basis_key="probe",
                evidence_ids=["syn_ev"],
                circumstances={"probe": "1"},
                text="Synthetic recommendation must not land on live.",
                data_origin="synthetic",
            )
            raise AssertionError("synthetic recommendation wrote to org_live")
        except IsolationError:
            session.rollback()
        try:
            record_recommendation(
                session,
                organisation_id=DEMO_ORG_ID,
                opportunity_ref="opp_lumen_fleet",
                customer_ref="cus_lumen",
                action_key="review",
                basis_key="probe",
                evidence_ids=["syn_ev"],
                circumstances={"probe": "1"},
                text="Synthetic recommendation must not land on Helios.",
                data_origin="synthetic",
            )
            raise AssertionError("synthetic recommendation wrote to org_helios")
        except IsolationError:
            session.rollback()
        assert _count(session, OpportunitySnapshot, DEMO_ORG_ID) == 0
        assert _count(session, OpportunitySnapshot, LIVE_ORG_ID) == 0
        assert _count(session, Recommendation, SYNTHETIC_ORG_ID) == 0
    finally:
        session.close()
        app.state.engine.dispose()


def test_helios_and_live_writes_cannot_enter_synthetic(tmp_path: Path):
    app = _app(tmp_path)
    session = app.state.Session()
    try:
        for source in ("hubspot", "excel_graph", "outlook"):
            try:
                upsert_opportunity_snapshot(
                    session,
                    organisation_id=SYNTHETIC_ORG_ID,
                    source_system=source,
                    source_opportunity_id="hs_cross_write",
                    fields={"display_name": "Must not land"},
                )
                raise AssertionError("non-synthetic source wrote into org_synthetic")
            except IsolationError:
                session.rollback()
        try:
            ensure_foundation(session, SYNTHETIC_ORG_ID)
            raise AssertionError("live foundation registered on org_synthetic")
        except IsolationError:
            session.rollback()
        try:
            commit_batch(
                session,
                organisation_id=SYNTHETIC_ORG_ID,
                source_key="hubspot",
                events=[],
                checkpoint_after="nope",
            )
            raise AssertionError("live-shaped batch wrote into org_synthetic")
        except IsolationError:
            session.rollback()
        try:
            refresh_hubspot(session, tmp_path / "command.db", organisation_id=SYNTHETIC_ORG_ID)
            raise AssertionError("live HubSpot ingest wrote into org_synthetic")
        except IsolationError:
            session.rollback()
        try:
            refresh_hubspot(session, tmp_path / "command.db", organisation_id=DEMO_ORG_ID)
            raise AssertionError("live HubSpot ingest wrote into org_helios")
        except IsolationError:
            session.rollback()
        try:
            record_recommendation(
                session,
                organisation_id=SYNTHETIC_ORG_ID,
                opportunity_ref="syn_probe_deal",
                customer_ref="syn_probe_company",
                action_key="review",
                basis_key="probe",
                evidence_ids=["ev-1"],
                circumstances={"probe": "1"},
                text="Live recommendation must not land on synthetic.",
                data_origin="live",
            )
            raise AssertionError("live recommendation wrote to org_synthetic")
        except IsolationError:
            session.rollback()
        sources = {
            row.key
            for row in session.scalars(
                select(ContextSource).where(ContextSource.organisation_id == SYNTHETIC_ORG_ID)
            )
        }
        assert sources == {SYNTHETIC_HUBSPOT_SOURCE, SYNTHETIC_EXCEL_SOURCE}
        assert _count(session, OpportunitySnapshot, SYNTHETIC_ORG_ID) == 0
    finally:
        session.close()
        app.state.engine.dispose()


def test_allowed_synthetic_probe_stays_on_org_synthetic(tmp_path: Path):
    app = _app(tmp_path)
    session = app.state.Session()
    try:
        write_synthetic_snapshot(
            session,
            source_system=SYNTHETIC_HUBSPOT_SOURCE,
            source_opportunity_id="syn_probe_hs",
            display_name="Synthetic HubSpot probe",
        )
        write_synthetic_snapshot(
            session,
            source_system=SYNTHETIC_EXCEL_SOURCE,
            source_opportunity_id="syn_probe_xl",
            display_name="Synthetic Excel probe",
        )
        session.commit()
        rows = list(
            session.scalars(
                select(OpportunitySnapshot).where(OpportunitySnapshot.organisation_id == SYNTHETIC_ORG_ID)
            )
        )
        assert {row.source_system for row in rows} == {SYNTHETIC_HUBSPOT_SOURCE, SYNTHETIC_EXCEL_SOURCE}
        assert all(row.source_opportunity_id.startswith("syn_") for row in rows)
        assert _count(session, OpportunitySnapshot, LIVE_ORG_ID) == 0
        helios_ids = {
            row.id for row in session.scalars(select(Opportunity).where(Opportunity.organisation_id == DEMO_ORG_ID))
        }
        assert "syn_probe_hs" not in helios_ids
        assert "syn_probe_xl" not in helios_ids
    finally:
        session.close()
        app.state.engine.dispose()


def test_resets_do_not_cross_environments(tmp_path: Path):
    app = _app(tmp_path)
    client = TestClient(app)
    session = app.state.Session()
    try:
        with client:
            write_synthetic_snapshot(
                session,
                source_system=SYNTHETIC_HUBSPOT_SOURCE,
                source_opportunity_id="syn_probe_keep",
                display_name="Keep until synthetic reset",
            )
            record_recommendation(
                session,
                organisation_id=LIVE_ORG_ID,
                opportunity_ref="deal-live",
                customer_ref="co-live",
                action_key="review",
                basis_key="live-probe",
                evidence_ids=["live-ev"],
                circumstances={"gate": "hidden"},
                text="Live decision history must survive synthetic and Helios reset.",
            )
            session.commit()
            helios_before = _helios_fingerprint(session)
            live_before = _live_fingerprint(session)
            token_before = get_secret(HUBSPOT_TOKEN)

            reset_synthetic(session)
            session.commit()
            session.expire_all()
            assert _helios_fingerprint(session) == helios_before
            assert _live_fingerprint(session) == live_before
            assert get_secret(HUBSPOT_TOKEN) == token_before
            assert _count(session, OpportunitySnapshot, SYNTHETIC_ORG_ID) == 0
            org = session.get(Organisation, SYNTHETIC_ORG_ID)
            assert org is not None and org.data_origin == "synthetic"
            timeline = read_synthetic_timeline(session)
            assert timeline.current_date == SYNTHETIC_START_DATE

            write_synthetic_snapshot(
                session,
                source_system=SYNTHETIC_EXCEL_SOURCE,
                source_opportunity_id="syn_probe_after_reset",
                display_name="Present before Helios reset",
            )
            session.commit()
            assert client.post("/api/demo/reset").status_code == 200
            session.expire_all()
            assert _count(session, OpportunitySnapshot, SYNTHETIC_ORG_ID) == 1
            assert _live_fingerprint(session)["recommendations"] == live_before["recommendations"]
            assert session.get(Organisation, SYNTHETIC_ORG_ID) is not None
            assert session.get(Organisation, DEMO_ORG_ID) is not None
            live_sources = {
                row.key
                for row in session.scalars(
                    select(ContextSource).where(ContextSource.organisation_id == LIVE_ORG_ID)
                )
            }
            assert live_sources == {"hubspot", "excel_graph"}
    finally:
        session.close()
        app.state.engine.dispose()


def test_synthetic_timeline_cannot_write_outside_org_synthetic(tmp_path: Path):
    app = _app(tmp_path)
    session = app.state.Session()
    other = tmp_path / "other-test"
    other.mkdir()
    standin_app = _app(other)
    standin_session = standin_app.state.Session()
    try:
        helios_before = _helios_fingerprint(session)
        live_before = _live_fingerprint(session)
        standin_before = {
            "helios": _helios_fingerprint(standin_session),
            "live": _live_fingerprint(standin_session),
            "timeline": read_synthetic_timeline(standin_session).current_date,
        }
        clock_before = datetime.now(timezone.utc)
        wall_before = date.today()

        advanced = advance_synthetic_timeline(session, days=7)
        session.commit()
        assert advanced.organisation_id == SYNTHETIC_ORG_ID
        assert advanced.current_date == SYNTHETIC_START_DATE.fromordinal(SYNTHETIC_START_DATE.toordinal() + 7)
        assert advanced.last_advance_amount == 7
        assert advanced.last_advance_unit == "days"

        weekly = advance_synthetic_timeline(session, weeks=2)
        session.commit()
        assert weekly.current_date == SYNTHETIC_START_DATE.fromordinal(SYNTHETIC_START_DATE.toordinal() + 21)
        assert weekly.last_advance_unit == "weeks"

        clock_after = datetime.now(timezone.utc)
        assert date.today() == wall_before
        assert (clock_after - clock_before).total_seconds() < 30
        assert weekly.current_date != date.today()

        session.expire_all()
        standin_session.expire_all()
        assert _helios_fingerprint(session) == helios_before
        assert _live_fingerprint(session) == live_before
        assert _helios_fingerprint(standin_session) == standin_before["helios"]
        assert _live_fingerprint(standin_session) == standin_before["live"]
        assert read_synthetic_timeline(standin_session).current_date == standin_before["timeline"]
        assert _count(session, SyntheticTimeline) == 1
        timeline_orgs = {
            row.organisation_id for row in session.scalars(select(SyntheticTimeline))
        }
        assert timeline_orgs == {SYNTHETIC_ORG_ID}

        restored = reset_synthetic_timeline(session)
        session.commit()
        assert restored.current_date == SYNTHETIC_START_DATE
        assert _helios_fingerprint(session) == helios_before
        assert _live_fingerprint(session) == live_before
        assert date.today() == wall_before
    finally:
        session.close()
        standin_session.close()
        app.state.engine.dispose()
        standin_app.state.engine.dispose()


def test_timeline_refuses_foreign_organisation_rows(tmp_path: Path):
    app = _app(tmp_path)
    session = app.state.Session()
    try:
        session.add(
            SyntheticTimeline(
                id="stl_foreign",
                organisation_id=LIVE_ORG_ID,
                data_origin="live",
                start_date=SYNTHETIC_START_DATE,
                current_date=SYNTHETIC_START_DATE,
                last_advance_amount=0,
                last_advance_unit="",
                workbook_version="",
                released_event_ids=[],
                updated_at=datetime.now(timezone.utc),
            )
        )
        session.flush()
        row = read_synthetic_timeline(session)
        assert row.organisation_id == SYNTHETIC_ORG_ID
        advance_synthetic_timeline(session, days=1)
        session.commit()
        foreign = session.get(SyntheticTimeline, "stl_foreign")
        assert foreign is not None
        assert foreign.current_date == SYNTHETIC_START_DATE
        assert foreign.organisation_id == LIVE_ORG_ID
    finally:
        session.close()
        app.state.engine.dispose()


def test_automated_tests_do_not_open_the_deployment_database(tmp_path: Path):
    settings = _settings(tmp_path)
    assert settings.database_path.resolve() != DEPLOYMENT_DB.resolve()
    try:
        assert_temporary_test_database(DEPLOYMENT_DB, DEPLOYMENT_DB)
        raise AssertionError("deployment database was accepted as a test store")
    except IsolationError:
        pass
    existed = DEPLOYMENT_DB.exists()
    before = DEPLOYMENT_DB.stat().st_mtime if existed else None
    app = create_app(settings)
    try:
        session = app.state.Session()
        ensure_synthetic_environment(session)
        write_synthetic_snapshot(
            session,
            source_system=SYNTHETIC_HUBSPOT_SOURCE,
            source_opportunity_id="syn_probe_temp",
            display_name="Temporary test probe",
        )
        session.commit()
        session.close()
    finally:
        app.state.engine.dispose()
    if existed:
        assert DEPLOYMENT_DB.stat().st_mtime == before
    else:
        assert not DEPLOYMENT_DB.exists()
