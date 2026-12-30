"""Verify full-disk encryption of the volume that holds live data.

Production verification always queries the operating system. An environment
override, user assertion, missing tool, or inconclusive query is never treated
as confirmed_encrypted. Unable to verify is not confirmation.
"""

from __future__ import annotations

import platform
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

CONFIRMED_ENCRYPTED = "confirmed_encrypted"
CONFIRMED_NOT_ENCRYPTED = "confirmed_not_encrypted"
UNABLE_TO_VERIFY = "unable_to_verify"
_RESULTS = {CONFIRMED_ENCRYPTED, CONFIRMED_NOT_ENCRYPTED, UNABLE_TO_VERIFY}

# In-process test double only. Production code never reads an environment override.
_TEST_VERIFIER = None


def install_test_verifier(verifier) -> None:
    global _TEST_VERIFIER
    _TEST_VERIFIER = verifier


def clear_test_verifier() -> None:
    global _TEST_VERIFIER
    _TEST_VERIFIER = None


def verify_data_volume(data_path: Path) -> dict:
    checked_at = datetime.now(timezone.utc).isoformat()
    if _TEST_VERIFIER is not None:
        payload = _TEST_VERIFIER(data_path)
        if not isinstance(payload, dict) or payload.get("result") not in _RESULTS:
            return _payload(UNABLE_TO_VERIFY, "test verifier returned an inconclusive result", str(data_path), checked_at)
        result = payload["result"]
        return _payload(
            result,
            str(payload.get("method") or "in-process test double"),
            str(payload.get("volume") or data_path),
            checked_at,
        )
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
            return UNABLE_TO_VERIFY, "linux volume ancestry was inconclusive", source
    if not types:
        return UNABLE_TO_VERIFY, "linux volume ancestry was inconclusive", source
    if any(item == "crypt" for item in types):
        return CONFIRMED_ENCRYPTED, "linux volume ancestry includes a crypt mapping", source
    return CONFIRMED_NOT_ENCRYPTED, "linux volume ancestry has no crypt mapping", source


def _macos(target: Path) -> tuple[str, str, str]:
    volume = _macos_volume(target)
    if not volume:
        return UNABLE_TO_VERIFY, "could not identify the volume holding the data directory", str(target)
    if shutil.which("diskutil") is None:
        return UNABLE_TO_VERIFY, "diskutil is not available", volume
    output = _run(["diskutil", "info", volume])
    if not output:
        return UNABLE_TO_VERIFY, "diskutil info was inconclusive", volume
    lowered = output.lower()
    if "filevault:                 yes" in lowered or "encrypted:                 yes" in lowered:
        return CONFIRMED_ENCRYPTED, "diskutil info for the data volume", volume
    if "filevault:                 no" in lowered or "encrypted:                 no" in lowered:
        return CONFIRMED_NOT_ENCRYPTED, "diskutil info for the data volume", volume
    return UNABLE_TO_VERIFY, "diskutil info for the data volume was inconclusive", volume


def _macos_volume(target: Path) -> str:
    if shutil.which("df") is None:
        return ""
    output = _run(["df", "-P", str(target)])
    lines = [line for line in output.splitlines() if line.strip()]
    if len(lines) < 2:
        return ""
    parts = lines[-1].split()
    return parts[0] if parts else ""


def _windows(target: Path) -> tuple[str, str, str]:
    drive = Path(target).resolve().drive or "C:"
    if shutil.which("manage-bde") is None:
        return UNABLE_TO_VERIFY, "manage-bde is not available", drive
    output = _run(["manage-bde", "-status", drive])
    if not output:
        return UNABLE_TO_VERIFY, "manage-bde status was inconclusive", drive
    lowered = output.lower()
    protection_on = "protection on" in lowered
    protection_off = "protection off" in lowered
    encrypted = "fully encrypted" in lowered or "percentage encrypted: 100" in lowered
    decrypted = "fully decrypted" in lowered or "percentage encrypted: 0" in lowered
    if protection_on and encrypted:
        return CONFIRMED_ENCRYPTED, "manage-bde status for the data volume", drive
    if protection_off or decrypted:
        return CONFIRMED_NOT_ENCRYPTED, "manage-bde status for the data volume", drive
    return UNABLE_TO_VERIFY, "manage-bde status was inconclusive", drive


def _run(command: list[str]) -> str:
    completed = subprocess.run(command, check=False, capture_output=True, text=True, timeout=8)
    if completed.returncode != 0:
        return ""
    return (completed.stdout or "").strip()
