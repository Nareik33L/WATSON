"""Bounds for one local inference call."""

from dataclasses import dataclass


@dataclass(frozen=True)
class ProcessingLimits:
    connect_timeout_seconds: float = 0.4
    timeout_seconds: float = 20
    max_input_chars: int = 6000
    max_output_tokens: int = 300


LIMITS = ProcessingLimits()
