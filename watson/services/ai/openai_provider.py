"""OpenAI-compatible adapter for the local AI provider interface."""

from watson.services.ai.limits import ProcessingLimits
from watson.services.ai.ollama import assert_local
from watson.services.ai.openai_compatible import OpenAICompatibleClient, normalise_openai_base


class OpenAICompatibleProvider:
    def __init__(self, base_url: str, limits: ProcessingLimits, api_key: str = "", name: str = "openai_compatible"):
        self.name = name
        self.base_url = normalise_openai_base(base_url)
        self.limits = limits
        self.api_key = api_key
        assert_local(self.base_url)

    def list_models(self) -> list[str]:
        return OpenAICompatibleClient(self.base_url, self.limits, self.api_key).installed_models()

    def complete(self, model: str, prompt: str) -> str:
        return OpenAICompatibleClient(self.base_url, self.limits, self.api_key).complete(model, prompt)
