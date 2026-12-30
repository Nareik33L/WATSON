"""Machine-local AI runtime selection.

Provider, loopback URL, and model live beside the database, not in Helios
sales settings. Legacy Helios ollama_model is read only when no runtime file
exists yet.
"""

from __future__ import annotations

import json
from pathlib import Path

from sqlalchemy.orm import Session

from watson.config import Settings
from watson.dal.queries import get_setting

DEFAULT_URLS = {
    "ollama": "http://127.0.0.1:11434",
    "docker_model_runner": "http://127.0.0.1:12434",
    "omlx": "http://127.0.0.1:8000/v1",
    "openai_compatible": "http://127.0.0.1:8000/v1",
}
OLLAMA_DEFAULT = "http://127.0.0.1:11434"


def runtime_path(settings: Settings) -> Path:
    return Path(settings.database_path).resolve().parent / "ai-runtime.json"


def load_runtime(settings: Settings) -> dict:
    path = runtime_path(settings)
    if not path.is_file():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(payload, dict):
        return {}
    return {
        "provider": str(payload.get("provider") or "").strip().lower(),
        "base_url": str(payload.get("base_url") or "").strip(),
        "model": str(payload.get("model") or "").strip(),
    }


def save_runtime(settings: Settings, *, provider: str | None = None, base_url: str | None = None, model: str | None = None) -> dict:
    current = load_runtime(settings)
    if provider is not None:
        current["provider"] = provider.strip().lower()
    if base_url is not None:
        current["base_url"] = base_url.strip()
    if model is not None:
        current["model"] = model.strip()
    path = runtime_path(settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(current, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return current


def selected_provider(settings: Settings) -> str:
    stored = load_runtime(settings).get("provider") or ""
    return stored or (settings.ai_provider or "ollama").strip().lower() or "ollama"


def selected_base_url(settings: Settings) -> str:
    stored = load_runtime(settings).get("base_url") or ""
    if stored:
        return stored
    if settings.ai_base_url:
        return settings.ai_base_url
    provider = selected_provider(settings)
    configured = (settings.ollama_url or "").strip()
    if configured and configured.rstrip("/") != OLLAMA_DEFAULT:
        return configured
    if provider == "ollama":
        return configured or DEFAULT_URLS["ollama"]
    return DEFAULT_URLS.get(provider, configured or OLLAMA_DEFAULT)


def selected_model_name(session: Session | None, settings: Settings) -> str:
    stored = load_runtime(settings).get("model") or ""
    if stored:
        return stored
    configured = (settings.ai_model or settings.ollama_model or "").strip()
    if configured:
        return configured
    if session is None:
        return ""
    from watson.tenant import DEMO_ORG_ID

    return get_setting(session, DEMO_ORG_ID, "ollama_model", "").strip()
