"""Stage D clocks, coverage, and classification.

Stand-in ingest only. Simulated encryption and simulated OS credentials are
not deployment proof. Exact HubSpot property mapping remains unresolved.
"""

from __future__ import annotations

import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from watson.api.app import create_app
from watson.config import ROOT, Settings
from watson.db.models import ActivityContext, CustomerContext, OpportunitySnapshot, SourceCheckpoint
from watson.services.credentials import (
    HUBSPOT_TOKEN,
    clear_simulated_os_store,
    enable_simulated_os_store,
    reset_memory,
)
from watson.services.disk_encryption import CONFIRMED_ENCRYPTED, clear_test_verifier, install_test_verifier
from watson.services.hubspot.ingest import classify_activity
from watson.tenant import LIVE_ORG_ID
from hubspot_standin import StandInState, serve_standin

TOKEN = "standin-read-only-token"


@pytest.fixture(autouse=True)
def _reset_doubles():
    clear_test_verifier()
    clear_simulated_os_store()
    reset_memory()
    yield
    clear_test_verifier()
    clear_simulated_os_store()
    reset_memory()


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


def _simulate_live_gates() -> None:
    """Simulated encryption and simulated OS credential store. Not deployment proof."""
    install_test_verifier(
        lambda path: {
            "result": CONFIRMED_ENCRYPTED,
            "method": "in-process test double; simulated encryption, not OS confirmation",
            "volume": str(path),
        }
    )
    enable_simulated_os_store()


def _start_standin(state: StandInState):
    server, current = serve_standin(state)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    return server, current, f"http://{host}:{port}"


def _client(tmp_path: Path) -> TestClient:
    app = create_app(_settings(tmp_path))
    client = TestClient(app)
    client.app = app
    return client


def _snapshot(session) -> OpportunitySnapshot:
    return session.scalars(
        select(OpportunitySnapshot).where(OpportunitySnapshot.source_opportunity_id == "deal-1")
    ).one()


def _clocks(snap: OpportunitySnapshot) -> dict[str, str]:
    return {
        "engagement": snap.last_customer_engagement_at,
        "internal": snap.last_internal_activity_at,
        "progression": snap.last_progression_at,
        "record_update": snap.last_record_update_at,
    }


def _open(tmp_path: Path, monkeypatch, state: StandInState | None = None):
    _simulate_live_gates()
    current_state = state or StandInState()
    if state is None:
        current_state.seed_small()
    server, standin, url = _start_standin(current_state)
    monkeypatch.setenv("WATSON_HUBSPOT_URL", url)
    client = _client(tmp_path)
    return current_state, server, standin, client


def test_first_seen_records_initial_state_and_leaves_progression_unknown(tmp_path: Path, monkeypatch):
    # Simulated encryption and simulated OS store. Not OS confirmation.
    state, server, _standin, client = _open(tmp_path, monkeypatch)
    session = client.app.state.Session()
    try:
        with client:
            client.patch("/api/settings", json={"hubspot_token": TOKEN})
            assert client.post("/api/hubspot/refresh").json()["ok"] is True
            snap = _snapshot(session)
            assert snap.stage == "proposal"
            assert snap.value == "120000"
            assert snap.close_date == "2026-06-30"
            assert snap.last_progression_at == ""
            assert snap.last_record_update_at == "2026-12-20T11:00:00.000Z"
            live = client.get("/api/deals").json()["live"]["items"][0]
            assert live["last_progression_at"] == ""
    finally:
        session.close()
        server.shutdown()
        client.app.state.engine.dispose()


