"""Disconnected real-feed status and a local email-folder listing.

This module never connects HubSpot, Outlook, OneDrive, or Microsoft Graph.
It never reads credentials and never opens email file contents. The folder is
created empty so it can be populated later.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

EMAIL_DIR_NAME = "real-feed/email"
DIR_MODE = 0o700


def email_folder(database_path: Path) -> Path:
    return Path(database_path).resolve().parent / "real-feed" / "email"


def ensure_email_folder(database_path: Path) -> Path:
    folder = email_folder(database_path)
    folder.parent.mkdir(parents=True, exist_ok=True)
    folder.mkdir(parents=True, exist_ok=True)
    try:
        folder.parent.chmod(DIR_MODE)
        folder.chmod(DIR_MODE)
    except OSError:
        pass
    return folder


def list_email_folder(database_path: Path) -> dict:
    folder = ensure_email_folder(database_path)
    items = []
    try:
        entries = sorted(folder.iterdir(), key=lambda path: path.name.lower())
    except OSError:
        entries = []
    for path in entries:
        if path.name.startswith("."):
            continue
        if not path.is_file():
            continue
        try:
            stat = path.stat()
        except OSError:
            continue
        items.append(
            {
                "name": path.name,
                "size_bytes": stat.st_size,
                "modified_at": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
            }
        )
    return {
        "path": str(folder),
        "exists": folder.is_dir(),
        "empty": len(items) == 0,
        "file_count": len(items),
        "files": items,
        "contents_read": False,
        "note": "File names only. Email contents are not opened.",
    }


def real_feed_status(database_path: Path) -> dict:
    email = list_email_folder(database_path)
    connections = [
        {
            "key": "hubspot",
            "name": "HubSpot",
            "connected": False,
            "status": "not_connected",
            "detail": "CRM is not connected. No HubSpot token is used.",
        },
        {
            "key": "outlook",
            "name": "Outlook",
            "connected": False,
            "status": "not_connected",
            "detail": "Outlook is not connected. No mailbox is read.",
        },
        {
            "key": "onedrive",
            "name": "OneDrive",
            "connected": False,
            "status": "not_connected",
            "detail": "OneDrive is not connected.",
        },
        {
            "key": "microsoft_graph",
            "name": "Microsoft Graph",
            "connected": False,
            "status": "not_connected",
            "detail": "Microsoft Graph is not connected.",
        },
    ]
    return {
        "feed": "real",
        "connected": False,
        "label": "Real feed",
        "status": "not_connected",
        "message": "The real feed is not connected. CRM connections are off, and no live customer data is shown.",
        "synthetic_separated": True,
        "connections": connections,
        "email_folder": email,
        "today_actions": [],
        "today_empty_message": "No real-feed actions are shown because the real feed is not connected.",
    }
