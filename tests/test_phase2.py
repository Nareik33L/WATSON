"""Phase 2 acceptance. Live HubSpot proof uses a local read-only stand-in."""

from __future__ import annotations

import os
import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text

from watson.api.app import create_app
from watson.config import ROOT, Settings
from watson.db.models import (
    ActivityContext,
    CustomerContext,
    OpportunitySnapshot,
    Recommendation,
    RecommendationDecision,
    SourceCheckpoint,
)
from watson.services.credentials import (
    HUBSPOT_TOKEN,
    backend_name,
    clear_simulated_os_store,
    enable_simulated_os_store,
    get_secret,
    reset_memory,
    save_secret,
)
from watson.services.disk_encryption import (
    CONFIRMED_ENCRYPTED,
    CONFIRMED_NOT_ENCRYPTED,
    UNABLE_TO_VERIFY,
    clear_test_verifier,
    install_test_verifier,
    verify_data_volume,
)
from watson.services.hubspot.client import HubSpotClient, HubSpotError
from watson.services.hubspot.ingest import refresh_hubspot
from hubspot_standin import StandInState, serve_standin
from watson.services.recommendations import (
    evaluate_candidate,
    record_decision,
    record_recommendation,
    visible_recommendations,
)
from watson.tenant import LIVE_ORG_ID

TOKEN = "standin-read-only-token"


@pytest.fixture(autouse=True)
def _reset_stage_b_doubles():
    _clear_doubles()
    yield
    _clear_doubles()


def _clear_doubles() -> None:
    clear_test_verifier()
    clear_simulated_os_store()
    reset_memory()


def _simulate_encryption(result: str = CONFIRMED_ENCRYPTED) -> None:
    """In-process test double. This is simulated encryption, not OS confirmation."""
    install_test_verifier(
        lambda path: {
            "result": result,
            "method": "in-process test double; simulated encryption, not OS confirmation",
            "volume": str(path),
        }
    )


def _simulate_live_gates() -> None:
    """Simulated encryption and simulated OS credential store. Not deployment proof."""
    _simulate_encryption(CONFIRMED_ENCRYPTED)
    enable_simulated_os_store()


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


def _start_standin(state: StandInState | None = None):
    server, current = serve_standin(state)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    return server, current, f"http://{host}:{port}"


def test_encryption_results_are_one_of_three(tmp_path: Path, monkeypatch):
    _clear_doubles()
    monkeypatch.setenv("WATSON_DISK_ENCRYPTION", CONFIRMED_ENCRYPTED)
    actual = verify_data_volume(tmp_path / "command.db")
    assert actual["result"] in {CONFIRMED_ENCRYPTED, CONFIRMED_NOT_ENCRYPTED, UNABLE_TO_VERIFY}
    assert actual["result"] != CONFIRMED_ENCRYPTED or "crypt" in actual["method"] or "diskutil" in actual["method"] or "manage-bde" in actual["method"]
    assert actual["volume"]
    assert actual["method"]
    assert actual["checked_at"]
    source = (ROOT / "watson" / "services" / "disk_encryption.py").read_text(encoding="utf-8")
    assert "WATSON_DISK_ENCRYPTION" not in source


def test_unable_to_verify_is_not_treated_as_encrypted(tmp_path: Path, monkeypatch):
    _clear_doubles()
    monkeypatch.setattr("watson.services.disk_encryption.shutil.which", lambda _name: None)
    client = _client(tmp_path)
    try:
        with client:
            refused = client.patch("/api/settings", json={"hubspot_token": TOKEN})
            assert refused.status_code == 409
            status = client.get("/api/system-status").json()
            assert status["encryption"]["result"] == UNABLE_TO_VERIFY
            assert "could not be verified" in status["encryption"]["message"]
            refreshed = client.post("/api/hubspot/refresh").json()
            assert refreshed["stored"] is False
            assert client.get("/api/deals").json()["live"]["count"] == 0
            assert client.get("/api/health").json()["status"] == "ok"
    finally:
        client.app.state.engine.dispose()


