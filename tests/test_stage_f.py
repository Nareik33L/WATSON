"""Stage F HubSpot client behaviour on a stricter stand-in.

Stand-in only. Simulated encryption and simulated OS credentials are not
deployment proof. This is not live HubSpot validation.
"""

from __future__ import annotations

import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from watson.api.app import create_app
from watson.config import ROOT, Settings
from watson.db.models import ActivityContext, OpportunitySnapshot, SourceCheckpoint
from watson.services.credentials import (
    HUBSPOT_TOKEN,
    clear_simulated_os_store,
    enable_simulated_os_store,
    reset_memory,
    save_secret,
)
from watson.services.disk_encryption import CONFIRMED_ENCRYPTED, clear_test_verifier, install_test_verifier
from watson.services.hubspot.client import HubSpotClient, HubSpotError
from watson.services.hubspot.ingest import classify_activity, refresh_hubspot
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


def _checkpoint(session) -> SourceCheckpoint:
    return session.scalars(
        select(SourceCheckpoint).where(
            SourceCheckpoint.organisation_id == LIVE_ORG_ID,
            SourceCheckpoint.source_key == "hubspot",
        )
    ).one()


def _snapshot(session) -> OpportunitySnapshot:
    return session.scalars(
        select(OpportunitySnapshot).where(OpportunitySnapshot.source_opportunity_id == "deal-1")
    ).one()


def _open(tmp_path: Path, monkeypatch, state: StandInState):
    _simulate_live_gates()
    server, current, url = _start_standin(state)
    monkeypatch.setenv("WATSON_HUBSPOT_URL", url)
    app = create_app(_settings(tmp_path))
    save_secret(HUBSPOT_TOKEN, TOKEN)
    session = app.state.Session()
    return server, current, url, app, session


def test_opaque_cursors_are_not_numeric_offsets(tmp_path: Path, monkeypatch):
    # Simulated encryption and simulated OS store. Not OS confirmation.
    state = StandInState()
    state.seed_small()
    state.seed_many_deals(250)
    server, current, url, app, session = _open(tmp_path, monkeypatch, state)
    try:
        client = HubSpotClient(TOKEN, url)
        rows = client.collect("/crm/v3/objects/deals", {"properties": "dealname"})
        assert len(rows) == 250
        issued = [token for token in current.cursors]
        assert issued
        assert all(not token.isdigit() for token in issued)
        assert all(token.startswith("hsCur_") for token in issued)
        result = refresh_hubspot(session, tmp_path / "command.db")
        assert result["ok"] is True
        session.expire_all()
        assert session.scalar(
            select(func.count()).select_from(OpportunitySnapshot).where(OpportunitySnapshot.organisation_id == LIVE_ORG_ID)
        ) == 250
        assert set(result["methods"]) == {"GET"}
        assert "POST" not in current.methods
    finally:
        session.close()
        server.shutdown()
        app.state.engine.dispose()


def test_identical_modification_timestamps_across_pages(tmp_path: Path, monkeypatch):
    # Simulated encryption and simulated OS store. Not OS confirmation.
    state = StandInState()
    state.seed_small()
    state.seed_many_deals(150)
    stamps = {row["properties"]["hs_lastmodifieddate"] for row in state.objects["deals"]}
    assert stamps == {"2026-12-20T11:00:00.000Z"}
    server, _current, _url, app, session = _open(tmp_path, monkeypatch, state)
    try:
        assert refresh_hubspot(session, tmp_path / "command.db")["ok"] is True
        session.expire_all()
        ids = {
            row.source_opportunity_id
            for row in session.scalars(select(OpportunitySnapshot).where(OpportunitySnapshot.organisation_id == LIVE_ORG_ID))
        }
        assert ids == {f"deal-{index}" for index in range(1, 151)}
        again = refresh_hubspot(session, tmp_path / "command.db")
        assert again["ok"] is True
        session.expire_all()
        assert session.scalar(
            select(func.count()).select_from(OpportunitySnapshot).where(OpportunitySnapshot.organisation_id == LIVE_ORG_ID)
        ) == 150
    finally:
        session.close()
        server.shutdown()
        app.state.engine.dispose()


