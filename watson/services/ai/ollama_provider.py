"""Ollama adapter for the local AI provider interface. This does not download a model."""

from watson.services.ai.limits import ProcessingLimits
from watson.services.ai.ollama import OllamaClient, assert_local


class OllamaProvider:
    name = "ollama"

    def __init__(self, base_url: str, limits: ProcessingLimits, name: str = "ollama"):
        self.name = name
        self.base_url = base_url.rstrip("/")
        self.limits = limits
        assert_local(self.base_url)

    def list_models(self) -> list[str]:
        return OllamaClient(self.base_url, "", self.limits).installed_models()

    def complete(self, model: str, prompt: str) -> str:
        return OllamaClient(self.base_url, model, self.limits).complete(prompt)
