"""Run one local task through the provider interface: limits, prompt, model, structured output."""

import json
import re
import time

from sqlalchemy.orm import Session

from watson.config import Settings
from watson.services.ai import prompts
from watson.services.ai.approval import runtime_refusal
from watson.services.ai.limits import limits_for
from watson.services.ai.outputs import read_deal_assessment, read_portfolio_note
from watson.services.ai.provider import LocalModelError, get_provider, model_is_installed
from watson.services.ai.runtime_config import save_runtime, selected_base_url, selected_model_name, selected_provider
from watson.services.recommendations import decision_history
from watson.tenant import LIVE_ORG_ID

_MODEL_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$")
_LIST_TTL_SECONDS = 8.0
_LIST_STALE_SECONDS = 30.0
_list_cache: dict = {"key": None, "names": None, "at": 0.0}


def current_limits(settings: Settings, model: str = ""):
    return limits_for(selected_provider(settings), model or settings.ai_model or settings.ollama_model)


def status_for(session: Session, settings: Settings) -> dict:
    model = selected_model(session, settings)
    limits = current_limits(settings, model)
    provider_name = selected_provider(settings)
    base = {
        "provider": provider_name,
        "model": model,
        "base_url": selected_base_url(settings),
        "deployment": (settings.ai_deployment or "development").strip().lower() or "development",
        "installed": [],
        "result": None,
        "decision_history": decision_history(session, LIVE_ORG_ID),
        "limits": {
            "max_input_chars": limits.max_input_chars,
            "max_output_tokens": limits.max_output_tokens,
            "timeout_seconds": limits.timeout_seconds,
        },
    }
    refusal = runtime_refusal(settings, provider_name, model)
    if refusal is not None:
        return {**base, "state": refusal.state, "message": refusal.message, "installed": []}
    try:
        provider = get_provider(settings, limits)
        installed = _listed_models(provider)
        base["provider"] = provider.name
        base["base_url"] = provider.base_url
    except LocalModelError as exc:
        return {**base, "state": exc.state, "message": exc.message, "installed": exc.installed or []}
    if not installed:
        return {
            **base,
            "state": "model_missing",
            "installed": [],
            "message": (
                f"The local AI provider is running at {base['base_url']}, but it has no models. "
                "This app does not download one. The dashboard is still available."
            ),
        }
    if not model:
        return {
            **base,
            "state": "choose",
            "installed": installed,
            "message": (
                "The local AI provider is running. Choose one of the models already on this machine in Settings. "
                "Nothing will be downloaded."
            ),
        }
    if not model_is_installed(model, installed):
        return {
            **base,
            "state": "model_missing",
            "installed": installed,
            "message": (
                f"{model} is not installed on this machine. "
                "Choose one of the installed models in Settings. Nothing was downloaded."
            ),
        }
    return {
        **base,
        "state": "ready",
        "installed": installed,
        "message": (
            f"Using {model}, already installed on this machine. "
            "Nothing is sent to an external AI service."
        ),
    }


def assess_deal(session: Session, settings: Settings, deal: dict) -> dict:
    current = status_for(session, settings)
    if current["state"] != "ready":
        return current
    if deal.get("stage") in {"Closed Won", "Closed Lost"}:
        current["message"] = "This opportunity is closed. The local model was not asked to score it."
        return current
    packed = dict(deal)
    packed["decision_history"] = current.get("decision_history") or []
    return _run(settings, current, prompts.deal_assessment(packed), read_deal_assessment)


def portfolio_note(session: Session, settings: Settings, deals: list[dict]) -> dict:
    current = status_for(session, settings)
    if current["state"] != "ready":
        return current
    return _run(settings, current, prompts.portfolio_note(deals), read_portfolio_note)


def selected_model(session: Session, settings: Settings) -> str:
    return selected_model_name(session, settings)


def save_model(session: Session, organisation_id: str, settings: Settings, model: str) -> str:
    cleaned = model.strip()
    if cleaned and not _MODEL_NAME.match(cleaned):
        from watson.errors import AppError

        raise AppError(422, "Choose a model that is already installed. This does not download it.")
    refusal = runtime_refusal(settings, selected_provider(settings), cleaned)
    if refusal is not None:
        from watson.errors import AppError

        raise AppError(422, refusal.message)
    if cleaned:
        seen = status_for(session, settings)
        if seen["state"] not in {"not_running", "refused"} and not model_is_installed(cleaned, seen["installed"]):
            from watson.errors import AppError

            raise AppError(422, "That model is not installed on this machine. Nothing was downloaded.")
    save_runtime(
        settings,
        provider=selected_provider(settings),
        base_url=selected_base_url(settings),
        model=cleaned,
    )
    return cleaned


def reset_model_list_cache() -> None:
    _list_cache["key"] = None
    _list_cache["names"] = None
    _list_cache["at"] = 0.0


def _listed_models(provider) -> list[str]:
    key = (provider.name, provider.base_url)
    now = time.monotonic()
    cached_names = _list_cache["names"]
    cached_key = _list_cache["key"]
    cached_at = float(_list_cache["at"] or 0.0)
    if cached_key == key and isinstance(cached_names, list) and now - cached_at < _LIST_TTL_SECONDS:
        return list(cached_names)
    try:
        names = provider.list_models()
    except LocalModelError as exc:
        if (
            exc.state == "timeout"
            and cached_key == key
            and isinstance(cached_names, list)
            and now - cached_at < _LIST_STALE_SECONDS
        ):
            return list(cached_names)
        if exc.state == "not_running" and cached_key == key:
            reset_model_list_cache()
        raise
    _list_cache["key"] = key
    _list_cache["names"] = list(names)
    _list_cache["at"] = now
    return names


def _run(settings: Settings, current: dict, prompt: str, reader) -> dict:
    from watson.services.ai.inference import end_sync_generation, try_begin_sync_generation

    limits = current_limits(settings, current.get("model") or "")
    if len(prompt) > limits.max_input_chars:
        current["state"] = "error"
        current["message"] = (
            f"This request is {len(prompt)} characters. The limit is {limits.max_input_chars}. "
            "It was not sent to the model."
        )
        return current
    if not try_begin_sync_generation():
        current["state"] = "busy"
        current["message"] = "Local AI is busy with another request. This page did not start a second generation."
        current["result"] = None
        return current
    try:
        provider = get_provider(settings, limits)
        raw = provider.complete(current["model"], prompt)
        parsed = _json_object(raw)
        current["result"] = reader(parsed)
    except LocalModelError as exc:
        current["state"] = "invalid" if exc.state == "error" else exc.state
        current["message"] = exc.message
        current["installed"] = exc.installed or current["installed"]
        return current
    except (json.JSONDecodeError, ValueError, TypeError):
        current["state"] = "invalid"
        current["message"] = "The local model replied, but the reply was not the JSON this screen expects. No figure was changed."
        return current
    finally:
        end_sync_generation()
    current["state"] = "result"
    current["message"] = f"Answer from the local model {current['model']}. It did not leave this machine."
    return current


def _json_object(raw: str) -> dict:
    text = raw.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[-1]
        text = text.rsplit("```", 1)[0]
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end < start:
        raise json.JSONDecodeError("no object", text, 0)
    payload = json.loads(text[start : end + 1])
    if not isinstance(payload, dict):
        raise ValueError("model JSON was not an object")
    return payload