def test_records_added_during_pagination_are_not_silently_dropped(tmp_path: Path, monkeypatch):
    # Simulated encryption and simulated OS store. Not OS confirmation.
    state = StandInState()
    state.seed_small()
    state.seed_many_deals(120)

    def add_during_page(kind, start, current):
        if kind == "deals" and start == 0 and not any(row["id"] == "deal-late" for row in current.objects["deals"]):
            current.objects["deals"].append(
                {
                    "id": "deal-late",
                    "properties": {
                        "dealname": "Late deal",
                        "dealstage": "qualified",
                        "amount": "1000",
                        "deal_currency_code": "GBP",
                        "closedate": "2026-07-01",
                        "pipeline": "default",
                        "hs_lastmodifieddate": "2026-12-20T11:00:00.000Z",
                        "hs_next_step": "Call",
                    },
                    "associations": {"companies": {"results": [{"id": "co-1"}]}},
                    "updatedAt": "2026-12-20T11:00:00.000Z",
                }
            )

    state.on_page = add_during_page
    server, _current, _url, app, session = _open(tmp_path, monkeypatch, state)
    try:
        assert refresh_hubspot(session, tmp_path / "command.db")["ok"] is True
        session.expire_all()
        stored = {
            row.source_opportunity_id
            for row in session.scalars(select(OpportunitySnapshot).where(OpportunitySnapshot.organisation_id == LIVE_ORG_ID))
        }
        assert "deal-late" in stored
        assert len(stored) == 121
    finally:
        session.close()
        server.shutdown()
        app.state.engine.dispose()


def test_missing_associations_are_fetched_read_only(tmp_path: Path, monkeypatch):
    # Simulated encryption and simulated OS store. Not OS confirmation.
    state = StandInState()
    state.seed_small()
    state.omit_list_associations = True
    server, current, _url, app, session = _open(tmp_path, monkeypatch, state)
    try:
        assert refresh_hubspot(session, tmp_path / "command.db")["ok"] is True
        session.expire_all()
        snap = _snapshot(session)
        assert snap.customer_ref == "co-1"
        note = session.scalars(select(ActivityContext).where(ActivityContext.source_event_id == "nt-1")).one()
        assert note.customer_ref == "co-1"
        assert note.opportunity_ref == "deal-1"
        assert set(current.methods) == {"GET"}
    finally:
        session.close()
        server.shutdown()
        app.state.engine.dispose()


def test_truncated_and_unexpected_associations_are_not_invented(tmp_path: Path, monkeypatch):
    # Simulated encryption and simulated OS store. Not OS confirmation.
    state = StandInState()
    state.seed_small()
    state.truncate_associations = True
    state.objects["companies"].append(
        {
            "id": "co-2",
            "properties": {"name": "Second company", "hs_lastmodifieddate": "2026-12-20T10:01:00.000Z"},
            "associations": {},
            "updatedAt": "2026-12-20T10:01:00.000Z",
        }
    )
    state.objects["deals"][0]["associations"] = {
        "companies": {"results": [{"id": "co-1"}, {"id": "co-2"}]}
    }
    server, _current, _url, app, session = _open(tmp_path, monkeypatch, state)
    try:
        assert refresh_hubspot(session, tmp_path / "command.db")["ok"] is True
        session.expire_all()
        snap = _snapshot(session)
        assert snap.customer_ref == "co-1"
        state.malformed_list_associations = True
        state.objects["notes"][0]["properties"]["hs_lastmodifieddate"] = "2026-12-23T10:00:00.000Z"
        assert refresh_hubspot(session, tmp_path / "command.db")["ok"] is True
        session.expire_all()
        notes = list(session.scalars(select(ActivityContext).where(ActivityContext.source_event_id == "nt-1")))
        assert notes
        latest = max(notes, key=lambda row: row.occurred_at or "")
        assert latest.customer_ref == "co-1"
        assert latest.opportunity_ref == "deal-1"
    finally:
        session.close()
        server.shutdown()
        app.state.engine.dispose()


