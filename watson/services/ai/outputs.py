"""Structured output formats. Prompts ask for these fields and nothing else."""

DEAL_ASSESSMENT_FIELDS = ("probability", "confidence", "assumption", "summary")
PORTFOLIO_NOTE_FIELDS = ("summary", "caution")


def read_deal_assessment(payload: dict) -> dict:
    probability = payload.get("probability")
    if isinstance(probability, bool) or not isinstance(probability, (int, float)):
        raise ValueError("probability must be a number from 0 to 100")
    probability = int(probability)
    if not 0 <= probability <= 100:
        raise ValueError("probability must be a number from 0 to 100")
    return {
        "probability": probability,
        "confidence": _text(payload.get("confidence"), 32),
        "assumption": _text(payload.get("assumption"), 500),
        "summary": _text(payload.get("summary"), 500),
    }


def read_portfolio_note(payload: dict) -> dict:
    return {
        "summary": _text(payload.get("summary"), 500),
        "caution": _text(payload.get("caution"), 300),
    }


def _text(value, limit: int) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("a required text field was missing")
    return value.strip()[:limit]
