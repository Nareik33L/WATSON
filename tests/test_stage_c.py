"""Stage C checkpoint and batch-commit recovery.

Stand-in ingest only. Simulated encryption and simulated OS credentials are
not deployment proof.
"""

from __future__ import annotations

import threading
from pathlib import Path

import pytest
from sqlalchemy import func, select

from watson.api.app import create_app
from watson.config import ROOT, Settings
from watson.db.models import (
    ActivityContext,
    CustomerContext,
    OpportunitySnapshot,
    SourceCheckpoint,
    SyncBatch,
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
from watson.services.hubspot.ingest import refresh_hubspot
from watson.tenant import LIVE_ORG_ID
from hubspot_standin import StandInState, serve_standin

TOKEN = "standin-read-only-token"
DEAL_COUNT = 120
EVENT_COUNT = DEAL_COUNT + 1  # one company plus the deals
BATCH_SIZE = 50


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
        "snapshots": session.scalar(
            select(func.count()).select_from(OpportunitySnapshot).where(OpportunitySnapshot.organisation_id == LIVE_ORG_ID)
        ),
        "customers": session.scalar(
            select(func.count()).select_from(CustomerContext).where(CustomerContext.organisation_id == LIVE_ORG_ID)
        ),
        "activity_keys": session.scalar(
            select(func.count(func.distinct(ActivityContext.dedup_key))).where(
                ActivityContext.organisation_id == LIVE_ORG_ID
            )
        ),
        "snapshot_ids": session.scalar(
            select(func.count(func.distinct(OpportunitySnapshot.source_opportunity_id))).where(
                OpportunitySnapshot.organisation_id == LIVE_ORG_ID
            )
        ),
    }


def _latest_modified(state: StandInState) -> str:
    stamps = []
    for rows in state.objects.values():
        for row in rows:
            stamps.append(str((row.get("properties") or {}).get("hs_lastmodifieddate") or ""))
    return max(stamps)


def _committed_batches(session) -> list[SyncBatch]:
    return list(
        session.scalars(
            select(SyncBatch)
            .where(SyncBatch.organisation_id == LIVE_ORG_ID, SyncBatch.status == "committed")
            .order_by(SyncBatch.started_at, SyncBatch.id)
        )
    )


def _open_seeded_app(tmp_path: Path, monkeypatch, deal_count: int = DEAL_COUNT):
    _simulate_live_gates()
    state = StandInState()
    state.seed_increasing_deals(deal_count)
    server, current, url = _start_standin(state)
    monkeypatch.setenv("WATSON_HUBSPOT_URL", url)
    app = create_app(_settings(tmp_path))
    session = app.state.Session()
    save_secret(HUBSPOT_TOKEN, TOKEN)
    return state, server, current, app, session


def _restart(tmp_path: Path, previous_app, previous_session):
    previous_session.close()
    previous_app.state.engine.dispose()
    app = create_app(_settings(tmp_path))
    session = app.state.Session()
    return app, session


def _assert_complete(session, state: StandInState) -> None:
    counts = _counts(session)
    assert counts["customers"] == 1
    assert counts["snapshots"] == DEAL_COUNT
    assert counts["snapshot_ids"] == DEAL_COUNT
    assert counts["activities"] == EVENT_COUNT
    assert counts["activity_keys"] == EVENT_COUNT
    checkpoint = _checkpoint(session)
    assert checkpoint.watermark == _latest_modified(state)
    assert checkpoint.cursor == checkpoint.watermark
    stored_deals = {
        row.source_opportunity_id
        for row in session.scalars(
            select(OpportunitySnapshot).where(OpportunitySnapshot.organisation_id == LIVE_ORG_ID)
        )
    }
    assert stored_deals == {f"deal-{index}" for index in range(1, DEAL_COUNT + 1)}


