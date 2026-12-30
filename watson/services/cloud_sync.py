"""Detect cloud-synchronised locations for the application data directory.

Live storage is refused when the real path is under OneDrive or Dropbox, or
when the location cannot be verified. Uncertainty is not treated as safe.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

ALLOWED = "allowed"
REFUSED = "refused"
UNABLE_TO_VERIFY = "unable_to_verify"

_OTHER_CLIENTS = (
    ("google-drive", ("Google Drive", "GoogleDrive", "google-drive")),
    ("icloud", ("iCloud Drive", "iCloudDrive", "com~apple~CloudDocs")),
    ("box", ("Box", "Box Sync")),
    ("mega", ("MEGA", "MEGAsync")),
    ("nextcloud", ("Nextcloud",)),
    ("owncloud", ("ownCloud",)),
    ("syncthing", ("Syncthing",)),
)


def check_data_directory(data_dir: Path) -> dict:
    method = "resolved real path, OneDrive and Dropbox locations, and other detected sync clients"
    try:
        real = data_dir.expanduser().resolve()
    except OSError:
        return _payload(
            UNABLE_TO_VERIFY,
            str(data_dir),
            method,
            "The data-directory location could not be verified. Live customer data is not stored.",
        )
    checked = str(real)
    locations, uncertain = _known_locations()
    if uncertain:
        return _payload(UNABLE_TO_VERIFY, checked, method, uncertain)
    for label, location in locations:
        if _is_under(real, location):
            return _payload(
                REFUSED,
                checked,
                method,
                f"The data directory is under a {label} synchronised location. Live customer data is not stored.",
            )
    other = _other_client_result(real)
    if other is not None:
        return other
    if _named_sync_directory(real):
        return _payload(
            REFUSED,
            checked,
            method,
            "The data directory is under a known cloud-synchronised folder. Live customer data is not stored.",
        )
    return _payload(
        ALLOWED,
        checked,
        method,
        "The data directory is not under a detected cloud-synchronised location.",
    )


def _known_locations() -> tuple[list[tuple[str, Path]], str]:
    locations: list[tuple[str, Path]] = []
    for variable in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        if variable not in os.environ:
            continue
        raw = os.environ.get(variable, "").strip()
        if not raw:
            return [], f"{variable} is set but unreadable. Live customer data is not stored."
        try:
            locations.append(("OneDrive", Path(raw).expanduser().resolve()))
        except OSError:
            return [], f"{variable} could not be resolved. Live customer data is not stored."
    dropbox, dropbox_error = _dropbox_locations()
    if dropbox_error:
        return [], dropbox_error
    locations.extend(dropbox)
    cloud_storage = Path.home() / "Library" / "CloudStorage"
    if cloud_storage.is_dir():
        try:
            for entry in cloud_storage.iterdir():
                name = entry.name
                if name.startswith("OneDrive") or name.startswith("Dropbox"):
                    locations.append((name.split("-", 1)[0], entry.resolve()))
        except OSError:
            return [], "macOS CloudStorage entries could not be read. Live customer data is not stored."
    home = Path.home()
    for name in ("OneDrive", "Dropbox"):
        candidate = home / name
        if candidate.exists():
            try:
                locations.append((name, candidate.resolve()))
            except OSError:
                return [], f"The {name} folder could not be resolved. Live customer data is not stored."
    try:
        for entry in home.iterdir():
            if entry.name.startswith("OneDrive - "):
                locations.append(("OneDrive", entry.resolve()))
    except OSError:
        return [], "The home directory could not be inspected for OneDrive folders. Live customer data is not stored."
    return locations, ""


def _dropbox_locations() -> tuple[list[tuple[str, Path]], str]:
    locations: list[tuple[str, Path]] = []
    candidates = [
        Path.home() / ".dropbox" / "info.json",
        Path.home() / "AppData" / "Local" / "Dropbox" / "info.json",
        Path.home() / "AppData" / "Roaming" / "Dropbox" / "info.json",
    ]
    for info in candidates:
        if not info.exists():
            continue
        try:
            payload = json.loads(info.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            return [], "The Dropbox info file is present but unreadable. Live customer data is not stored."
        if not isinstance(payload, dict):
            return [], "The Dropbox info file is present but unreadable. Live customer data is not stored."
        found = False
        for account in payload.values():
            if not isinstance(account, dict):
                continue
            path = str(account.get("path") or "").strip()
            if not path:
                continue
            try:
                locations.append(("Dropbox", Path(path).expanduser().resolve()))
                found = True
            except OSError:
                return [], "The Dropbox folder could not be resolved. Live customer data is not stored."
        if not found:
            return [], "The Dropbox info file is present but unreadable. Live customer data is not stored."
    return locations, ""


def _other_client_result(real: Path) -> dict | None:
    method = "other detected sync clients"
    home = Path.home()
    for label, names in _OTHER_CLIENTS:
        detected_paths = []
        detected = False
        for name in names:
            candidate = home / name
            if candidate.exists():
                detected = True
                try:
                    detected_paths.append(candidate.resolve())
                except OSError:
                    return _payload(
                        UNABLE_TO_VERIFY,
                        str(real),
                        method,
                        f"A {label} sync client was detected, but its folder could not be resolved. Live customer data is not stored.",
                    )
        config = home / f".{label}"
        if config.exists():
            detected = True
        if not detected:
            continue
        if not detected_paths:
            return _payload(
                UNABLE_TO_VERIFY,
                str(real),
                method,
                f"A {label} sync client was detected, and the data directory relationship could not be determined. Live customer data is not stored.",
            )
        if any(_is_under(real, path) for path in detected_paths):
            return _payload(
                REFUSED,
                str(real),
                method,
                f"The data directory is under a {label} synchronised location. Live customer data is not stored.",
            )
    return None


def _named_sync_directory(real: Path) -> bool:
    for part in real.parts:
        if part == "OneDrive" or part.startswith("OneDrive - ") or part == "Dropbox":
            return True
        if part.startswith("OneDrive") and "CloudStorage" in real.parts:
            return True
        if part.startswith("Dropbox") and "CloudStorage" in real.parts:
            return True
    return False


def _is_under(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def _payload(result: str, path: str, method: str, message: str) -> dict:
    return {
        "result": result,
        "path": path,
        "method": method,
        "message": message,
        "allowed": result == ALLOWED,
    }
