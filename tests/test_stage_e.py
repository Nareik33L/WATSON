"""Stage E startup catch-up and complete activity retrieval.

Stand-in ingest only. Simulated encryption and simulated OS credentials are
not deployment proof. Stage C checkpoint semantics and Stage D clocks stay
unchanged.
"""

from __future__ import annotations

import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from watson.api.app import create_app
from watson.config import ROOT, Settings
from watson.db.models import (
    ActivityContext,
    OpportunitySnapshot,
    SourceCheckpoint,
    SyncRun,
)
from watson.services.credentials import (
    HUBSPOT_TOKEN,
    clear_simulated_os_store,
    enable_simulated_os_store,
    reset_memory,
    save_secret,
)
from watson.services.disk_encryption import (
    CONFIRMED_ENCRYPTED,
    clear_test_verifier,
    install_test_verifier,
)
from watson.services.hubspot.client import HubSpotClient
from watson.services.hubspot.ingest import refresh_hubspot
from watson.tenant import LIVE_ORG_ID
from hubspot_standin import StandInState, serve_standin

TOKEN = "standin-read-only-token"
BATCH_SIZE = 50
DEAL_COUNT = 120
EVENT_COUNT = DEAL_COUNT + 1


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


def _counts(session) -> dict[str, int]:
    return {
        "activities": session.scalar(
            select(func.count()).select_from(ActivityContext).where(ActivityContext.organisation_id == LIVE_ORG_ID)
        ),
        "activity_keys": session.scalar(
            select(func.count(func.distinct(ActivityContext.dedup_key))).where(
                ActivityContext.organisation_id == LIVE_ORG_ID
            )
        ),
        "snapshots": session.scalar(
            select(func.count()).select_from(OpportunitySnapshot).where(OpportunitySnapshot.organisation_id == LIVE_ORG_ID)
        ),
        "snapshot_ids": session.scalar(
            select(func.count(func.distinct(OpportunitySnapshot.source_opportunity_id))).where(
                OpportunitySnapshot.organisation_id == LIVE_ORG_ID
            )
        ),
    }


def _clocks(session) -> dict[str, str]:
    snap = session.scalars(
        select(OpportunitySnapshot).where(OpportunitySnapshot.source_opportunity_id == "deal-1")
    ).one()
    return {
        "engagement": snap.last_customer_engagement_at,
        "internal": snap.last_internal_activity_at,
        "progression": snap.last_progression_at,
        "record_update": snap.last_record_update_at,
    }


def _open_app(tmp_path: Path, monkeypatch, state: StandInState, save_token: bool = True):
    server, current, url = _start_standin(state)
    monkeypatch.setenv("WATSON_HUBSPOT_URL", url)
    app = create_app(_settings(tmp_path))
    if save_token:
        save_secret(HUBSPOT_TOKEN, TOKEN)
    return server, current, app


def _restart_with_startup(tmp_path: Path, previous_app):
    previous_app.state.engine.dispose()
    app = create_app(_settings(tmp_path))
    client = TestClient(app)
    return app, client


def _all_live_activity_ids(client: TestClient) -> list[str]:
    ids: list[str] = []
    offset = 0
    seen_pages = 0
    while True:
        seen_pages += 1
        assert seen_pages < 50
        payload = client.get(f"/api/activity?live_limit=100&live_offset={offset}").json()["live"]
        ids.extend(item["id"] for item in payload["items"])
        assert payload["truncated"] is False
        if payload["next_offset"] is None:
            assert payload["count"] == len(ids)
            return ids
        offset = payload["next_offset"]


def test_startup_with_no_previous_checkpoint_catches_up(tmp_path: Path, monkeypatch):
    # Simulated encryption and simulated OS store. Not OS confirmation.
    _simulate_live_gates()
    state = StandInState()
    state.seed_small()
    server, _current, app = _open_app(tmp_path, monkeypatch, state)
    client = TestClient(app)
    session = app.state.Session()
    try:
        with client:
            live = client.get("/api/deals").json()["live"]
            assert live["hidden"] is False
            assert live["count"] == 1
            session.expire_all()
            checkpoint = _checkpoint(session)
            assert checkpoint.watermark
            snap = session.scalars(select(OpportunitySnapshot).where(OpportunitySnapshot.source_opportunity_id == "deal-1")).one()
            assert snap.last_progression_at == ""
            assert snap.last_customer_engagement_at == ""
            status = client.get("/api/system-status").json()
            assert status["last_hubspot_run"]["trigger"] == "startup"
            assert status["hubspot_retrieval"]["complete"] is True
            assert client.get("/api/health").status_code == 200
    finally:
        session.close()
        server.shutdown()
        app.state.engine.dispose()


