"""Run one local task through the provider interface: limits, prompt, model, structured output."""

import json
import re

from sqlalchemy.orm import Session

from watson.config import Settings
from watson.dal.queries import get_setting
from watson.db.models import Setting
from watson.services.ai import prompts
from watson.services.ai.limits import limits_for
from watson.services.ai.outputs import read_deal_assessment, read_portfolio_note
from watson.services.ai.provider import LocalModelError, get_provider, model_is_installed
from watson.services.audit import new_id
from watson.services.recommendations import decision_history
from watson.tenant import LIVE_ORG_ID

_MODEL_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$")


def current_limits(settings: Settings, model: str = ""):
    return limits_for(settings.ai_provider, model or settings.ollama_model)


def status_for(session: Session, settings: Settings) -> dict:
    model = selected_model(session, settings)
    limits = current_limits(settings, model)
    base = {
        "provider": (settings.ai_provider or "ollama").strip().lower() or "ollama",
        "model": model,
        "base_url": settings.ollama_url,
        "installed": [],
        "result": None,
        "decision_history": decision_history(session, LIVE_ORG_ID),
        "limits": {
            "max_input_chars": limits.max_input_chars,
            "max_output_tokens": limits.max_output_tokens,
            "timeout_seconds": limits.timeout_seconds,
        },
    }
    try:
        provider = get_provider(settings, limits)
        installed = provider.list_models()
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
    from watson.tenant import current_organisation_id

    stored = get_setting(session, current_organisation_id(), "ollama_model", "").strip()
    return stored or settings.ollama_model


def save_model(session: Session, organisation_id: str, settings: Settings, model: str) -> str:
    cleaned = model.strip()
    if cleaned and not _MODEL_NAME.match(cleaned):
        from watson.errors import AppError

        raise AppError(422, "Choose a model that is already installed. This does not download it.")
    if cleaned:
        seen = status_for(session, settings)
        if seen["state"] != "not_running" and not model_is_installed(cleaned, seen["installed"]):
            from watson.errors import AppError

            raise AppError(422, "That model is not installed on this machine. Nothing was downloaded.")
    from sqlalchemy import select

    row = session.scalars(
        select(Setting).where(Setting.organisation_id == organisation_id, Setting.key == "ollama_model")
    ).first()
    if row is None:
        session.add(
            Setting(
                id=new_id("set"),
                organisation_id=organisation_id,
                key="ollama_model",
                value=cleaned,
            )
        )
    else:
        row.value = cleaned
    session.flush()
    return cleaned


def _run(settings: Settings, current: dict, prompt: str, reader) -> dict:
    limits = current_limits(settings, current.get("model") or "")
    if len(prompt) > limits.max_input_chars:
        current["state"] = "error"
        current["message"] = (
            f"This request is {len(prompt)} characters. The limit is {limits.max_input_chars}. "
            "It was not sent to the model."
        )
        return current
    try:
        provider = get_provider(settings, limits)
        raw = provider.complete(current["model"], prompt)
        parsed = _json_object(raw)
        current["result"] = reader(parsed)
    except LocalModelError as exc:
        current["state"] = exc.state
        current["message"] = exc.message
        current["installed"] = exc.installed or current["installed"]
        return current
    except (json.JSONDecodeError, ValueError, TypeError):
        current["state"] = "error"
        current["message"] = "The local model replied, but the reply was not the JSON this screen expects. No figure was changed."
        return current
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
