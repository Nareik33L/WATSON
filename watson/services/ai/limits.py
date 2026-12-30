"""Configurable, capability-aware bounds for one local inference call.

The Phase 1 figures are defaults only. They are not product policy.
"""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class ProcessingLimits:
    connect_timeout_seconds: float = 2.0
    timeout_seconds: float = 120
    max_input_chars: int = 120000
    max_output_tokens: int = 8192


def limits_for(provider: str = "ollama", model: str = "", capability: dict | None = None) -> ProcessingLimits:
    capability = capability or {}
    timeout = _float_env("WATSON_AI_TIMEOUT_SECONDS", 120)
    list_timeout = _float_env("WATSON_AI_LIST_TIMEOUT_SECONDS", 2.0)
    max_input = _int_env("WATSON_AI_MAX_INPUT_CHARS", 0)
    max_output = _int_env("WATSON_AI_MAX_OUTPUT_TOKENS", 0)
    reported_input = _positive(capability.get("max_input_chars"))
    reported_output = _positive(capability.get("max_output_tokens"))
    if max_input <= 0:
        max_input = reported_input or 120000
    if max_output <= 0:
        max_output = reported_output or 8192
    if list_timeout <= 0:
        list_timeout = 2.0
    return ProcessingLimits(
        connect_timeout_seconds=list_timeout,
        timeout_seconds=timeout,
        max_input_chars=max_input,
        max_output_tokens=max_output,
    )


def _int_env(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _float_env(name: str, default: float) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _positive(value) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return 0
    return number if number > 0 else 0


LIMITS = limits_for()
