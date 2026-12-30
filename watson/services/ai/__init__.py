"""Local AI service. Inference stays on this machine, behind a provider interface."""

from watson.services.ai.pipeline import assess_deal, portfolio_note, status_for

__all__ = ["assess_deal", "portfolio_note", "status_for"]
