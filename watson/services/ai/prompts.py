"""Model-independent prompts.

The instructions name the JSON fields. They do not mention a vendor or a model.
"""

from watson.services.ai.outputs import DEAL_ASSESSMENT_FIELDS, PORTFOLIO_NOTE_FIELDS


def deal_assessment(deal: dict) -> str:
    fields = ", ".join(DEAL_ASSESSMENT_FIELDS)
    lines = [
        "You are scoring one fictional sales opportunity for a person sitting at this machine.",
        "Reply with a single JSON object and no other text.",
        f"The object must contain these fields: {fields}.",
        "probability is an integer from 0 to 100.",
        "confidence is one of low, limited, medium, high.",
        "assumption is one sentence about what the score depends on.",
        "summary is one sentence a salesperson can act on.",
        "Do not invent a call, an email, or a meeting that is not in the record.",
        "",
        f"Opportunity: {_clip(deal.get('name'))}",
        f"Customer: {_clip(deal.get('customer_name'))}",
        f"Stage: {_clip(deal.get('stage'))}",
        f"Value GBP: {deal.get('value')}",
        f"Close date: {_clip(deal.get('close_date'))}",
        f"CRM probability: {deal.get('crm_probability')}",
        f"Health: {_clip(deal.get('health'))}",
        f"Momentum: {_clip(deal.get('momentum'))}",
        f"Situation: {_clip(deal.get('situation'))}",
        f"Next step: {_clip(deal.get('next_step'))}",
    ]
    history = deal.get("decision_history") or []
    if history:
        lines.append("Previous decisions:")
        for item in history[:12]:
            lines.append(
                f"- {item.get('decision')}: {_clip(item.get('original_text'))} "
                f"reason={_clip(item.get('reason'))}"
            )
    return "\n".join(lines)


def portfolio_note(deals: list[dict]) -> str:
    fields = ", ".join(PORTFOLIO_NOTE_FIELDS)
    rows = []
    for deal in deals[:5]:
        rows.append(
            "- {name} | {stage} | GBP {value} | CRM {crm}% | {health}".format(
                name=_clip(deal.get("name"), 80),
                stage=_clip(deal.get("stage"), 40),
                value=deal.get("value"),
                crm=deal.get("crm_probability"),
                health=_clip(deal.get("health"), 20),
            )
        )
    body = "\n".join(rows) or "- No open opportunities in this view."
    return "\n".join(
        [
            "You are writing a short note on a fictional sales portfolio.",
            "Reply with a single JSON object and no other text.",
            f"The object must contain these fields: {fields}.",
            "summary is one or two sentences about where attention should go.",
            "caution is one sentence about what this note is not.",
            "The figures below are demo records, not a forecast to book.",
            "",
            body,
        ]
    )


def _clip(value, limit: int = 240) -> str:
    text = "" if value is None else str(value)
    text = " ".join(text.split())
    return text[:limit]
