"""Disconnected real-feed status. Temporary databases only. No live connections."""

from pathlib import Path

from watson.services.real_feed import email_folder, real_feed_status


def test_real_feed_creates_empty_email_folder_and_stays_disconnected(tmp_path: Path):
    database = tmp_path / "command.db"
    payload = real_feed_status(database)
    folder = email_folder(database)

    assert payload["connected"] is False
    assert payload["status"] == "not_connected"
    assert payload["today_actions"] == []
    assert all(item["connected"] is False for item in payload["connections"])
    assert folder.is_dir()
    assert payload["email_folder"]["path"] == str(folder)
    assert payload["email_folder"]["empty"] is True
    assert payload["email_folder"]["files"] == []
    assert payload["email_folder"]["contents_read"] is False


def test_real_feed_lists_file_names_without_reading_contents(tmp_path: Path):
    database = tmp_path / "command.db"
    folder = email_folder(database)
    real_feed_status(database)
    sample = folder / "later-note.eml"
    sample.write_text("SECRET CUSTOMER EMAIL BODY", encoding="utf-8")

    payload = real_feed_status(database)
    names = [item["name"] for item in payload["email_folder"]["files"]]
    dumped = str(payload)

    assert names == ["later-note.eml"]
    assert payload["email_folder"]["contents_read"] is False
    assert "SECRET CUSTOMER EMAIL BODY" not in dumped