def test_startup_from_existing_successful_checkpoint_stores_new_records_once(tmp_path: Path, monkeypatch):
    # Simulated encryption and simulated OS store. Not OS confirmation.
    _simulate_live_gates()
    state = StandInState()
    state.seed_small()
    server, _current, app = _open_app(tmp_path, monkeypatch, state)
    client = TestClient(app)
    session = app.state.Session()
    try:
        with client:
            first_count = client.get("/api/activity").json()["live"]["count"]
            kept = _checkpoint(session).watermark
            clocks = _clocks(session)
        state.objects["notes"].append(
            {
                "id": "nt-later",
                "properties": {
                    "hs_note_body": "Internal note after downtime",
                    "hs_timestamp": "2026-12-23T15:00:00.000Z",
                    "hs_lastmodifieddate": "2026-12-23T15:00:00.000Z",
                },
                "associations": {
                    "companies": {"results": [{"id": "co-1"}]},
                    "deals": {"results": [{"id": "deal-1"}]},
                },
            }
        )
        session.close()
        app, client = _restart_with_startup(tmp_path, app)
        session = app.state.Session()
        with client:
            session.expire_all()
            assert client.get("/api/activity").json()["live"]["count"] == first_count + 1
            note = session.scalars(select(ActivityContext).where(ActivityContext.source_event_id == "nt-later")).one()
            assert note.measure == "internal_activity"
            after = _clocks(session)
            assert after["internal"] == "2026-12-23T15:00:00.000Z"
            assert after["engagement"] == clocks["engagement"]
            assert after["progression"] == clocks["progression"] == ""
            assert _checkpoint(session).watermark > kept
            again_ids = _all_live_activity_ids(client)
            assert len(again_ids) == len(set(again_ids))
    finally:
        session.close()
        server.shutdown()
        app.state.engine.dispose()


def test_restart_after_partial_commit_loses_nothing_and_creates_no_duplicates(tmp_path: Path, monkeypatch):
    # Simulated encryption and simulated OS store. Not OS confirmation.
    _simulate_live_gates()
    state = StandInState()
    state.seed_increasing_deals(DEAL_COUNT)
    server, _current, app = _open_app(tmp_path, monkeypatch, state)
    session = app.state.Session()
    try:
        failed = refresh_hubspot(session, tmp_path / "command.db", fail_after=BATCH_SIZE)
        assert failed["ok"] is False
        session.expire_all()
        checkpoint = _checkpoint(session)
        kept = checkpoint.watermark
        assert kept
        assert _counts(session)["activities"] == BATCH_SIZE
        running = session.scalars(select(SyncRun).where(SyncRun.status == "running")).first()
        assert running is None
        session.close()
        app.state.engine.dispose()
        app = create_app(_settings(tmp_path))
        client = TestClient(app)
        session = app.state.Session()
        with client:
            session.expire_all()
            counts = _counts(session)
            assert counts["snapshots"] == DEAL_COUNT
            assert counts["snapshot_ids"] == DEAL_COUNT
            assert counts["activities"] == EVENT_COUNT
            assert counts["activity_keys"] == EVENT_COUNT
            restarted = _checkpoint(session)
            assert restarted.watermark > kept
            assert restarted.cursor == restarted.watermark
            ids = _all_live_activity_ids(client)
            assert len(ids) == EVENT_COUNT
            client.post("/api/hubspot/refresh")
            session.expire_all()
            assert _counts(session)["activities"] == EVENT_COUNT
            assert _counts(session)["snapshots"] == DEAL_COUNT
    finally:
        session.close()
        server.shutdown()
        app.state.engine.dispose()


def test_startup_when_hubspot_disconnected_or_token_absent_still_serves_dashboard(tmp_path: Path, monkeypatch):
    # Simulated encryption and simulated OS store. Not OS confirmation.
    _simulate_live_gates()
    state = StandInState()
    state.seed_small()
    server, current, app = _open_app(tmp_path, monkeypatch, state, save_token=False)
    client = TestClient(app)
    session = app.state.Session()
    try:
        with client:
            assert client.get("/api/health").status_code == 200
            assert client.get("/api/deals").json()["items"]
            live = client.get("/api/activity").json()["live"]
            assert live["count"] == 0
            assert live["retrieval"]["complete"] is False
            assert live["retrieval"]["status"] == "unavailable"
            status = client.get("/api/system-status").json()
            assert status["hubspot_connected"] is False
            assert status["hubspot_retrieval"]["complete"] is False
            assert "no activity" not in status["hubspot_retrieval"]["reason"].lower()
            session.expire_all()
            assert _counts(session)["snapshots"] == 0
            assert current.methods == []
    finally:
        session.close()
        server.shutdown()
        app.state.engine.dispose()