def test_name_only_change_updates_record_update_only(tmp_path: Path, monkeypatch):
    # Simulated encryption and simulated OS store. Not OS confirmation.
    state, server, _standin, client = _open(tmp_path, monkeypatch)
    session = client.app.state.Session()
    try:
        with client:
            client.patch("/api/settings", json={"hubspot_token": TOKEN})
            client.post("/api/hubspot/refresh")
            before = _clocks(_snapshot(session))
            state.objects["deals"][0]["properties"]["dealname"] = "Plant retrofit renamed"
            state.objects["deals"][0]["properties"]["hs_lastmodifieddate"] = "2026-12-22T08:00:00.000Z"
            client.post("/api/hubspot/refresh")
            session.expire_all()
            after = _clocks(_snapshot(session))
            assert after["record_update"] == "2026-12-22T08:00:00.000Z"
            assert after["progression"] == before["progression"] == ""
            assert after["engagement"] == before["engagement"]
            assert after["internal"] == before["internal"]
    finally:
        session.close()
        server.shutdown()
        client.app.state.engine.dispose()


def test_stage_amount_or_close_date_change_updates_progression(tmp_path: Path, monkeypatch):
    # Simulated encryption and simulated OS store. Not OS confirmation.
    state, server, _standin, client = _open(tmp_path, monkeypatch)
    session = client.app.state.Session()
    try:
        with client:
            client.patch("/api/settings", json={"hubspot_token": TOKEN})
            client.post("/api/hubspot/refresh")
            before = _clocks(_snapshot(session))
            assert before["progression"] == ""
            state.objects["deals"][0]["properties"]["dealstage"] = "negotiation"
            state.objects["deals"][0]["properties"]["hs_lastmodifieddate"] = "2026-12-22T09:00:00.000Z"
            client.post("/api/hubspot/refresh")
            session.expire_all()
            after = _clocks(_snapshot(session))
            assert after["progression"] == "2026-12-22T09:00:00.000Z"
            assert after["record_update"] == "2026-12-22T09:00:00.000Z"
            assert after["engagement"] == before["engagement"]
            state.objects["deals"][0]["properties"]["closedate"] = "2026-08-15"
            state.objects["deals"][0]["properties"]["hs_lastmodifieddate"] = "2026-12-22T10:00:00.000Z"
            client.post("/api/hubspot/refresh")
            session.expire_all()
            later = _clocks(_snapshot(session))
            assert later["progression"] == "2026-12-22T10:00:00.000Z"
            assert later["engagement"] == before["engagement"]
    finally:
        session.close()
        server.shutdown()
        client.app.state.engine.dispose()


def test_internal_note_does_not_reset_customer_engagement(tmp_path: Path, monkeypatch):
    # Simulated encryption and simulated OS store. Not OS confirmation.
    state, server, _standin, client = _open(tmp_path, monkeypatch)
    session = client.app.state.Session()
    try:
        with client:
            client.patch("/api/settings", json={"hubspot_token": TOKEN})
            client.post("/api/hubspot/refresh")
            before = _snapshot(session)
            assert before.last_internal_activity_at == "2026-12-21T10:00:00.000Z"
            engagement = before.last_customer_engagement_at
            state.objects["notes"].append(
                {
                    "id": "nt-2",
                    "properties": {
                        "hs_note_body": "Internal follow-up after pricing review",
                        "hs_timestamp": "2026-12-23T11:00:00.000Z",
                        "hs_lastmodifieddate": "2026-12-23T11:00:00.000Z",
                    },
                    "associations": {
                        "companies": {"results": [{"id": "co-1"}]},
                        "deals": {"results": [{"id": "deal-1"}]},
                    },
                }
            )
            client.post("/api/hubspot/refresh")
            session.expire_all()
            after = _snapshot(session)
            assert after.last_internal_activity_at == "2026-12-23T11:00:00.000Z"
            assert after.last_customer_engagement_at == engagement
            note = session.scalars(select(ActivityContext).where(ActivityContext.source_event_id == "nt-2")).one()
            assert note.measure == "internal_activity"
    finally:
        session.close()
        server.shutdown()
        client.app.state.engine.dispose()


