"""Stage B security gates. Simulated encryption and credentials are labelled."""

from __future__ import annotations

import os
import stat
import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text

from watson.api.app import create_app
from watson.config import ROOT, Settings
from watson.db.models import ActivityContext, CustomerContext, OpportunitySnapshot
from watson.services.cloud_sync import check_data_directory
from watson.services.credentials import (
    HUBSPOT_TOKEN,
    CredentialStoreError,
    backend_name,
    clear_simulated_os_store,
    enable_simulated_os_store,
    get_secret,
    live_store_available,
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
from watson.services.file_protection import inspect_data_files, protect_data_files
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


def _settings(database_path: Path) -> Settings:
    return Settings(
        host="127.0.0.1",
        port=8741,
        open_browser=False,
        database_path=database_path,
        log_level="WARNING",
        root=ROOT,
        frontend_dist=database_path.parent / "dist",
        config_files=[],
        ollama_url="http://127.0.0.1:9",
        ollama_model="",
    )


def _client(database_path: Path) -> TestClient:
    app = create_app(_settings(database_path))
    client = TestClient(app)
    client.app = app
    return client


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


def _start_standin(state: StandInState | None = None):
    server, current = serve_standin(state)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    return server, current, f"http://{host}:{port}"


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def test_production_encryption_override_cannot_confirm(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("WATSON_DISK_ENCRYPTION", CONFIRMED_ENCRYPTED)
    result = verify_data_volume(tmp_path / "command.db")
    assert result["result"] in {CONFIRMED_ENCRYPTED, CONFIRMED_NOT_ENCRYPTED, UNABLE_TO_VERIFY}
    real = verify_data_volume(tmp_path / "command.db")
    monkeypatch.delenv("WATSON_DISK_ENCRYPTION", raising=False)
    without_override = verify_data_volume(tmp_path / "command.db")
    assert result["result"] == without_override["result"]
    assert real["volume"]
    assert real["method"]
    assert real["checked_at"]
    source = (ROOT / "watson" / "services" / "disk_encryption.py").read_text(encoding="utf-8")
    assert "os.environ" not in source
    assert "WATSON_DISK_ENCRYPTION" not in source


def test_linux_plain_volume_and_mapper_without_crypt(tmp_path: Path, monkeypatch):
    if os.uname().sysname != "Linux":
        pytest.skip("Linux volume ancestry is checked on Linux.")

    def mapper_run(command: list[str]) -> str:
        if command[0] == "findmnt":
            return "/dev/mapper/vg-root"
        if command[0] == "lsblk":
            return "vg-root lvm\nvda disk"
        return ""

    monkeypatch.setattr("watson.services.disk_encryption._run", mapper_run)
    mapped = verify_data_volume(tmp_path / "command.db")
    assert mapped["result"] == CONFIRMED_NOT_ENCRYPTED
    assert mapped["result"] != CONFIRMED_ENCRYPTED

    def crypt_run(command: list[str]) -> str:
        if command[0] == "findmnt":
            return "/dev/mapper/cryptroot"
        if command[0] == "lsblk":
            return "cryptroot crypt\nvda disk"
        return ""

    monkeypatch.setattr("watson.services.disk_encryption._run", crypt_run)
    encrypted = verify_data_volume(tmp_path / "command.db")
    assert encrypted["result"] == CONFIRMED_ENCRYPTED
    assert "crypt" in encrypted["method"]

    monkeypatch.setattr("watson.services.disk_encryption.shutil.which", lambda _name: None)
    missing = verify_data_volume(tmp_path / "command.db")
    assert missing["result"] == UNABLE_TO_VERIFY


def test_real_volume_query_records_method_volume_and_time(tmp_path: Path):
    result = verify_data_volume(tmp_path / "command.db")
    assert result["result"] in {CONFIRMED_ENCRYPTED, CONFIRMED_NOT_ENCRYPTED, UNABLE_TO_VERIFY}
    assert result["method"]
    assert result["volume"]
    assert result["checked_at"]


def test_memory_backend_cannot_save_live_token_or_ingest(tmp_path: Path, monkeypatch):
    _simulate_encryption(CONFIRMED_ENCRYPTED)
    monkeypatch.setenv("WATSON_CREDENTIAL_BACKEND", "memory")
    assert backend_name() == "memory"
    assert live_store_available() is False
    with pytest.raises(CredentialStoreError):
        save_secret(HUBSPOT_TOKEN, TOKEN)
    client = _client(tmp_path / "command.db")
    try:
        with client:
            refused = client.patch("/api/settings", json={"hubspot_token": TOKEN})
            assert refused.status_code == 409
            refreshed = client.post("/api/hubspot/refresh").json()
            assert refreshed["stored"] is False
            assert client.get("/api/system-status").json()["hubspot_connected"] is False
            assert client.get("/api/health").json()["status"] == "ok"
    finally:
        client.app.state.engine.dispose()
        monkeypatch.setenv("WATSON_CREDENTIAL_BACKEND", "memory")


def test_unavailable_os_store_refuses_token_and_starts_dashboard(tmp_path: Path, monkeypatch):
    _simulate_encryption(CONFIRMED_ENCRYPTED)
    monkeypatch.setenv("WATSON_CREDENTIAL_BACKEND", "file")
    assert backend_name() == "unavailable"
    client = _client(tmp_path / "command.db")
    try:
        with client:
            refused = client.patch("/api/settings", json={"hubspot_token": TOKEN})
            assert refused.status_code == 409
            assert client.get("/api/deals").json()["items"]
            assert client.get("/api/health").status_code == 200
    finally:
        client.app.state.engine.dispose()
        monkeypatch.setenv("WATSON_CREDENTIAL_BACKEND", "memory")


def test_token_save_refused_when_encryption_is_not_confirmed(tmp_path: Path):
    enable_simulated_os_store()
    actual = verify_data_volume(tmp_path / "command.db")
    client = _client(tmp_path / "command.db")
    try:
        with client:
            if actual["result"] != CONFIRMED_ENCRYPTED:
                refused = client.patch("/api/settings", json={"hubspot_token": TOKEN})
                assert refused.status_code == 409
                assert get_secret(HUBSPOT_TOKEN) == ""
            status = client.get("/api/settings").json()
            assert status["encryption_result"] == actual["result"]
            assert status["token_save_allowed"] is (actual["result"] == CONFIRMED_ENCRYPTED and live_store_available())
    finally:
        client.app.state.engine.dispose()


def test_simulated_os_store_can_save_token_without_sqlite_leak(tmp_path: Path):
    # Simulated encryption and simulated OS store. Not OS confirmation.
    _simulate_live_gates()
    client = _client(tmp_path / "command.db")
    try:
        with client:
            saved = client.patch("/api/settings", json={"hubspot_token": TOKEN})
            assert saved.status_code == 200
            assert TOKEN not in saved.text
            assert saved.json()["hubspot_token_stored"] is True
            assert saved.json()["credential_backend"] == "os"
            assert get_secret(HUBSPOT_TOKEN) == TOKEN
            db_bytes = (tmp_path / "command.db").read_bytes()
            assert TOKEN.encode("utf-8") not in db_bytes
            assert TOKEN not in client.get("/api/system-status").text
    finally:
        client.app.state.engine.dispose()


def test_existing_wide_directory_is_tightened_and_sqlite_files_are_private(tmp_path: Path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    data_dir.chmod(0o755)
    database = data_dir / "command.db"
    client = _client(database)
    try:
        with client:
            assert _mode(data_dir) == 0o700
            protection = inspect_data_files(database)
            assert protection["allowed"] is True
            assert _mode(database) == 0o600
            for suffix in ("-wal", "-shm", "-journal"):
                sidecar = Path(str(database) + suffix)
                if sidecar.exists():
                    assert _mode(sidecar) == 0o600
            status = client.get("/api/system-status").json()
            assert status["file_protection"]["allowed"] is True
            assert status["file_protection"]["directory_mode"] == "0o700"
    finally:
        client.app.state.engine.dispose()


def test_invalid_file_modes_refuse_token_save_and_ingest(tmp_path: Path, monkeypatch):
    _simulate_live_gates()
    database = tmp_path / "command.db"
    client = _client(database)
    try:
        with client:
            tmp_path.chmod(0o755)
            database.chmod(0o644)

            def fail_chmod(self, mode):
                raise OSError("mode change refused")

            monkeypatch.setattr(Path, "chmod", fail_chmod)
            refused = client.patch("/api/settings", json={"hubspot_token": TOKEN})
            assert refused.status_code == 409
            refreshed = client.post("/api/hubspot/refresh").json()
            assert refreshed["stored"] is False
            assert client.get("/api/health").json()["status"] == "ok"
    finally:
        client.app.state.engine.dispose()


def test_onedrive_and_dropbox_paths_refuse_live_storage(tmp_path: Path):
    _simulate_live_gates()
    for folder in ("OneDrive", "Dropbox", "OneDrive - Contoso"):
        data_dir = tmp_path / folder / "watson-data"
        data_dir.mkdir(parents=True)
        client = _client(data_dir / "command.db")
        try:
            with client:
                refused = client.patch("/api/settings", json={"hubspot_token": TOKEN})
                assert refused.status_code == 409
                status = client.get("/api/system-status").json()
                assert status["cloud_sync"]["result"] == "refused"
                assert status["live_storage_allowed"] is False
                refreshed = client.post("/api/hubspot/refresh").json()
                assert refreshed["stored"] is False
        finally:
            client.app.state.engine.dispose()


def test_unreadable_onedrive_metadata_and_unresolvable_path_refuse(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("OneDrive", "")
    unreadable = check_data_directory(tmp_path)
    assert unreadable["allowed"] is False
    assert unreadable["result"] == "unable_to_verify"
    monkeypatch.delenv("OneDrive", raising=False)

    def boom(self, *args, **kwargs):
        raise OSError("unresolvable")

    monkeypatch.setattr(Path, "resolve", boom)
    unresolved = check_data_directory(tmp_path)
    assert unresolved["allowed"] is False
    assert unresolved["result"] == "unable_to_verify"
    assert "could not be verified" in unresolved["message"]


def test_hidden_live_context_is_preserved_and_demo_totals_stay_separate(tmp_path: Path, monkeypatch):
    # Simulated encryption and simulated OS store. Not OS confirmation.
    _simulate_live_gates()
    state = StandInState()
    state.seed_small()
    server, _current, url = _start_standin(state)
    monkeypatch.setenv("WATSON_HUBSPOT_URL", url)
    database = tmp_path / "command.db"
    client = _client(database)
    session = client.app.state.Session()
    try:
        with client:
            saved = client.patch("/api/settings", json={"hubspot_token": TOKEN})
            assert saved.status_code == 200
            refreshed = client.post("/api/hubspot/refresh").json()
            assert refreshed["ok"] is True
            live_before = client.get("/api/deals").json()["live"]
            assert live_before["count"] >= 1
            assert live_before["hidden"] is False
            snapshots = session.scalar(
                select(func.count()).select_from(OpportunitySnapshot).where(OpportunitySnapshot.organisation_id == LIVE_ORG_ID)
            )
            customers = session.scalar(
                select(func.count()).select_from(CustomerContext).where(CustomerContext.organisation_id == LIVE_ORG_ID)
            )
            activities = session.scalar(
                select(func.count()).select_from(ActivityContext).where(ActivityContext.organisation_id == LIVE_ORG_ID)
            )
            demo_open = client.get("/api/overview").json()["totals"]["open_count"]
            assert demo_open == 9
            assert len(client.get("/api/deals").json()["items"]) == 9

            _simulate_encryption(CONFIRMED_NOT_ENCRYPTED)
            hidden = client.get("/api/deals").json()
            assert hidden["live"]["hidden"] is True
            assert hidden["live"]["count"] == 0
            assert hidden["live"]["items"] == []
            assert len(hidden["items"]) == 9
            assert client.get("/api/customers").json()["live"]["hidden"] is True
            assert client.get("/api/activity").json()["live"]["hidden"] is True
            assert client.get("/api/overview").json()["totals"]["open_count"] == 9
            status = client.get("/api/system-status").json()
            assert status["live_context_visible"] is False
            assert status["hubspot_connected"] is False
            session.expire_all()
            assert session.scalar(
                select(func.count()).select_from(OpportunitySnapshot).where(OpportunitySnapshot.organisation_id == LIVE_ORG_ID)
            ) == snapshots
            assert session.scalar(
                select(func.count()).select_from(CustomerContext).where(CustomerContext.organisation_id == LIVE_ORG_ID)
            ) == customers
            assert session.scalar(
                select(func.count()).select_from(ActivityContext).where(ActivityContext.organisation_id == LIVE_ORG_ID)
            ) == activities

            _simulate_live_gates()
            restored = client.get("/api/deals").json()["live"]
            assert restored["hidden"] is False
            assert restored["count"] == live_before["count"]
    finally:
        session.close()
        server.shutdown()
        client.app.state.engine.dispose()


def test_schema_003_or_file_protection_failure_hides_live_context(tmp_path: Path, monkeypatch):
    # Simulated encryption and simulated OS store. Not OS confirmation.
    _simulate_live_gates()
    state = StandInState()
    state.seed_small()
    server, _current, url = _start_standin(state)
    monkeypatch.setenv("WATSON_HUBSPOT_URL", url)
    database = tmp_path / "command.db"
    client = _client(database)
    session = client.app.state.Session()
    try:
        with client:
            client.patch("/api/settings", json={"hubspot_token": TOKEN})
            assert client.post("/api/hubspot/refresh").json()["ok"] is True
            snapshots = session.scalar(
                select(func.count()).select_from(OpportunitySnapshot).where(OpportunitySnapshot.organisation_id == LIVE_ORG_ID)
            )
            session.execute(text("DELETE FROM schema_migrations WHERE version = '003_recommendation_decisions'"))
            session.commit()
            hidden = client.get("/api/deals").json()["live"]
            assert hidden["hidden"] is True
            assert hidden["count"] == 0
            session.expire_all()
            assert session.scalar(
                select(func.count()).select_from(OpportunitySnapshot).where(OpportunitySnapshot.organisation_id == LIVE_ORG_ID)
            ) == snapshots
            assert client.get("/api/overview").json()["totals"]["open_count"] == 9
    finally:
        session.close()
        server.shutdown()
        client.app.state.engine.dispose()


def test_real_credential_backend_probe_does_not_store_a_token(monkeypatch):
    monkeypatch.delenv("WATSON_CREDENTIAL_BACKEND", raising=False)
    name = backend_name()
    assert name in {"os", "unavailable"}
    monkeypatch.setenv("WATSON_CREDENTIAL_BACKEND", "memory")
