"""Production and development controls for local AI.

Production approval is independent of development configuration. A development
setting cannot approve a runtime for production, open live gates, or enable
cloud inference.
"""

from __future__ import annotations

from watson.config import Settings
from watson.services.ai.provider import LocalModelError
from watson.services.ai.runtime_config import selected_provider

LOCAL_PROVIDERS = frozenset({"ollama", "omlx", "openai_compatible", "docker_model_runner"})
CLOUD_PROVIDERS = frozenset(
    {
        "openai",
        "anthropic",
        "azure",
        "azure_openai",
        "google",
        "gemini",
        "bedrock",
        "cloud",
        "groq",
        "mistral",
        "together",
    }
)


def deployment_mode(settings: Settings) -> str:
    mode = (settings.ai_deployment or "development").strip().lower() or "development"
    if mode not in {"development", "production"}:
        return "invalid"
    return mode


def _names(values: tuple[str, ...] | list[str] | None) -> set[str]:
    return {item.strip().lower() for item in (values or ()) if str(item).strip()}


def model_allowed(selected: str, allowed: set[str]) -> bool:
    wanted = selected.strip().lower()
    if not wanted:
        return False
    for name in allowed:
        if wanted == name or wanted.startswith(name + ":") or name.startswith(wanted + ":"):
            return True
    return False


def runtime_refusal(settings: Settings, provider: str | None = None, model: str = "") -> LocalModelError | None:
    name = (provider or selected_provider(settings)).strip().lower()
    if name in CLOUD_PROVIDERS or name not in LOCAL_PROVIDERS:
        return LocalModelError(
            "refused",
            f"Unknown local AI provider {name}. Cloud AI APIs are not used, and there is no fallback.",
        )
    mode = deployment_mode(settings)
    if mode == "invalid":
        return LocalModelError(
            "refused",
            "Local AI deployment must be development or production. The selected runtime was not used.",
        )
    if mode == "production":
        approved_providers = _names(settings.ai_approved_providers)
        approved_models = _names(settings.ai_approved_models)
        if not approved_providers:
            return LocalModelError(
                "refused",
                "Production local AI is not approved on this machine. Development settings do not grant production approval.",
            )
        if name not in approved_providers:
            return LocalModelError(
                "refused",
                f"{name} is not an approved production runtime. The selected provider was not switched.",
            )
        if model and not approved_models:
            return LocalModelError(
                "refused",
                "Production local AI requires an approved model list. Development models are not used.",
            )
        if model and not model_allowed(model, approved_models):
            return LocalModelError(
                "refused",
                f"{model} is not an approved production model. Development settings do not approve it.",
            )
        return None
    development_providers = _names(settings.ai_development_providers)
    if development_providers and name not in development_providers and name not in LOCAL_PROVIDERS:
        return LocalModelError("refused", f"{name} is not allowed for synthetic development.")
    development_models = _names(settings.ai_development_models)
    approved_models = _names(settings.ai_approved_models)
    if model and development_models and not model_allowed(model, development_models | approved_models):
        return LocalModelError(
            "refused",
            f"{model} is not allowed for synthetic development. Production approval is unchanged.",
        )
    return None


def live_inference_refusal() -> LocalModelError:
    return LocalModelError(
        "refused",
        "Live customer data is not sent to a local model. Existing live security gates stay in force.",
    )