def test_completed_customer_facing_activity_resets_engagement(tmp_path: Path, monkeypatch):
    # Simulated encryption and simulated OS store. Not OS confirmation.
    state, server, _standin, client = _open(tmp_path, monkeypatch)
    session = client.app.state.Session()
    try:
        with client:
            client.patch("/api/settings", json={"hubspot_token": TOKEN})
            client.post("/api/hubspot/refresh")
            assert _snapshot(session).last_customer_engagement_at == ""
            state.objects["calls"].append(
                {
                    "id": "cl-1",
                    "properties": {
                        "hs_call_title": "Customer confirmed scope",
                        "hs_timestamp": "2026-12-23T12:00:00.000Z",
                        "hs_lastmodifieddate": "2026-12-23T12:00:00.000Z",
                        "hs_call_direction": "OUTBOUND",
                        "hs_call_status": "COMPLETED",
                    },
                    "associations": {
                        "companies": {"results": [{"id": "co-1"}]},
                        "deals": {"results": [{"id": "deal-1"}]},
                    },
                }
            )
            client.post("/api/hubspot/refresh")
            session.expire_all()
            snap = _snapshot(session)
            assert snap.last_customer_engagement_at == "2026-12-23T12:00:00.000Z"
            call = session.scalars(select(ActivityContext).where(ActivityContext.source_event_id == "cl-1")).one()
            assert call.measure == "customer_engagement"
    finally:
        session.close()
        server.shutdown()
        client.app.state.engine.dispose()


def test_incomplete_and_ambiguous_evidence_stays_unverified_or_unknown(tmp_path: Path, monkeypatch):
    # Simulated encryption and simulated OS store. Not OS confirmation.
    assert classify_activity("emails", {"hs_email_subject": "Hello"}, "co-1", "deal-1") == "unknown"
    assert classify_activity(
        "emails",
        {"hs_email_direction": "INCOMING_EMAIL", "hs_email_status": "RECEIVED"},
        "",
        "",
    ) == "unknown"
    assert classify_activity(
        "calls",
        {"hs_call_direction": "SIDEWAYS", "hs_call_status": "COMPLETED"},
        "co-1",
        "deal-1",
    ) == "unverified"
    assert classify_activity("meetings", {"hs_meeting_outcome": "COMPLETED"}, "co-1", "deal-1") == "unknown"
    state, server, _standin, client = _open(tmp_path, monkeypatch)
    session = client.app.state.Session()
    try:
        with client:
            client.patch("/api/settings", json={"hubspot_token": TOKEN})
            client.post("/api/hubspot/refresh")
            before = _snapshot(session).last_customer_engagement_at
            state.objects["emails"].append(
                {
                    "id": "em-missing",
                    "properties": {
                        "hs_email_subject": "Direction and completion missing",
                        "hs_timestamp": "2026-12-23T13:00:00.000Z",
                        "hs_lastmodifieddate": "2026-12-23T13:00:00.000Z",
                    },
                    "associations": {
                        "companies": {"results": [{"id": "co-1"}]},
                        "deals": {"results": [{"id": "deal-1"}]},
                    },
                }
            )
            state.objects["meetings"].append(
                {
                    "id": "mt-1",
                    "properties": {
                        "hs_meeting_title": "Completed meeting without direction",
                        "hs_timestamp": "2026-12-23T14:00:00.000Z",
                        "hs_lastmodifieddate": "2026-12-23T14:00:00.000Z",
                        "hs_meeting_outcome": "COMPLETED",
                    },
                    "associations": {
                        "companies": {"results": [{"id": "co-1"}]},
                        "deals": {"results": [{"id": "deal-1"}]},
                    },
                }
            )
            client.post("/api/hubspot/refresh")
            session.expire_all()
            measures = {
                row.source_event_id: row.measure
                for row in session.scalars(select(ActivityContext).where(ActivityContext.organisation_id == LIVE_ORG_ID))
            }
            assert measures["em-1"] == "unknown"
            assert measures["em-missing"] == "unknown"
            assert measures["mt-1"] == "unknown"
            assert _snapshot(session).last_customer_engagement_at == before
    finally:
        session.close()
        server.shutdown()
        client.app.state.engine.dispose()