def test_pipeline_labels_and_unknown_stage_ids(tmp_path: Path, monkeypatch):
    # Simulated encryption and simulated OS store. Not OS confirmation.
    state = StandInState()
    state.seed_small()
    server, _current, _url, app, session = _open(tmp_path, monkeypatch, state)
    try:
        assert refresh_hubspot(session, tmp_path / "command.db")["ok"] is True
        session.expire_all()
        snap = _snapshot(session)
        assert snap.stage == "proposal"
        assert snap.stage_label == "Proposal"
        assert snap.last_progression_at == ""
        state.objects["deals"][0]["properties"]["dealstage"] = "mystery-stage"
        state.objects["deals"][0]["properties"]["hs_lastmodifieddate"] = "2026-12-22T09:00:00.000Z"
        assert refresh_hubspot(session, tmp_path / "command.db")["ok"] is True
        session.expire_all()
        later = _snapshot(session)
        assert later.stage == "mystery-stage"
        assert later.stage_label == ""
        assert later.last_progression_at == "2026-12-22T09:00:00.000Z"
        assert later.last_customer_engagement_at == ""
    finally:
        session.close()
        server.shutdown()
        app.state.engine.dispose()


def test_owners_present_and_missing_owner_scope(tmp_path: Path, monkeypatch):
    # Simulated encryption and simulated OS store. Not OS confirmation.
    state = StandInState()
    state.seed_small()
    server, _current, _url, app, session = _open(tmp_path, monkeypatch, state)
    client = TestClient(app)
    try:
        assert refresh_hubspot(session, tmp_path / "command.db")["ok"] is True
        session.expire_all()
        snap = _snapshot(session)
        assert snap.owner_id == "own-1"
        assert snap.owner_name == "Alex Hart"
        assert snap.owner_status == "available"
        state.forbidden.add("owners")
        state.objects["deals"][0]["properties"]["hs_lastmodifieddate"] = "2026-12-22T08:00:00.000Z"
        assert refresh_hubspot(session, tmp_path / "command.db")["ok"] is True
        session.expire_all()
        later = _snapshot(session)
        assert later.owner_status == "unavailable"
        assert later.owner_name == ""
        status = client.get("/api/system-status").json()
        coverage = {row["activity_type"]: row for row in status["hubspot_activity_coverage"]}
        assert coverage["owners"]["available"] is False
        assert "no owner" not in status["disclaimer"].lower()
    finally:
        session.close()
        server.shutdown()
        app.state.engine.dispose()


def test_missing_pipeline_scope_keeps_stage_id(tmp_path: Path, monkeypatch):
    # Simulated encryption and simulated OS store. Not OS confirmation.
    state = StandInState()
    state.seed_small()
    state.forbidden.add("pipelines")
    server, _current, _url, app, session = _open(tmp_path, monkeypatch, state)
    client = TestClient(app)
    try:
        assert refresh_hubspot(session, tmp_path / "command.db")["ok"] is True
        session.expire_all()
        snap = _snapshot(session)
        assert snap.stage == "proposal"
        assert snap.stage_label == ""
        status = client.get("/api/system-status").json()
        coverage = {row["activity_type"]: row for row in status["hubspot_activity_coverage"]}
        assert coverage["pipelines"]["available"] is False
    finally:
        session.close()
        server.shutdown()
        app.state.engine.dispose()


def test_rate_limit_retries_then_succeeds(tmp_path: Path, monkeypatch):
    state = StandInState()
    state.seed_small()
    state.seed_many_notes(120, start_index=2)
    state.page_failures[("notes", 100)] = 1
    state.page_status[("notes", 100)] = 429
    server, current, url = _start_standin(state)
    try:
        client = HubSpotClient(TOKEN, url)
        rows = client.collect("/crm/v3/objects/notes", {"properties": "hs_note_body"})
        assert len(rows) == 121
        assert current.page_requests.count(("notes", 100)) == 2
    finally:
        server.shutdown()