def test_startup_with_failed_stage_b_gates_does_not_ingest(tmp_path: Path, monkeypatch):
    state = StandInState()
    state.seed_small()
    server, current, url = _start_standin(state)
    monkeypatch.setenv("WATSON_HUBSPOT_URL", url)
    app = create_app(_settings(tmp_path))
    client = TestClient(app)
    session = app.state.Session()
    try:
        with client:
            assert client.get("/api/health").status_code == 200
            assert client.get("/api/overview").status_code == 200
            live = client.get("/api/deals").json()["live"]
            assert live["hidden"] is True
            assert live["count"] == 0
            status = client.get("/api/system-status").json()
            assert status["live_context_visible"] is False
            assert status["hubspot_retrieval"]["status"] == "unavailable"
            session.expire_all()
            assert _counts(session)["snapshots"] == 0
            assert _counts(session)["activities"] == 0
            assert current.methods == []
    finally:
        session.close()
        server.shutdown()
        app.state.engine.dispose()


def test_more_than_150_live_activities_are_paged_without_silent_truncation(tmp_path: Path, monkeypatch):
    # Simulated encryption and simulated OS store. Not OS confirmation.
    _simulate_live_gates()
    state = StandInState()
    state.seed_small()
    state.seed_many_notes(160, start_index=2)
    server, _current, app = _open_app(tmp_path, monkeypatch, state)
    client = TestClient(app)
    try:
        with client:
            first = client.get("/api/activity?live_limit=100&live_offset=0").json()["live"]
            assert first["count"] > 150
            assert len(first["items"]) == 100
            assert first["next_offset"] == 100
            assert first["truncated"] is False
            assert first["page_complete"] is False
            ids = _all_live_activity_ids(client)
            assert len(ids) == first["count"]
            assert len(ids) == len(set(ids))
            assert first["count"] >= 160
    finally:
        server.shutdown()
        app.state.engine.dispose()


def test_multiple_pages_failed_page_and_retry(tmp_path: Path, monkeypatch):
    # Simulated encryption and simulated OS store. Not OS confirmation.
    _simulate_live_gates()
    state = StandInState()
    state.seed_small()
    state.seed_many_notes(120, start_index=2)
    state.page_failures[("notes", 100)] = 1
    server, current, url = _start_standin(state)
    monkeypatch.setenv("WATSON_HUBSPOT_URL", url)
    client = HubSpotClient(TOKEN, url)
    try:
        rows = client.collect("/crm/v3/objects/notes", {"properties": "hs_note_body,hs_lastmodifieddate"})
        assert len(rows) == 121
        assert current.page_requests.count(("notes", 100)) == 2
    finally:
        server.shutdown()

    state.page_failures[("notes", 100)] = 5
    server, current, app = _open_app(tmp_path, monkeypatch, state)
    session = app.state.Session()
    test_client = TestClient(app)
    try:
        with test_client:
            status = test_client.get("/api/system-status").json()
            assert status["hubspot_retrieval"]["complete"] is False
            assert status["hubspot_retrieval"]["status"] in {"failed", "incomplete"}
            live = test_client.get("/api/activity").json()["live"]
            assert live["retrieval"]["complete"] is False
            session.expire_all()
            assert _counts(session)["snapshots"] == 0
            checkpoint = _checkpoint(session)
            assert checkpoint.watermark == ""
    finally:
        session.close()
        server.shutdown()
        app.state.engine.dispose()


def test_repeated_startup_catch_up_does_not_duplicate_or_distort_clocks(tmp_path: Path, monkeypatch):
    # Simulated encryption and simulated OS store. Not OS confirmation.
    _simulate_live_gates()
    state = StandInState()
    state.seed_small()
    server, _current, app = _open_app(tmp_path, monkeypatch, state)
    client = TestClient(app)
    session = app.state.Session()
    try:
        with client:
            session.expire_all()
            before = _counts(session)
            clocks = _clocks(session)
            kept = _checkpoint(session).watermark
        session.close()
        app, client = _restart_with_startup(tmp_path, app)
        session = app.state.Session()
        with client:
            session.expire_all()
            assert _counts(session) == before
            assert _clocks(session) == clocks
            assert _checkpoint(session).watermark == kept
        session.close()
        app, client = _restart_with_startup(tmp_path, app)
        session = app.state.Session()
        with client:
            session.expire_all()
            assert _counts(session) == before
            assert _clocks(session) == clocks
            assert _checkpoint(session).watermark == kept
            assert clocks["progression"] == ""
            assert clocks["engagement"] == ""
    finally:
        session.close()
        server.shutdown()
        app.state.engine.dispose()


def test_local_ai_unavailable_does_not_block_startup_catch_up(tmp_path: Path, monkeypatch):
    # Simulated encryption and simulated OS store. Not OS confirmation.
    _simulate_live_gates()
    state = StandInState()
    state.seed_small()
    server, _current, app = _open_app(tmp_path, monkeypatch, state)
    client = TestClient(app)
    try:
        with client:
            assert client.get("/api/health").status_code == 200
            ai = client.get("/api/ai/status").json()
            assert ai["state"] in {"not_running", "choose", "model_missing", "refused", "error"}
            assert client.get("/api/deals").json()["live"]["count"] == 1
    finally:
        server.shutdown()
        app.state.engine.dispose()