def test_all_activity_scopes_make_coverage_complete(tmp_path: Path, monkeypatch):
    # Simulated encryption and simulated OS store. Not OS confirmation.
    _state, server, _standin, client = _open(tmp_path, monkeypatch)
    session = client.app.state.Session()
    try:
        with client:
            client.patch("/api/settings", json={"hubspot_token": TOKEN})
            client.post("/api/hubspot/refresh")
            snap = _snapshot(session)
            customer = session.scalars(select(CustomerContext).where(CustomerContext.source_customer_id == "co-1")).one()
            assert snap.coverage == "complete"
            assert customer.coverage == "complete"
            live = client.get("/api/deals").json()["live"]["items"][0]
            assert live["coverage"] == "complete"
    finally:
        session.close()
        server.shutdown()
        client.app.state.engine.dispose()


def test_missing_permissions_leave_coverage_incomplete(tmp_path: Path, monkeypatch):
    # Simulated encryption and simulated OS store. Not OS confirmation.
    state = StandInState()
    state.seed_small()
    state.forbidden.update({"notes", "tasks"})
    _state, server, _standin, client = _open(tmp_path, monkeypatch, state)
    session = client.app.state.Session()
    try:
        with client:
            client.patch("/api/settings", json={"hubspot_token": TOKEN})
            client.post("/api/hubspot/refresh")
            snap = _snapshot(session)
            assert snap.coverage == "incomplete"
            assert snap.outstanding_action_status == "next-action coverage incomplete"
            status = client.get("/api/system-status").json()
            coverage = {row["activity_type"]: row for row in status["hubspot_activity_coverage"]}
            assert coverage["notes"]["available"] is False
            assert coverage["tasks"]["available"] is False
            assert "no activity" not in status["disclaimer"].lower()
            live = client.get("/api/activity").json()["live"]
            assert live["hidden"] is False
    finally:
        session.close()
        server.shutdown()
        client.app.state.engine.dispose()


def test_second_unchanged_refresh_does_not_distort_clocks(tmp_path: Path, monkeypatch):
    # Simulated encryption and simulated OS store. Not OS confirmation.
    state, server, _standin, client = _open(tmp_path, monkeypatch)
    session = client.app.state.Session()
    try:
        with client:
            client.patch("/api/settings", json={"hubspot_token": TOKEN})
            client.post("/api/hubspot/refresh")
            state.objects["calls"].append(
                {
                    "id": "cl-1",
                    "properties": {
                        "hs_call_title": "Customer confirmed scope",
                        "hs_timestamp": "2026-12-23T12:00:00.000Z",
                        "hs_lastmodifieddate": "2026-12-23T12:00:00.000Z",
                        "hs_call_direction": "INBOUND",
                        "hs_call_status": "COMPLETED",
                    },
                    "associations": {
                        "companies": {"results": [{"id": "co-1"}]},
                        "deals": {"results": [{"id": "deal-1"}]},
                    },
                }
            )
            client.post("/api/hubspot/refresh")
            session.expire_all()
            before = _clocks(_snapshot(session))
            checkpoint = session.scalars(
                select(SourceCheckpoint).where(
                    SourceCheckpoint.organisation_id == LIVE_ORG_ID,
                    SourceCheckpoint.source_key == "hubspot",
                )
            ).one()
            kept = checkpoint.watermark
            client.post("/api/hubspot/refresh")
            session.expire_all()
            after = _clocks(_snapshot(session))
            assert after == before
            again = session.scalars(
                select(SourceCheckpoint).where(
                    SourceCheckpoint.organisation_id == LIVE_ORG_ID,
                    SourceCheckpoint.source_key == "hubspot",
                )
            ).one()
            assert again.watermark == kept
    finally:
        session.close()
        server.shutdown()
        client.app.state.engine.dispose()


def test_stage_b_gates_still_block_without_simulated_encryption(tmp_path: Path, monkeypatch):
    state = StandInState()
    state.seed_small()
    server, _standin, url = _start_standin(state)
    monkeypatch.setenv("WATSON_HUBSPOT_URL", url)
    client = _client(tmp_path)
    session = client.app.state.Session()
    try:
        with client:
            blocked = client.post("/api/hubspot/refresh").json()
            assert blocked["stored"] is False
            assert session.scalars(select(OpportunitySnapshot)).first() is None
    finally:
        session.close()
        server.shutdown()
        client.app.state.engine.dispose()
