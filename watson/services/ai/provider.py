"""Local AI provider interface.

Business logic talks to this adapter surface. Ollama, oMLX, and other
loopback-compatible local runtimes sit behind it. Cloud providers are refused.
There is no silent fallback.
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
    from watson.services.ai.approval import runtime_refusal
    from watson.services.ai.runtime_config import selected_base_url, selected_provider

    name = selected_provider(settings)
    refusal = runtime_refusal(settings, name)
    if refusal is not None:
        raise refusal
    base_url = selected_base_url(settings)
    if name in {"ollama", "docker_model_runner"}:
        from watson.services.ai.ollama_provider import OllamaProvider

        return OllamaProvider(base_url, limits, name=name)
    if name in {"omlx", "openai_compatible"}:
        from watson.services.ai.openai_provider import OpenAICompatibleProvider

        return OpenAICompatibleProvider(base_url, limits, api_key=settings.ai_api_key, name=name)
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
