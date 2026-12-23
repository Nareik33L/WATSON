"""Phase 1 foundation. No live HubSpot or Microsoft call is made."""

from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import func, select, text

from watson.api.app import create_app
from watson.config import ROOT, Settings
from watson.db.models import ActivityContext, OpportunitySnapshotHistory, SourceCheckpoint
from watson.services.credentials import HUBSPOT_TOKEN, get_secret, reset_memory
from watson.services.sync_worker import BatchError, commit_batch, ensure_foundation
from watson.tenant import DEMO_ORG_ID

TOKEN = "pat-phase1-local-token-value-123"


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        host="127.0.0.1",
        port=8741,
        open_browser=False,
        database_path=tmp_path / "command.db",
        log_level="WARNING",
        root=ROOT,
        frontend_dist=tmp_path / "dist",
        config_files=[],
        ollama_url="http://127.0.0.1:9",
        ollama_model="",
    )


def _client(tmp_path: Path) -> TestClient:
    reset_memory()
    app = create_app(_settings(tmp_path))
    client = TestClient(app)
    client.app = app
    return client


def test_system_status_starts_disconnected(tmp_path: Path):
    client = _client(tmp_path)
    try:
        with client:
            status = client.get("/api/system-status")
            assert status.status_code == 200
            body = status.json()
            assert body["hubspot_connected"] is False
            assert body["excel_connected"] is False
            assert body["live_integrations"] == "disconnected"
            assert {item["key"] for item in body["sources"]} == {"hubspot", "excel_graph"}
            assert all(item["connected"] is False for item in body["sources"])
            coverage = body["hubspot_activity_coverage"]
            assert {row["activity_type"] for row in coverage} == {
                "deals",
                "companies",
                "contacts",
                "notes",
                "emails",
                "calls",
                "meetings",
                "tasks",
            }
            assert all(row["available"] is False and row["monitored"] is False for row in coverage)
            assert all(row["unavailable_reason"] == "disconnected" for row in coverage)
            assert all(row["last_successful_check"] is None for row in coverage)
            deals = client.get("/api/deals").json()["items"]
            assert any(item["id"] == "opp_lumen_fleet" for item in deals)
    finally:
        client.app.state.engine.dispose()


def test_hubspot_token_stays_out_of_sqlite_and_responses(tmp_path: Path):
    client = _client(tmp_path)
    try:
        with client:
            saved = client.patch("/api/settings", json={"hubspot_token": TOKEN})
            assert saved.status_code == 200
            encoded = saved.text
            assert TOKEN not in encoded
            assert saved.json()["hubspot_token_stored"] is True
            assert saved.json()["hubspot_connected"] is False
            assert TOKEN not in client.get("/api/settings").text
            assert TOKEN not in client.get("/api/system-status").text
            assert TOKEN not in client.get("/api/activity").text
            assert get_secret(HUBSPOT_TOKEN) == TOKEN
            db_bytes = (tmp_path / "command.db").read_bytes()
            assert TOKEN.encode("utf-8") not in db_bytes
            cleared = client.patch("/api/settings", json={"hubspot_token": ""})
            assert cleared.json()["hubspot_token_stored"] is False
            assert get_secret(HUBSPOT_TOKEN) == ""
    finally:
        client.app.state.engine.dispose()


def test_failed_batch_does_not_advance_checkpoint(tmp_path: Path):
    settings = _settings(tmp_path)
    app = create_app(settings)
    session = app.state.Session()
    try:
        ensure_foundation(session, DEMO_ORG_ID)
        session.commit()
        commit_batch(
            session,
            organisation_id=DEMO_ORG_ID,
            source_key="hubspot",
            events=[_event("evt-1", "Proposal")],
            checkpoint_after="cursor-1",
        )
        session.commit()
        try:
            commit_batch(
                session,
                organisation_id=DEMO_ORG_ID,
                source_key="hubspot",
                events=[_event("evt-2", "Negotiation"), _event("evt-3", "Commit")],
                checkpoint_after="cursor-2",
                fail_after=1,
            )
            session.commit()
            raise AssertionError("The failed batch committed.")
        except BatchError:
            session.rollback()
        checkpoint = session.scalars(
            select(SourceCheckpoint).where(
                SourceCheckpoint.organisation_id == DEMO_ORG_ID,
                SourceCheckpoint.source_key == "hubspot",
            )
        ).one()
        assert checkpoint.cursor == "cursor-1"
        count = session.scalar(select(func.count()).select_from(ActivityContext))
        assert count == 1
    finally:
        session.close()
        app.state.engine.dispose()