def _fail_then_catch_up(tmp_path: Path, monkeypatch, fail_after: int, expected_committed: int) -> None:
    state, server, _current, app, session = _open_seeded_app(tmp_path, monkeypatch)
    try:
        failed = refresh_hubspot(session, tmp_path / "command.db", fail_after=fail_after)
        assert failed["ok"] is False
        assert TOKEN not in failed["message"]
        session.expire_all()
        counts = _counts(session)
        assert counts["activities"] == expected_committed
        assert counts["activity_keys"] == expected_committed
        checkpoint = _checkpoint(session)
        latest = _latest_modified(state)
        assert checkpoint.watermark
        assert checkpoint.watermark < latest
        assert checkpoint.cursor == checkpoint.watermark
        batches = _committed_batches(session)
        assert batches
        last_batch = session.get(SyncBatch, checkpoint.last_batch_id)
        assert last_batch is not None
        assert last_batch.status == "committed"
        assert last_batch.checkpoint_after == checkpoint.watermark
        assert last_batch.events_committed == min(BATCH_SIZE, expected_committed)
        assert sum(batch.events_committed for batch in batches) == expected_committed
        kept_snapshots = counts["snapshots"]
        app, session = _restart(tmp_path, app, session)
        session.expire_all()
        restarted = _checkpoint(session)
        assert restarted.watermark == checkpoint.watermark
        assert _counts(session)["snapshots"] == kept_snapshots
        caught = refresh_hubspot(session, tmp_path / "command.db")
        assert caught["ok"] is True
        session.expire_all()
        _assert_complete(session, state)
        again = refresh_hubspot(session, tmp_path / "command.db")
        assert again["ok"] is True
        session.expire_all()
        _assert_complete(session, state)
    finally:
        session.close()
        server.shutdown()
        app.state.engine.dispose()


def test_failure_after_first_batch_keeps_checkpoint_and_catches_up(tmp_path: Path, monkeypatch):
    # Simulated encryption and simulated OS store. Not OS confirmation.
    _fail_then_catch_up(tmp_path, monkeypatch, fail_after=BATCH_SIZE, expected_committed=BATCH_SIZE)


def test_failure_after_middle_batch_keeps_checkpoint_and_catches_up(tmp_path: Path, monkeypatch):
    # Simulated encryption and simulated OS store. Not OS confirmation.
    _fail_then_catch_up(tmp_path, monkeypatch, fail_after=BATCH_SIZE * 2, expected_committed=BATCH_SIZE * 2)


def test_failure_during_final_batch_rolls_back_only_that_batch(tmp_path: Path, monkeypatch):
    # Simulated encryption and simulated OS store. Not OS confirmation.
    _fail_then_catch_up(tmp_path, monkeypatch, fail_after=BATCH_SIZE * 2 + 10, expected_committed=BATCH_SIZE * 2)


def test_checkpoint_after_first_batch_is_earlier_than_extract_latest(tmp_path: Path, monkeypatch):
    # Simulated encryption and simulated OS store. Not OS confirmation.
    state, server, _current, app, session = _open_seeded_app(tmp_path, monkeypatch)
    try:
        failed = refresh_hubspot(session, tmp_path / "command.db", fail_after=BATCH_SIZE)
        assert failed["ok"] is False
        session.expire_all()
        checkpoint = _checkpoint(session)
        latest = _latest_modified(state)
        assert checkpoint.watermark < latest
        first_batch_last_deal = f"2026-12-20T11:59:00.000Z"
        assert checkpoint.watermark == first_batch_last_deal
        stored = {
            row.source_opportunity_id
            for row in session.scalars(
                select(OpportunitySnapshot).where(OpportunitySnapshot.organisation_id == LIVE_ORG_ID)
            )
        }
        assert "deal-49" in stored
        assert "deal-50" not in stored
        assert "deal-120" not in stored
    finally:
        session.close()
        server.shutdown()
        app.state.engine.dispose()


def test_successful_refresh_then_failed_refresh_keeps_last_good_context(tmp_path: Path, monkeypatch):
    # Simulated encryption and simulated OS store. Not OS confirmation.
    state, server, current, app, session = _open_seeded_app(tmp_path, monkeypatch)
    try:
        first = refresh_hubspot(session, tmp_path / "command.db")
        assert first["ok"] is True
        session.expire_all()
        _assert_complete(session, state)
        kept = _checkpoint(session).watermark
        current.refuse_token = True
        failed = refresh_hubspot(session, tmp_path / "command.db")
        assert failed["ok"] is False
        assert TOKEN not in failed["message"]
        session.expire_all()
        _assert_complete(session, state)
        assert _checkpoint(session).watermark == kept
    finally:
        session.close()
        server.shutdown()
        app.state.engine.dispose()


def test_stage_b_gates_still_block_ingest_without_simulated_encryption(tmp_path: Path, monkeypatch):
    state = StandInState()
    state.seed_increasing_deals(3)
    server, _current, url = _start_standin(state)
    monkeypatch.setenv("WATSON_HUBSPOT_URL", url)
    app = create_app(_settings(tmp_path))
    session = app.state.Session()
    try:
        blocked = refresh_hubspot(session, tmp_path / "command.db")
        assert blocked["ok"] is False
        assert blocked["stored"] is False
        session.expire_all()
        assert _counts(session)["snapshots"] == 0
        assert _counts(session)["activities"] == 0
    finally:
        session.close()
        server.shutdown()
        app.state.engine.dispose()