def test_unencrypted_disk_starts_dashboard_and_stores_no_live_data(tmp_path: Path):
    _clear_doubles()
    client = _client(tmp_path)
    try:
        with client:
            status = client.get("/api/system-status").json()
            if status["encryption"]["result"] != CONFIRMED_ENCRYPTED:
                refused = client.patch("/api/settings", json={"hubspot_token": TOKEN})
                assert refused.status_code == 409
                refreshed = client.post("/api/hubspot/refresh").json()
                assert refreshed["stored"] is False
                assert client.get("/api/customers").json()["live"]["count"] == 0
            assert client.get("/api/overview").json()["totals"]["open_count"] == 9
            assert client.get("/api/health").json()["status"] == "ok"
    finally:
        client.app.state.engine.dispose()


def test_no_token_says_hubspot_is_not_connected(tmp_path: Path):
    client = _client(tmp_path)
    try:
        with client:
            status = client.get("/api/system-status").json()
            assert status["hubspot_connected"] is False
            assert status["hubspot_token_stored"] is False
            assert client.get("/api/health").status_code == 200
    finally:
        client.app.state.engine.dispose()


def test_file_backend_is_refused_for_live_credentials(tmp_path: Path, monkeypatch):
    _clear_doubles()
    _simulate_encryption(CONFIRMED_ENCRYPTED)
    monkeypatch.setenv("WATSON_CREDENTIAL_BACKEND", "file")
    assert backend_name() == "unavailable"
    client = _client(tmp_path)
    try:
        with client:
            refused = client.patch("/api/settings", json={"hubspot_token": TOKEN})
            assert refused.status_code == 409
            assert "credential store is unavailable" in refused.json()["detail"]
            assert client.get("/api/system-status").json()["hubspot_connected"] is False
            assert client.get("/api/deals").json()["items"]
            cred_dir = ROOT / "data" / "credentials"
            if cred_dir.exists():
                for path in cred_dir.rglob("*"):
                    if path.is_file():
                        assert TOKEN not in path.read_text(encoding="utf-8", errors="ignore")
    finally:
        client.app.state.engine.dispose()
        _clear_doubles()
        monkeypatch.setenv("WATSON_CREDENTIAL_BACKEND", "memory")


def test_schema_003_exists_before_live_rows(tmp_path: Path):
    app = create_app(_settings(tmp_path))
    try:
        with app.state.engine.connect() as connection:
            versions = {row[0] for row in connection.execute(text("SELECT version FROM schema_migrations"))}
            live_rows = connection.execute(text("SELECT count(*) FROM opportunity_snapshots")).scalar()
        assert "003_recommendation_decisions" in versions
        assert live_rows == 0
    finally:
        app.state.engine.dispose()


def test_standin_ingest_is_get_only_and_pages_beyond_1000(tmp_path: Path, monkeypatch):
    # Simulated encryption and simulated OS store. Not OS confirmation.
    _simulate_live_gates()
    state = StandInState()
    state.seed_small()
    state.seed_many_deals(1001)
    server, current, url = _start_standin(state)
    monkeypatch.setenv("WATSON_HUBSPOT_URL", url)
    client = _client(tmp_path)
    try:
        with client:
            saved = client.patch("/api/settings", json={"hubspot_token": TOKEN})
            assert saved.status_code == 200
            assert TOKEN not in saved.text
            refreshed = client.post("/api/hubspot/refresh").json()
            assert refreshed["ok"] is True
            assert set(refreshed["methods"]) == {"GET"}
            assert "POST" not in current.methods
            assert "PATCH" not in current.methods
            assert "DELETE" not in current.methods
            live = client.get("/api/deals").json()
            assert live["demo"] is True
            assert len(live["items"]) == 9
            assert live["live"]["count"] == 1001
            assert live["live"]["label"] == "Live HubSpot context"
            customers = client.get("/api/customers").json()
            assert customers["live"]["count"] == 1
            activity = client.get("/api/activity").json()
            assert activity["live"]["count"] >= 1
            db_bytes = (tmp_path / "command.db").read_bytes()
            assert TOKEN.encode("utf-8") not in db_bytes
            assert TOKEN not in client.get("/api/system-status").text
    finally:
        server.shutdown()
        client.app.state.engine.dispose()