def test_auth_failure_does_not_leak_token_or_replace_context(tmp_path: Path, monkeypatch):
    # Simulated encryption and simulated OS store. Not OS confirmation.
    state = StandInState()
    state.seed_small()
    server, current, _url, app, session = _open(tmp_path, monkeypatch, state)
    try:
        assert refresh_hubspot(session, tmp_path / "command.db")["ok"] is True
        session.expire_all()
        kept = _checkpoint(session).watermark
        count = session.scalar(
            select(func.count()).select_from(OpportunitySnapshot).where(OpportunitySnapshot.organisation_id == LIVE_ORG_ID)
        )
        current.refuse_token = True
        failed = refresh_hubspot(session, tmp_path / "command.db")
        assert failed["ok"] is False
        assert TOKEN not in failed["message"]
        session.expire_all()
        assert _checkpoint(session).watermark == kept
        assert session.scalar(
            select(func.count()).select_from(OpportunitySnapshot).where(OpportunitySnapshot.organisation_id == LIVE_ORG_ID)
        ) == count
        status = TestClient(app).get("/api/system-status").json()
        assert status["hubspot_retrieval"]["complete"] is False
    finally:
        session.close()
        server.shutdown()
        app.state.engine.dispose()


def test_exhausted_retries_and_malformed_response_do_not_advance_checkpoint(tmp_path: Path, monkeypatch):
    # Simulated encryption and simulated OS store. Not OS confirmation.
    state = StandInState()
    state.seed_small()
    server, current, url, app, session = _open(tmp_path, monkeypatch, state)
    try:
        assert refresh_hubspot(session, tmp_path / "command.db")["ok"] is True
        session.expire_all()
        kept = _checkpoint(session).watermark
        state.objects["deals"][0]["properties"]["hs_lastmodifieddate"] = "2026-12-23T10:00:00.000Z"
        state.page_failures[("deals", 0)] = 5
        failed = refresh_hubspot(session, tmp_path / "command.db")
        assert failed["ok"] is False
        session.expire_all()
        assert _checkpoint(session).watermark == kept
        assert _snapshot(session).last_record_update_at == "2026-12-20T11:00:00.000Z"
        state.page_failures.clear()
        current.malformed_paths.add("/crm/v3/objects/deals")
        malformed = refresh_hubspot(session, tmp_path / "command.db")
        assert malformed["ok"] is False
        session.expire_all()
        assert _checkpoint(session).watermark == kept
        status = TestClient(app).get("/api/system-status").json()
        assert status["hubspot_retrieval"]["complete"] is False
        client = HubSpotClient(TOKEN, url)
        with pytest.raises(HubSpotError):
            client.collect("/crm/v3/objects/deals", {"properties": "dealname"})
    finally:
        session.close()
        server.shutdown()
        app.state.engine.dispose()


def test_restart_recovery_after_incomplete_retrieval(tmp_path: Path, monkeypatch):
    # Simulated encryption and simulated OS store. Not OS confirmation.
    state = StandInState()
    state.seed_small()
    state.seed_many_deals(120)
    state.page_failures[("deals", 100)] = 5
    server, current, url, app, session = _open(tmp_path, monkeypatch, state)
    try:
        failed = refresh_hubspot(session, tmp_path / "command.db")
        assert failed["ok"] is False
        session.expire_all()
        assert _checkpoint(session).watermark == ""
        assert session.scalar(
            select(func.count()).select_from(OpportunitySnapshot).where(OpportunitySnapshot.organisation_id == LIVE_ORG_ID)
        ) == 0
        session.close()
        app.state.engine.dispose()
        state.page_failures.clear()
        app = create_app(_settings(tmp_path))
        client = TestClient(app)
        session = app.state.Session()
        with client:
            session.expire_all()
            assert session.scalar(
                select(func.count()).select_from(OpportunitySnapshot).where(OpportunitySnapshot.organisation_id == LIVE_ORG_ID)
            ) == 120
            assert _checkpoint(session).watermark
            live = client.get("/api/deals").json()["live"]
            assert live["count"] == 120
            assert live["items"][0]["stage"] == "qualified"
            assert live["items"][0]["stage_label"] == "Qualified"
    finally:
        session.close()
        server.shutdown()
        app.state.engine.dispose()


