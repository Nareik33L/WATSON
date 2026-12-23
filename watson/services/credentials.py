"""Local secret storage.

HubSpot tokens and later sharing-link secrets go to the operating-system
credential store. They are never written to SQLite, logs, or API responses.
This module does not contact HubSpot or Microsoft.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

log = logging.getLogger("watson.credentials")

SERVICE = "watson-sales-command-centre"
HUBSPOT_TOKEN = "hubspot_private_app_token"
_MEMORY: dict[str, str] = {}


def backend_name() -> str:
    forced = os.environ.get("WATSON_CREDENTIAL_BACKEND", "").strip().lower()
    if forced == "memory":
        return "memory"
    if forced == "file":
        return "file"
    if _keyring_available():
        return "os"
    return "file"


def save_secret(name: str, value: str) -> None:
    cleaned = value.strip()
    backend = backend_name()
    if not cleaned:
        delete_secret(name)
        return
    if backend == "memory":
        _MEMORY[name] = cleaned
        return
    if backend == "os":
        import keyring

        keyring.set_password(SERVICE, name, cleaned)
        return
    path = _file_path(name)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(cleaned, encoding="utf-8")
    os.chmod(path, 0o600)
    log.info("OS credential store was unavailable. Secret stored in a local file with restricted permissions.")


def get_secret(name: str) -> str:
    backend = backend_name()
    if backend == "memory":
        return _MEMORY.get(name, "")
    if backend == "os":
        import keyring

        return keyring.get_password(SERVICE, name) or ""
    path = _file_path(name)
    if not path.is_file():
        return ""
    return path.read_text(encoding="utf-8").strip()


def delete_secret(name: str) -> None:
    backend = backend_name()
    if backend == "memory":
        _MEMORY.pop(name, None)
        return
    if backend == "os":
        import keyring

        try:
            keyring.delete_password(SERVICE, name)
        except Exception:
            return
        return
    path = _file_path(name)
    if path.is_file():
        path.unlink()


def has_secret(name: str) -> bool:
    return bool(get_secret(name))


def reset_memory() -> None:
    _MEMORY.clear()


def _keyring_available() -> bool:
    try:
        import keyring
        from keyring.errors import KeyringError
    except ImportError:
        return False
    try:
        keyring.get_keyring()
        keyring.get_password(SERVICE, "__watson_probe__")
        return True
    except KeyringError:
        return False
    except Exception:
        return False


def _file_path(name: str) -> Path:
    root = Path(__file__).resolve().parents[2] / "data" / "credentials"
    safe = "".join(ch if ch.isalnum() or ch in {"-", "_"} else "_" for ch in name)
    return root / safe
