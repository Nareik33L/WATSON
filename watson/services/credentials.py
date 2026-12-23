"""Local secret storage.

Live HubSpot tokens go to the operating-system credential store only.
Tests may force an in-memory backend. There is no plaintext-file fallback
for live use. This module does not contact HubSpot or Microsoft.
"""

from __future__ import annotations

import logging
import os

log = logging.getLogger("watson.credentials")

SERVICE = "watson-sales-command-centre"
HUBSPOT_TOKEN = "hubspot_private_app_token"
_MEMORY: dict[str, str] = {}


class CredentialStoreError(Exception):
    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


def backend_name() -> str:
    forced = os.environ.get("WATSON_CREDENTIAL_BACKEND", "").strip().lower()
    if forced == "memory":
        return "memory"
    if forced == "file":
        return "unavailable"
    if _keyring_available():
        return "os"
    return "unavailable"


def live_store_available() -> bool:
    return backend_name() in {"os", "memory"}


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
    raise CredentialStoreError(
        "The operating-system credential store is unavailable. The token was not saved, and HubSpot stays disconnected."
    )


def get_secret(name: str) -> str:
    backend = backend_name()
    if backend == "memory":
        return _MEMORY.get(name, "")
    if backend == "os":
        import keyring

        return keyring.get_password(SERVICE, name) or ""
    return ""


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