def test_second_refresh_does_not_duplicate_and_failed_refresh_keeps_context(tmp_path: Path, monkeypatch):
    # Simulated encryption and simulated OS store. Not OS confirmation.
    _simulate_live_gates()
    state = StandInState()
    state.seed_small()
    server, current, url = _start_standin(state)
    monkeypatch.setenv("WATSON_HUBSPOT_URL", url)
    client = _client(tmp_path)
    session = client.app.state.Session()
    try:
        with client:
            client.patch("/api/settings", json={"hubspot_token": TOKEN})
            first = client.post("/api/hubspot/refresh").json()
            assert first["ok"] is True
            activities = session.scalar(select(func.count()).select_from(ActivityContext).where(ActivityContext.organisation_id == LIVE_ORG_ID))
            snapshots = session.scalar(select(func.count()).select_from(OpportunitySnapshot).where(OpportunitySnapshot.organisation_id == LIVE_ORG_ID))
            second = client.post("/api/hubspot/refresh").json()
            assert second["ok"] is True
            session.expire_all()
            assert session.scalar(select(func.count()).select_from(ActivityContext).where(ActivityContext.organisation_id == LIVE_ORG_ID)) == activities
            assert session.scalar(select(func.count()).select_from(OpportunitySnapshot).where(OpportunitySnapshot.organisation_id == LIVE_ORG_ID)) == snapshots
            current.refuse_token = True
            failed = client.post("/api/hubspot/refresh").json()
            assert failed["ok"] is False
            assert TOKEN not in failed["message"]
            session.expire_all()
            assert session.scalar(select(func.count()).select_from(OpportunitySnapshot).where(OpportunitySnapshot.organisation_id == LIVE_ORG_ID)) == snapshots
    finally:
        session.close()
        server.shutdown()
        client.app.state.engine.dispose()


def test_mid_batch_failure_keeps_checkpoint(tmp_path: Path, monkeypatch):
    # Simulated encryption and simulated OS store. Not OS confirmation.
    _simulate_live_gates()
    state = StandInState()
    state.seed_small()
    server, _current, url = _start_standin(state)
    monkeypatch.setenv("WATSON_HUBSPOT_URL", url)
    app = create_app(_settings(tmp_path))
    session = app.state.Session()
    try:
        save_secret(HUBSPOT_TOKEN, TOKEN)
        first = refresh_hubspot(session, tmp_path / "command.db")
        assert first["ok"] is True
        checkpoint = session.scalars(
            select(SourceCheckpoint).where(
                SourceCheckpoint.organisation_id == LIVE_ORG_ID,
                SourceCheckpoint.source_key == "hubspot",
            )
        ).one()
        kept = checkpoint.cursor
        state.objects["deals"][0]["properties"]["dealstage"] = "negotiation"
        state.objects["deals"][0]["properties"]["hs_lastmodifieddate"] = "2026-12-22T11:00:00.000Z"
        failed = refresh_hubspot(session, tmp_path / "command.db", fail_after=0)
        assert failed["ok"] is False
        session.expire_all()
        checkpoint = session.scalars(
            select(SourceCheckpoint).where(
                SourceCheckpoint.organisation_id == LIVE_ORG_ID,
                SourceCheckpoint.source_key == "hubspot",
            )
        ).one()
        assert checkpoint.cursor == kept
    finally:
        session.close()
        server.shutdown()
        app.state.engine.dispose()