def test_missing_evidence_stays_unknown_and_stage_d_clocks_hold(tmp_path: Path, monkeypatch):
    # Simulated encryption and simulated OS store. Not OS confirmation.
    assert classify_activity("emails", {"hs_email_subject": "Hello"}, "co-1", "deal-1") == "unknown"
    state = StandInState()
    state.seed_small()
    server, _current, _url, app, session = _open(tmp_path, monkeypatch, state)
    try:
        assert refresh_hubspot(session, tmp_path / "command.db")["ok"] is True
        session.expire_all()
        snap = _snapshot(session)
        assert snap.last_progression_at == ""
        assert snap.last_customer_engagement_at == ""
        email = session.scalars(select(ActivityContext).where(ActivityContext.source_event_id == "em-1")).one()
        assert email.measure == "unknown"
        note = session.scalars(select(ActivityContext).where(ActivityContext.source_event_id == "nt-1")).one()
        assert note.measure == "internal_activity"
        assert snap.last_internal_activity_at == "2026-12-21T10:00:00.000Z"
    finally:
        session.close()
        server.shutdown()
        app.state.engine.dispose()


def test_records_modified_during_pagination_are_stored(tmp_path: Path, monkeypatch):
    # Simulated encryption and simulated OS store. Not OS confirmation.
    state = StandInState()
    state.seed_small()
    state.seed_many_deals(120)

    def modify_during_page(kind, start, current):
        if kind == "deals" and start == 0:
            current.objects["deals"][110]["properties"]["amount"] = "2500"
            current.objects["deals"][110]["properties"]["hs_lastmodifieddate"] = "2026-12-23T12:00:00.000Z"
            current.objects["deals"][110]["updatedAt"] = "2026-12-23T12:00:00.000Z"

    state.on_page = modify_during_page
    server, _current, _url, app, session = _open(tmp_path, monkeypatch, state)
    try:
        assert refresh_hubspot(session, tmp_path / "command.db")["ok"] is True
        session.expire_all()
        later = session.scalars(
            select(OpportunitySnapshot).where(OpportunitySnapshot.source_opportunity_id == "deal-111")
        ).one()
        assert later.value == "2500"
        assert later.last_record_update_at == "2026-12-23T12:00:00.000Z"
        assert later.last_progression_at == ""
    finally:
        session.close()
        server.shutdown()
        app.state.engine.dispose()


def test_partial_owner_and_pipeline_data_stay_unknown(tmp_path: Path, monkeypatch):
    # Simulated encryption and simulated OS store. Not OS confirmation.
    state = StandInState()
    state.seed_small()
    state.objects["deals"][0]["properties"]["hubspot_owner_id"] = "own-missing"
    state.pipelines[0]["stages"] = [
        {"id": "qualified", "label": "Qualified"},
        {"id": "proposal"},
        {"id": "negotiation", "label": "Negotiation"},
    ]
    server, _current, _url, app, session = _open(tmp_path, monkeypatch, state)
    try:
        assert refresh_hubspot(session, tmp_path / "command.db")["ok"] is True
        session.expire_all()
        snap = _snapshot(session)
        assert snap.owner_id == "own-missing"
        assert snap.owner_name == ""
        assert snap.owner_status == "unknown"
        assert snap.stage == "proposal"
        assert snap.stage_label == ""
        assert snap.last_progression_at == ""
    finally:
        session.close()
        server.shutdown()
        app.state.engine.dispose()


