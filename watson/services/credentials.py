"""Local secret storage.

Live HubSpot tokens go to the operating-system credential store only.
Memory is a test backend and is not a live store. There is no plaintext-file
fallback for live use. This module does not contact HubSpot or Microsoft.
"""

from __future__ import annotations

import logging
import os

log = logging.getLogger("watson.credentials")

SERVICE = "watson-sales-command-centre"
HUBSPOT_TOKEN = "hubspot_private_app_token"
_MEMORY: dict[str, str] = {}
_SIMULATED_OS: dict[str, str] | None = None
_UNSAFE_BACKEND_MARKERS = (
    "plaintext",
    "filekeyring",
    "keyrings.alt",
    "null",
    "fail",
    "chainer",
)


class CredentialStoreError(Exception):
    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


def enable_simulated_os_store() -> None:
    """In-process test double. This is not the real OS credential store."""
    global _SIMULATED_OS
    _SIMULATED_OS = {}


def clear_simulated_os_store() -> None:
    global _SIMULATED_OS
    _SIMULATED_OS = None


def backend_name() -> str:
    if _SIMULATED_OS is not None:
        return "os"
    forced = os.environ.get("WATSON_CREDENTIAL_BACKEND", "").strip().lower()
    if forced == "memory":
        return "memory"
    if forced == "file":
        return "unavailable"
    if _keyring_available():
        return "os"
    return "unavailable"


def live_store_available() -> bool:
    return backend_name() == "os"


def save_secret(name: str, value: str) -> None:
    cleaned = value.strip()
    backend = backend_name()
    if not cleaned:
        delete_secret(name)
        return
    if name == HUBSPOT_TOKEN and backend != "os":
        raise CredentialStoreError(
            "The operating-system credential store is unavailable. The token was not saved, and HubSpot stays disconnected."
        )
    if backend == "memory":
        _MEMORY[name] = cleaned
        return
    if backend == "os":
        if _SIMULATED_OS is not None:
            _SIMULATED_OS[name] = cleaned
            return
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
        if _SIMULATED_OS is not None:
            return _SIMULATED_OS.get(name, "")
        import keyring

        return keyring.get_password(SERVICE, name) or ""
    return ""


def delete_secret(name: str) -> None:
    backend = backend_name()
    if backend == "memory":
        _MEMORY.pop(name, None)
        return
    if backend == "os":
        if _SIMULATED_OS is not None:
            _SIMULATED_OS.pop(name, None)
            return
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
    if _SIMULATED_OS is not None:
        _SIMULATED_OS.clear()


def _keyring_available() -> bool:
    try:
        import keyring
        from keyring.errors import KeyringError
    except ImportError:
        return False
    try:
        backend = keyring.get_keyring()
        if not _os_backend(backend):
            return False
        keyring.get_password(SERVICE, "__watson_probe__")
        return True
    except KeyringError:
        return False
    except Exception:
        return False


def _os_backend(backend) -> bool:
    name = f"{type(backend).__module__}.{type(backend).__name__}".lower()
    if any(marker in name for marker in _UNSAFE_BACKEND_MARKERS):
        nested = getattr(backend, "backends", None)
        if nested:
            return any(_os_backend(item) for item in nested)
        return False
    return True