def test_field_change_and_customer_activity_clocks(tmp_path: Path, monkeypatch):
    # Simulated encryption and simulated OS store. Not OS confirmation.
    _simulate_live_gates()
    state = StandInState()
    state.seed_small()
    server, _current, url = _start_standin(state)
    monkeypatch.setenv("WATSON_HUBSPOT_URL", url)
    client = _client(tmp_path)
    session = client.app.state.Session()
    try:
        with client:
            client.patch("/api/settings", json={"hubspot_token": TOKEN})
            client.post("/api/hubspot/refresh")
            snap = session.scalars(
                select(OpportunitySnapshot).where(OpportunitySnapshot.source_opportunity_id == "deal-1")
            ).one()
            engagement = snap.last_customer_engagement_at
            assert engagement == ""
            assert snap.last_progression_at == ""
            assert snap.outstanding_action_status == "no next action recorded"
            state.objects["deals"][0]["properties"]["amount"] = "130000"
            state.objects["deals"][0]["properties"]["hs_lastmodifieddate"] = "2026-12-22T12:00:00.000Z"
            client.post("/api/hubspot/refresh")
            session.expire_all()
            snap = session.scalars(
                select(OpportunitySnapshot).where(OpportunitySnapshot.source_opportunity_id == "deal-1")
            ).one()
            assert snap.last_record_update_at == "2026-12-22T12:00:00.000Z"
            assert snap.last_progression_at == "2026-12-22T12:00:00.000Z"
            assert snap.last_customer_engagement_at == engagement
            state.objects["emails"].append(
                {
                    "id": "em-2",
                    "properties": {
                        "hs_email_subject": "Customer confirmed the meeting",
                        "hs_timestamp": "2026-12-23T09:00:00.000Z",
                        "hs_lastmodifieddate": "2026-12-23T09:00:00.000Z",
                        "hs_email_direction": "INCOMING_EMAIL",
                        "hs_email_status": "RECEIVED",
                    },
                    "associations": {
                        "companies": {"results": [{"id": "co-1"}]},
                        "deals": {"results": [{"id": "deal-1"}]},
                    },
                }
            )
            client.post("/api/hubspot/refresh")
            session.expire_all()
            snap = session.scalars(
                select(OpportunitySnapshot).where(OpportunitySnapshot.source_opportunity_id == "deal-1")
            ).one()
            assert snap.last_customer_engagement_at == "2026-12-23T09:00:00.000Z"
    finally:
        session.close()
        server.shutdown()
        client.app.state.engine.dispose()


def test_missing_activity_scope_is_incomplete_coverage(tmp_path: Path, monkeypatch):
    # Simulated encryption and simulated OS store. Not OS confirmation.
    _simulate_live_gates()
    state = StandInState()
    state.seed_small()
    state.forbidden.update({"notes", "tasks"})
    server, _current, url = _start_standin(state)
    monkeypatch.setenv("WATSON_HUBSPOT_URL", url)
    client = _client(tmp_path)
    try:
        with client:
            client.patch("/api/settings", json={"hubspot_token": TOKEN})
            refreshed = client.post("/api/hubspot/refresh").json()
            assert refreshed["ok"] is True
            coverage = {
                row["activity_type"]: row
                for row in client.get("/api/system-status").json()["hubspot_activity_coverage"]
            }
            assert coverage["notes"]["available"] is False
            assert coverage["tasks"]["available"] is False
            assert coverage["notes"]["unavailable_reason"]
            assert coverage["emails"]["available"] is True
            live = client.get("/api/deals").json()["live"]["items"][0]
            assert live["coverage"] == "incomplete"
    finally:
        server.shutdown()
        client.app.state.engine.dispose()


def test_client_refuses_non_hubspot_host_and_writes():
    try:
        HubSpotClient("token", "https://example.com")
        raise AssertionError("A foreign host was accepted.")
    except HubSpotError as exc:
        assert "token was not sent" in exc.message
    source = (ROOT / "watson" / "services" / "hubspot" / "client.py").read_text(encoding="utf-8")
    assert 'method="GET"' in source
    assert "POST" not in source
    assert "PATCH" not in source
    assert "DELETE" not in source


