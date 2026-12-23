"""Verify full-disk encryption of the volume that holds live data.

Unable to verify is not confirmation. Live customer data is stored only when
the result is confirmed_encrypted.
"""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

CONFIRMED_ENCRYPTED = "confirmed_encrypted"
CONFIRMED_NOT_ENCRYPTED = "confirmed_not_encrypted"
UNABLE_TO_VERIFY = "unable_to_verify"
_RESULTS = {CONFIRMED_ENCRYPTED, CONFIRMED_NOT_ENCRYPTED, UNABLE_TO_VERIFY}


def verify_data_volume(data_path: Path) -> dict:
    forced = os.environ.get("WATSON_DISK_ENCRYPTION", "").strip()
    checked_at = datetime.now(timezone.utc).isoformat()
    if forced in _RESULTS:
        return _payload(forced, "test override", str(data_path), checked_at)
    target = data_path if data_path.exists() else data_path.parent
    system = platform.system()
    try:
        if system == "Linux":
            result, method, volume = _linux(target)
        elif system == "Darwin":
            result, method, volume = _macos(target)
        elif system == "Windows":
            result, method, volume = _windows(target)
        else:
            result, method, volume = UNABLE_TO_VERIFY, f"unsupported operating system {system}", str(target)
    except Exception:
        result, method, volume = UNABLE_TO_VERIFY, "encryption query failed", str(target)
    if result not in _RESULTS:
        result = UNABLE_TO_VERIFY
    return _payload(result, method, volume, checked_at)


def live_storage_allowed(data_path: Path) -> bool:
    return verify_data_volume(data_path)["result"] == CONFIRMED_ENCRYPTED


def _payload(result: str, method: str, volume: str, checked_at: str) -> dict:
    messages = {
        CONFIRMED_ENCRYPTED: "The volume holding the data directory is encrypted.",
        CONFIRMED_NOT_ENCRYPTED: "The disk is not encrypted. Live customer data is not stored.",
        UNABLE_TO_VERIFY: "Encryption could not be verified. Live customer data is not stored.",
    }
    return {
        "result": result,
        "method": method,
        "volume": volume,
        "checked_at": checked_at,
        "message": messages[result],
        "live_storage_allowed": result == CONFIRMED_ENCRYPTED,
    }


def _linux(target: Path) -> tuple[str, str, str]:
    if shutil.which("findmnt") is None or shutil.which("lsblk") is None:
        return UNABLE_TO_VERIFY, "findmnt or lsblk is not available", str(target)
    source = _run(["findmnt", "-n", "-o", "SOURCE", "--target", str(target)])
    if not source:
        return UNABLE_TO_VERIFY, "could not identify the volume holding the data directory", str(target)
    source = source.split("[", 1)[0]
    rows = _run(["lsblk", "-n", "-s", "-o", "NAME,TYPE", source])
    if not rows:
        return UNABLE_TO_VERIFY, "could not inspect the volume holding the data directory", source
    types = []
    for line in rows.splitlines():
        parts = line.split()
        if len(parts) >= 2:
            types.append(parts[-1])
        elif parts:
            types.append(parts[0])
    if any(item == "crypt" for item in types) or "/mapper/" in source or source.startswith("/dev/dm-"):
        return CONFIRMED_ENCRYPTED, "linux volume ancestry includes a crypt mapping", source
    if types:
        return CONFIRMED_NOT_ENCRYPTED, "linux volume ancestry has no crypt mapping", source
    return UNABLE_TO_VERIFY, "linux volume ancestry was inconclusive", source


def _macos(target: Path) -> tuple[str, str, str]:
    if shutil.which("fdesetup") is None:
        return UNABLE_TO_VERIFY, "fdesetup is not available", str(target)
    output = _run(["fdesetup", "status"])
    lowered = output.lower()
    if "filevault is on" in lowered:
        return CONFIRMED_ENCRYPTED, "fdesetup status", str(target)
    if "filevault is off" in lowered:
        return CONFIRMED_NOT_ENCRYPTED, "fdesetup status", str(target)
    return UNABLE_TO_VERIFY, "fdesetup status was inconclusive", str(target)


def _windows(target: Path) -> tuple[str, str, str]:
    drive = Path(target).resolve().drive or "C:"
    if shutil.which("manage-bde") is None:
        return UNABLE_TO_VERIFY, "manage-bde is not available", drive
    output = _run(["manage-bde", "-status", drive])
    lowered = output.lower()
    if "protection on" in lowered or "percentage encrypted: 100" in lowered:
        return CONFIRMED_ENCRYPTED, "manage-bde status", drive
    if "protection off" in lowered or "fully decrypted" in lowered:
        return CONFIRMED_NOT_ENCRYPTED, "manage-bde status", drive
    return UNABLE_TO_VERIFY, "manage-bde status was inconclusive", drive


def _run(command: list[str]) -> str:
    completed = subprocess.run(command, check=False, capture_output=True, text=True, timeout=8)
    if completed.returncode != 0:
        return ""
    return (completed.stdout or "").strip()
