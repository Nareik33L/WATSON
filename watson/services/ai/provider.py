"""Local AI provider interface.

Business logic talks to this adapter surface. Ollama is the initial
implementation only. Cloud providers are refused. There is no silent fallback.
"""

from __future__ import annotations

from typing import Protocol

from watson.config import Settings
from watson.services.ai.limits import LIMITS, ProcessingLimits


class LocalModelError(Exception):
    def __init__(self, state: str, message: str, installed: list[str] | None = None):
        super().__init__(message)
        self.state = state
        self.message = message
        self.installed = installed or []


class LocalAIProvider(Protocol):
    name: str
    base_url: str

    def list_models(self) -> list[str]:
        ...

    def complete(self, model: str, prompt: str) -> str:
        ...


def get_provider(settings: Settings, limits: ProcessingLimits = LIMITS) -> LocalAIProvider:
    name = (settings.ai_provider or "ollama").strip().lower()
    if name == "ollama":
        from watson.services.ai.ollama_provider import OllamaProvider

        return OllamaProvider(settings.ollama_url, limits)
    raise LocalModelError(
        "refused",
        f"Unknown local AI provider {name}. Cloud AI APIs are not used, and there is no fallback.",
    )


def model_is_installed(selected: str, installed: list[str]) -> bool:
    wanted = selected.strip().lower()
    for name in installed:
        candidate = name.lower()
        if candidate == wanted or candidate.startswith(wanted + ":"):
            return True
    return False