def test_replay_and_unchanged_reread_do_not_duplicate_or_write_history(tmp_path: Path):
    settings = _settings(tmp_path)
    app = create_app(settings)
    session = app.state.Session()
    try:
        ensure_foundation(session, DEMO_ORG_ID)
        session.commit()
        event = _event("evt-1", "Proposal")
        commit_batch(
            session,
            organisation_id=DEMO_ORG_ID,
            source_key="hubspot",
            events=[event],
            checkpoint_after="cursor-1",
        )
        session.commit()
        commit_batch(
            session,
            organisation_id=DEMO_ORG_ID,
            source_key="hubspot",
            events=[event],
            checkpoint_after="cursor-1",
        )
        session.commit()
        activities = session.scalar(select(func.count()).select_from(ActivityContext))
        history = session.scalar(select(func.count()).select_from(OpportunitySnapshotHistory))
        assert activities == 1
        assert history == 0
        changed = _event("evt-2", "Negotiation")
        commit_batch(
            session,
            organisation_id=DEMO_ORG_ID,
            source_key="hubspot",
            events=[changed],
            checkpoint_after="cursor-2",
        )
        session.commit()
        history = session.scalar(select(func.count()).select_from(OpportunitySnapshotHistory))
        assert history == 1
    finally:
        session.close()
        app.state.engine.dispose()


def test_context_store_migration_is_recorded(tmp_path: Path):
    app = create_app(_settings(tmp_path))
    try:
        with app.state.engine.connect() as connection:
            versions = {row[0] for row in connection.execute(text("SELECT version FROM schema_migrations"))}
        assert "001_initial" in versions
        assert "002_context_store" in versions
        assert "003_recommendation_decisions" in versions
    finally:
        app.state.engine.dispose()


def test_demo_reset_keeps_context_checkpoint(tmp_path: Path):
    client = _client(tmp_path)
    session = client.app.state.Session()
    try:
        with client:
            ensure_foundation(session, DEMO_ORG_ID)
            commit_batch(
                session,
                organisation_id=DEMO_ORG_ID,
                source_key="hubspot",
                events=[_event("evt-1", "Proposal")],
                checkpoint_after="cursor-keep",
            )
            session.commit()
            assert client.post("/api/demo/reset").status_code == 200
            session.expire_all()
            checkpoint = session.scalars(
                select(SourceCheckpoint).where(
                    SourceCheckpoint.organisation_id == DEMO_ORG_ID,
                    SourceCheckpoint.source_key == "hubspot",
                )
            ).one()
            assert checkpoint.cursor == "cursor-keep"
            assert client.get("/api/customers").json()["items"]
    finally:
        session.close()
        client.app.state.engine.dispose()


def _event(event_id: str, stage: str) -> dict:
    return {
        "dedup_key": f"hubspot:deal:opp-1:{event_id}",
        "source_event_id": event_id,
        "occurred_at": "2026-12-23T09:00:00Z",
        "event_type": "deal_update",
        "measure": "record_update",
        "customer_ref": "co-1",
        "opportunity_ref": "opp-1",
        "summary": f"Stage is {stage}.",
        "source_reference": "hubspot:deal:opp-1",
        "snapshot": {
            "display_name": "Fixture opportunity",
            "customer_ref": "co-1",
            "stage": stage,
            "value": "1000",
            "currency": "GBP",
            "close_date": "2026-06-30",
            "coverage": "incomplete",
            "summary": f"Stage is {stage}.",
        },
    }
