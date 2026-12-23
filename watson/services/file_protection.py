"""Protect the local data directory and SQLite files.

Live storage and token save require directory 0700 and database, WAL, SHM, and
journal files at 0600. If a required mode cannot be set or verified, live
storage is refused. The dashboard may still start.
"""

from __future__ import annotations

import os
import stat
from pathlib import Path

DIR_MODE = 0o700
FILE_MODE = 0o600
_SIDECARS = ("", "-wal", "-shm", "-journal")


def sqlite_paths(database_path: Path) -> list[Path]:
    return [Path(str(database_path) + suffix) for suffix in _SIDECARS]


def protect_data_files(database_path: Path) -> dict:
    data_dir = database_path.parent
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
        data_dir.chmod(DIR_MODE)
    except OSError:
        pass
    for path in sqlite_paths(database_path):
        if not path.exists():
            continue
        try:
            path.chmod(FILE_MODE)
        except OSError:
            pass
    return inspect_data_files(database_path)


def inspect_data_files(database_path: Path) -> dict:
    data_dir = database_path.parent
    files = []
    reasons = []
    directory_mode = _mode(data_dir) if data_dir.exists() else None
    directory_ok = directory_mode == DIR_MODE
    if not data_dir.exists():
        reasons.append("The data directory does not exist.")
    elif not directory_ok:
        reasons.append(
            f"The data directory mode is {oct(directory_mode) if directory_mode is not None else 'unknown'}, not 0700."
        )
    database_present = database_path.is_file()
    if not database_present:
        reasons.append("The SQLite database file is missing.")
    for path in sqlite_paths(database_path):
        present = path.exists()
        mode = _mode(path) if present else None
        required = path == database_path or present
        ok = (not required) or (present and mode == FILE_MODE)
        if path == database_path and present and mode != FILE_MODE:
            reasons.append(f"{path.name} mode is {oct(mode) if mode is not None else 'unknown'}, not 0600.")
        elif present and mode != FILE_MODE:
            reasons.append(f"{path.name} mode is {oct(mode) if mode is not None else 'unknown'}, not 0600.")
        files.append(
            {
                "name": path.name,
                "present": present,
                "mode": oct(mode) if mode is not None else None,
                "required_mode": "0600",
                "ok": ok if present or path == database_path else True,
            }
        )
    allowed = directory_ok and database_present and all(item["ok"] for item in files if item["present"] or item["name"] == database_path.name)
    return {
        "allowed": allowed and not reasons,
        "directory": str(data_dir),
        "directory_mode": oct(directory_mode) if directory_mode is not None else None,
        "directory_ok": directory_ok,
        "files": files,
        "reasons": reasons,
        "message": (
            "Data directory and SQLite files have the required local protections."
            if allowed and not reasons
            else "Local file protection is not valid. Live customer data is not stored."
        ),
    }


def _mode(path: Path) -> int | None:
    try:
        return stat.S_IMODE(path.stat().st_mode)
    except OSError:
        return None


def current_umask_safe() -> None:
    os.umask(0o077)