def test_missing_properties_do_not_invent_stage_or_owner(tmp_path: Path, monkeypatch):
    # Simulated encryption and simulated OS store. Not OS confirmation.
    state = StandInState()
    state.seed_small()
    state.objects["deals"][0]["properties"] = {"hs_lastmodifieddate": "2026-12-20T11:00:00.000Z"}
    server, _current, _url, app, session = _open(tmp_path, monkeypatch, state)
    try:
        assert refresh_hubspot(session, tmp_path / "command.db")["ok"] is True
        session.expire_all()
        snap = _snapshot(session)
        assert snap.stage == ""
        assert snap.stage_label == ""
        assert snap.owner_id == ""
        assert snap.owner_status == "unknown"
        assert snap.last_progression_at == ""
    finally:
        session.close()
        server.shutdown()
        app.state.engine.dispose()


def test_permission_failure_on_notes_keeps_coverage_incomplete(tmp_path: Path, monkeypatch):
    # Simulated encryption and simulated OS store. Not OS confirmation.
    state = StandInState()
    state.seed_small()
    state.forbidden.add("notes")
    server, _current, _url, app, session = _open(tmp_path, monkeypatch, state)
    client = TestClient(app)
    try:
        assert refresh_hubspot(session, tmp_path / "command.db")["ok"] is True
        session.expire_all()
        snap = _snapshot(session)
        assert snap.coverage == "incomplete"
        status = client.get("/api/system-status").json()
        coverage = {row["activity_type"]: row for row in status["hubspot_activity_coverage"]}
        assert coverage["notes"]["available"] is False
        assert status["hubspot_retrieval"]["complete"] is False
    finally:
        session.close()
        server.shutdown()
        app.state.engine.dispose()


def test_transient_server_error_retries_then_succeeds(tmp_path: Path, monkeypatch):
    state = StandInState()
    state.seed_small()
    state.seed_many_notes(120, start_index=2)
    state.page_failures[("notes", 100)] = 1
    state.page_status[("notes", 100)] = 503
    server, current, url = _start_standin(state)
    try:
        client = HubSpotClient(TOKEN, url)
        rows = client.collect("/crm/v3/objects/notes", {"properties": "hs_note_body"})
        assert len(rows) == 121
        assert current.page_requests.count(("notes", 100)) == 2
    finally:
        server.shutdown()


def test_get_only_and_more_than_1000_companies_contacts_and_deals(tmp_path: Path, monkeypatch):
    # Simulated encryption and simulated OS store. Not OS confirmation.
    state = StandInState()
    state.seed_small()
    state.objects["companies"] = [
        {
            "id": f"co-{index}",
            "properties": {"name": f"Company {index}", "hs_lastmodifieddate": "2026-12-20T10:00:00.000Z"},
            "associations": {},
            "updatedAt": "2026-12-20T10:00:00.000Z",
        }
        for index in range(1, 1002)
    ]
    state.objects["contacts"] = [
        {
            "id": f"ct-{index}",
            "properties": {
                "firstname": "Pat",
                "lastname": str(index),
                "hs_lastmodifieddate": "2026-12-20T10:05:00.000Z",
            },
            "associations": {"companies": {"results": [{"id": "co-1"}]}},
            "updatedAt": "2026-12-20T10:05:00.000Z",
        }
        for index in range(1, 1002)
    ]
    state.seed_many_deals(1001)
    server, current, url, app, session = _open(tmp_path, monkeypatch, state)
    client = TestClient(app)
    try:
        result = refresh_hubspot(session, tmp_path / "command.db")
        assert result["ok"] is True
        assert set(result["methods"]) == {"GET"}
        assert "POST" not in current.methods
        live = client.get("/api/deals").json()["live"]
        assert live["count"] == 1001
        customers = client.get("/api/customers").json()["live"]
        assert customers["count"] == 1001
    finally:
        session.close()
        server.shutdown()
        app.state.engine.dispose()