def test_recommendation_identity_and_suppression(tmp_path: Path):
    app = create_app(_settings(tmp_path))
    session = app.state.Session()
    try:
        close = record_recommendation(
            session,
            organisation_id=LIVE_ORG_ID,
            opportunity_ref="deal-1",
            customer_ref="co-1",
            action_key="propose_close_date_change",
            basis_key="missing_customer_confirmation",
            evidence_ids=["ev-missing"],
            circumstances={"confirmation": "missing"},
            text="Propose a close-date change because customer confirmation is missing.",
        )
        record_decision(session, close, decision="reject", reason="Wait for the customer", decision_scope="individual")
        session.commit()
        same = evaluate_candidate(
            session,
            organisation_id=LIVE_ORG_ID,
            opportunity_ref="deal-1",
            action_key="propose_close_date_change",
            basis_key="missing_customer_confirmation",
            evidence_ids=["ev-missing"],
            circumstances={"confirmation": "missing"},
        )
        assert same["suppressed"] is True
        later = evaluate_candidate(
            session,
            organisation_id=LIVE_ORG_ID,
            opportunity_ref="deal-1",
            action_key="record_customer_postponed_decision",
            basis_key="customer_postponed_decision",
            evidence_ids=["ev-postponed"],
            circumstances={"decision": "postponed"},
        )
        assert later["suppressed"] is False
        postponed = record_recommendation(
            session,
            organisation_id=LIVE_ORG_ID,
            opportunity_ref="deal-1",
            customer_ref="co-1",
            action_key="record_customer_postponed_decision",
            basis_key="customer_postponed_decision",
            evidence_ids=["ev-postponed"],
            circumstances={"decision": "postponed"},
            text="Record that the customer postponed the decision.",
        )
        session.commit()
        visible = {row.action_key for row in visible_recommendations(session, LIVE_ORG_ID)}
        assert "record_customer_postponed_decision" in visible
        assert "propose_close_date_change" not in visible
        changed = evaluate_candidate(
            session,
            organisation_id=LIVE_ORG_ID,
            opportunity_ref="deal-1",
            action_key="propose_close_date_change",
            basis_key="missing_customer_confirmation",
            evidence_ids=["ev-missing"],
            circumstances={"confirmation": "still missing", "close_date": "moved"},
        )
        assert changed["suppressed"] is False
        assert changed["recognised_previous"] is True
        stored = session.get(RecommendationDecision, close.id) or session.scalars(select(RecommendationDecision)).first()
        assert stored.original_text
        assert stored.reason == "Wait for the customer"
        assert stored.decision_scope == "individual"
        assert stored.organisation_id == LIVE_ORG_ID
        assert postponed.organisation_id == LIVE_ORG_ID
    finally:
        session.close()
        app.state.engine.dispose()


def test_decision_history_survives_restart_reset_and_model_change(tmp_path: Path):
    settings = _settings(tmp_path)
    app = create_app(settings)
    session = app.state.Session()
    rec = record_recommendation(
        session,
        organisation_id=LIVE_ORG_ID,
        opportunity_ref="deal-1",
        customer_ref="co-1",
        action_key="propose_close_date_change",
        basis_key="missing_customer_confirmation",
        evidence_ids=["ev-missing"],
        circumstances={"confirmation": "missing"},
        text="Propose a close-date change because customer confirmation is missing.",
    )
    record_decision(
        session,
        rec,
        decision="edit",
        reason="Use a softer ask",
        edited_text="Ask the customer to confirm the close date.",
        decision_scope="individual",
    )
    session.commit()
    session.close()
    app.state.engine.dispose()

    restarted = create_app(settings)
    client = TestClient(restarted)
    try:
        with client:
            status = client.get("/api/ai/status").json()
            history = status["decision_history"]
            assert history
            assert history[0]["original_text"].startswith("Propose a close-date change")
            assert history[0]["edited_text"] == "Ask the customer to confirm the close date."
            assert history[0]["reason"] == "Use a softer ask"
            client.post("/api/demo/reset")
            again = client.get("/api/ai/status").json()["decision_history"]
            assert again[0]["edited_text"] == "Ask the customer to confirm the close date."
            session = restarted.state.Session()
            suppressed, _previous = __import__(
                "watson.services.recommendations", fromlist=["is_suppressed"]
            ).is_suppressed(
                session,
                organisation_id=LIVE_ORG_ID,
                opportunity_ref="deal-1",
                action_key="propose_close_date_change",
                basis_key="missing_customer_confirmation",
                evidence_ids=["ev-missing"],
                circumstances={"confirmation": "missing"},
            )
            # edit does not suppress; reject would. Record a reject and re-check after model fields change.
            rec = session.scalars(select(Recommendation).where(Recommendation.organisation_id == LIVE_ORG_ID)).first()
            record_decision(session, rec, decision="reject", reason="Not now")
            session.commit()
            session.close()
            client.patch("/api/settings", json={"model": ""})
            status = client.get("/api/ai/status").json()
            assert status["decision_history"]
            session = restarted.state.Session()
            check = evaluate_candidate(
                session,
                organisation_id=LIVE_ORG_ID,
                opportunity_ref="deal-1",
                action_key="propose_close_date_change",
                basis_key="missing_customer_confirmation",
                evidence_ids=["ev-missing"],
                circumstances={"confirmation": "missing"},
            )
            assert check["suppressed"] is True
            session.close()
    finally:
        restarted.state.engine.dispose()


def test_ai_limits_are_configurable_and_not_phase1_caps(monkeypatch):
    from watson.services.ai.limits import limits_for

    defaults = limits_for()
    assert defaults.max_input_chars != 24000
    assert defaults.max_output_tokens != 2048
    monkeypatch.setenv("WATSON_AI_MAX_INPUT_CHARS", "50000")
    monkeypatch.setenv("WATSON_AI_MAX_OUTPUT_TOKENS", "4096")
    configured = limits_for("ollama", "phi3", {"max_input_chars": 80000, "max_output_tokens": 1024})
    assert configured.max_input_chars == 50000
    assert configured.max_output_tokens == 4096
    capable = limits_for("ollama", "phi3", {"max_input_chars": 80000, "max_output_tokens": 1024})
    monkeypatch.delenv("WATSON_AI_MAX_INPUT_CHARS", raising=False)
    monkeypatch.delenv("WATSON_AI_MAX_OUTPUT_TOKENS", raising=False)
    capable = limits_for("ollama", "phi3", {"max_input_chars": 80000, "max_output_tokens": 1024})
    assert capable.max_input_chars == 80000
    assert capable.max_output_tokens == 1024


def test_startup_catchup_without_duplicates(tmp_path: Path, monkeypatch):
    # Simulated encryption and simulated OS store. Not OS confirmation.
    _simulate_live_gates()
    state = StandInState()
    state.seed_small()
    server, _current, url = _start_standin(state)
    monkeypatch.setenv("WATSON_HUBSPOT_URL", url)
    settings = _settings(tmp_path)
    reset_memory()
    app = create_app(settings)
    client = TestClient(app)
    try:
        with client:
            client.patch("/api/settings", json={"hubspot_token": TOKEN})
            client.post("/api/hubspot/refresh")
            count = client.get("/api/activity").json()["live"]["count"]
    finally:
        client.app.state.engine.dispose()
    restarted = create_app(settings)
    client = TestClient(restarted)
    try:
        with client:
            again = client.post("/api/hubspot/refresh").json()
            assert again["ok"] is True
            assert client.get("/api/activity").json()["live"]["count"] == count
            assert client.get("/api/deals").json()["live"]["count"] == 1
    finally:
        server.shutdown()
        restarted.state.engine.dispose()
