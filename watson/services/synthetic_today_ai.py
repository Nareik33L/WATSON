"""Local-AI refinement and decision learning for the synthetic Today list.

Deterministic monitoring and the Today assembler remain the source of facts.
A local model may shorten, reorder, and reword those actions. It cannot invent
evidence, contact a customer, or change HubSpot or Excel. If no local model is
available, the deterministic list still appears.
"""

from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from watson.config import Settings
from watson.db.models import Recommendation, RecommendationDecision
from watson.errors import AppError
from watson.services.ai.pipeline import selected_model, status_for
from watson.services.ai.provider import LocalModelError, get_provider
from watson.services.recommendations import (
    circumstances_hash,
    identity_key,
    record_decision,
    record_recommendation,
)
from watson.services.synthetic import read_synthetic_timeline
from watson.tenant import SYNTHETIC_DATA_ORIGIN, SYNTHETIC_ORG_ID

TODAY_KIND = "today_action"
SUPPRESSING = frozenset({"accept", "action", "reject", "complete"})
DECISIONS = frozenset({"accept", "action", "reject", "edit", "defer", "complete"})
AI_LIMIT = 8
_EVIDENCE_TOKEN = re.compile(r"\b(?:syn_[a-z0-9_]+|mon_[a-z0-9]+|sch_[a-z0-9]+)\b")


def refine_today_list(session: Session, settings: Settings, assembled: dict) -> dict:
    timeline = read_synthetic_timeline(session)
    synthetic_date = timeline.current_date
    candidates = [_with_identity(row, synthetic_date) for row in assembled.get("actions") or []]
    stored = _sync_recommendations(session, candidates)
    visible = []
    for action in candidates:
        row = stored[action["identity_key"]]
        if not _is_visible(session, row, synthetic_date):
            continue
        visible.append(_present(action, row))
    shortlist = [row for row in visible if not _background_match(row)]
    ai = _maybe_refine_with_model(session, settings, shortlist, synthetic_date)
    actions = ai["actions"]
    groups = _groups(actions)
    return {
        **assembled,
        "actions": actions,
        "groups": groups,
        "ai_used": ai["ai_used"],
        "ai_message": ai["ai_message"],
        "candidate_count": len(candidates),
        "control_note": assembled.get("control_note")
        or (
            "Sales OS recommends and organises this work. It does not contact the customer "
            "or change HubSpot or Excel."
        ),
    }


def decide_today_action(
    session: Session,
    *,
    recommendation_id: str,
    decision: str,
    reason: str = "",
    edited_text: str = "",
    defer_days: int = 7,
    decided_by: str = "synthetic-reviewer",
) -> dict:
    if decision not in DECISIONS:
        raise AppError(422, "Choose accept, action, reject, edit, defer, or complete.")
    row = session.get(Recommendation, recommendation_id)
    if row is None or row.organisation_id != SYNTHETIC_ORG_ID or row.kind != TODAY_KIND:
        raise AppError(404, "That synthetic Today action was not found.")
    if row.data_origin != SYNTHETIC_DATA_ORIGIN:
        raise AppError(404, "That synthetic Today action was not found.")
    if decision == "edit" and not edited_text.strip():
        raise AppError(422, "Edit the recommended action before saving.")
    recorded = record_decision(
        session,
        row,
        decision=decision,
        reason=reason,
        edited_text=edited_text,
        decided_by=decided_by,
    )
    if decision == "complete":
        row.status = "completed"
    if decision == "defer":
        timeline = read_synthetic_timeline(session)
        days = defer_days if defer_days > 0 else 7
        recorded.reconsider_after = datetime.combine(
            timeline.current_date + timedelta(days=days),
            datetime.min.time(),
            tzinfo=timezone.utc,
        )
        row.status = "deferred"
    session.flush()
    return {
        "id": row.id,
        "status": row.status,
        "decision": decision,
        "original_text": row.original_text,
        "current_text": row.current_text,
        "organisation_id": SYNTHETIC_ORG_ID,
        "data_origin": SYNTHETIC_DATA_ORIGIN,
        "note": (
            "This decision is stored locally. It does not mean the customer was contacted "
            "or that HubSpot or Excel was changed."
        ),
    }


def _with_identity(action: dict, synthetic_date: date) -> dict:
    evidence_ids = [item for item in (action.get("evidence_ids") or "").split(",") if item]
    circumstances = {
        "issue": action.get("issue") or action["id"].split(":", 1)[0],
        "group": action["group"],
        "kinds": ",".join(action.get("finding_kinds") or []),
        "due_date": action.get("due_date") or "",
        "evidence": ",".join(sorted(evidence_ids)),
        "why": action.get("why_now") or "",
    }
    key = identity_key(
        SYNTHETIC_ORG_ID,
        action["opportunity_ref"],
        circumstances["issue"],
        circumstances["kinds"] or circumstances["issue"],
        evidence_ids,
    )
    return {
        **action,
        "identity_key": key,
        "circumstances": circumstances,
        "circumstances_hash": circumstances_hash(circumstances),
        "synthetic_date": synthetic_date.isoformat(),
    }


def _sync_recommendations(session: Session, candidates: list[dict]) -> dict[str, Recommendation]:
    existing = {
        row.identity_key: row
        for row in session.scalars(
            select(Recommendation).where(
                Recommendation.organisation_id == SYNTHETIC_ORG_ID,
                Recommendation.kind == TODAY_KIND,
            )
        )
    }
    seen = set()
    stored = {}
    now = datetime.now(timezone.utc)
    for action in candidates:
        key = action["identity_key"]
        seen.add(key)
        row = existing.get(key)
        if row is None:
            row = record_recommendation(
                session,
                organisation_id=SYNTHETIC_ORG_ID,
                opportunity_ref=action["opportunity_ref"],
                customer_ref=action["customer_name"],
                action_key=action.get("issue") or action["id"].split(":", 1)[0],
                basis_key=",".join(action.get("finding_kinds") or []) or action["id"],
                evidence_ids=[item for item in (action.get("evidence_ids") or "").split(",") if item],
                circumstances=action["circumstances"],
                text=action["what_to_do"],
                kind=TODAY_KIND,
                data_origin=SYNTHETIC_DATA_ORIGIN,
            )
        elif row.circumstances_hash != action["circumstances_hash"]:
            row.original_text = action["what_to_do"]
            row.current_text = action["what_to_do"]
            row.circumstances = "|".join(f"{name}={action['circumstances'][name]}" for name in sorted(action["circumstances"]))
            row.circumstances_hash = action["circumstances_hash"]
            row.evidence_ids = action.get("evidence_ids") or ""
            row.status = "open"
            row.updated_at = now
        elif row.status == "superseded":
            row.status = "open"
            row.updated_at = now
        stored[key] = row
    for key, row in existing.items():
        if key not in seen and row.status not in {"superseded", "completed"}:
            row.status = "superseded"
            row.updated_at = now
    session.flush()
    return stored


def _is_visible(session: Session, row: Recommendation, synthetic_date: date) -> bool:
    if row.status in {"superseded", "completed"}:
        latest = _latest_decision(session, row)
        if row.status == "completed" and latest and latest.circumstances_hash == row.circumstances_hash:
            return False
        if row.status == "superseded":
            return False
    latest = _latest_decision(session, row)
    if latest is None:
        return row.status == "open"
    if latest.decision == "edit":
        return True
    if latest.decision == "defer":
        if latest.reconsider_after is None:
            return False
        return synthetic_date >= latest.reconsider_after.date()
    if latest.decision in SUPPRESSING and latest.circumstances_hash == row.circumstances_hash:
        return False
    return True


def _present(action: dict, row: Recommendation) -> dict:
    edited = row.current_text != row.original_text
    return {
        **action,
        "recommendation_id": row.id,
        "what_to_do": row.current_text or action["what_to_do"],
        "original_text": row.original_text,
        "edited": edited,
        "status": row.status,
        "facts": action["why_now"],
        "interpretation": "",
        "ai_rewritten": False,
    }


def _background_match(action: dict) -> bool:
    if action.get("issue") != "match" and not str(action.get("id", "")).startswith("match:"):
        return False
    text = action.get("what_to_do") or ""
    return (
        "should be matched to a HubSpot deal" in text
        or "Excel row should exist" in text
    )


def _maybe_refine_with_model(session: Session, settings: Settings, actions: list[dict], synthetic_date: date) -> dict:
    fallback = {
        "actions": actions,
        "ai_used": False,
        "ai_message": "No local model ran. Deterministic actions are shown from stored evidence.",
    }
    if not actions:
        return fallback
    current = status_for(session, settings)
    if current.get("state") != "ready":
        message = current.get("message") or fallback["ai_message"]
        return {**fallback, "ai_message": f"{message} Deterministic actions are shown from stored evidence."}
    model = selected_model(session, settings)
    prompt = _prompt(actions, synthetic_date)
    try:
        provider = get_provider(settings)
        raw = provider.complete(model, prompt)
        parsed = _json_object(raw)
        refined = _apply_model_choice(actions, parsed)
    except (LocalModelError, json.JSONDecodeError, ValueError, TypeError, KeyError):
        return {
            **fallback,
            "ai_message": "The local model did not return a usable Today list. Deterministic actions are shown from stored evidence.",
        }
    if not refined:
        return fallback
    return {
        "actions": refined,
        "ai_used": True,
        "ai_message": f"Local model {model} refined this list. Facts stay tied to stored evidence. Nothing left this machine.",
    }


def _prompt(actions: list[dict], synthetic_date: date) -> str:
    pack = []
    for row in actions:
        pack.append(
            {
                "id": row["id"],
                "group": row["group"],
                "what_to_do": row["what_to_do"],
                "customer_name": row["customer_name"],
                "opportunity_name": row["opportunity_name"],
                "why_now": row["why_now"],
                "evidence": row["evidence"],
                "evidence_ids": row["evidence_ids"],
                "next_step": row["next_step"],
                "finding_kinds": row.get("finding_kinds") or [],
            }
        )
    return (
        "You refine a sales to-do list. Use only the supplied actions and evidence. "
        "Do not invent an email, call, meeting, commitment, or spreadsheet value. "
        "Do not add an action id that is not in the list. "
        "Return JSON only: {\"actions\":[{\"id\":\"...\",\"what_to_do\":\"...\",\"why_now\":\"...\",\"next_step\":\"...\",\"interpretation\":\"...\"}]}. "
        f"Synthetic date: {synthetic_date.isoformat()}. "
        f"Choose at most {AI_LIMIT} actions, most urgent first. "
        "Keep overdue commitments. Drop routine background items. "
        "interpretation must be labelled as inference and must not add new facts.\n"
        + json.dumps(pack, ensure_ascii=True)
    )


def _apply_model_choice(actions: list[dict], parsed: dict) -> list[dict]:
    by_id = {row["id"]: row for row in actions}
    chosen = parsed.get("actions")
    if not isinstance(chosen, list) or not chosen:
        raise ValueError("missing actions")
    refined = []
    seen = set()
    allowed_tokens = set()
    for row in actions:
        allowed_tokens.update(_EVIDENCE_TOKEN.findall(" ".join([row.get("evidence") or "", row.get("evidence_ids") or "", row.get("why_now") or ""])))
    for item in chosen:
        if not isinstance(item, dict):
            continue
        action_id = str(item.get("id") or "")
        if action_id not in by_id or action_id in seen:
            continue
        base = dict(by_id[action_id])
        rewritten = {
            "what_to_do": str(item.get("what_to_do") or base["what_to_do"]).strip() or base["what_to_do"],
            "why_now": str(item.get("why_now") or base["why_now"]).strip() or base["why_now"],
            "next_step": str(item.get("next_step") or base["next_step"]).strip() or base["next_step"],
            "interpretation": str(item.get("interpretation") or "").strip(),
        }
        blob = " ".join(rewritten.values())
        invented = [token for token in _EVIDENCE_TOKEN.findall(blob) if token not in allowed_tokens]
        if invented:
            rewritten = {
                "what_to_do": base["what_to_do"],
                "why_now": base["why_now"],
                "next_step": base["next_step"],
                "interpretation": "",
            }
        base.update(rewritten)
        base["ai_rewritten"] = rewritten["what_to_do"] != by_id[action_id]["what_to_do"] or bool(rewritten["interpretation"])
        refined.append(base)
        seen.add(action_id)
        if len(refined) >= AI_LIMIT:
            break
    return refined


def _groups(actions: list[dict]) -> list[dict]:
    groups = []
    for group_id, label in (("overdue", "Overdue"), ("do_today", "Do today"), ("needs_decision", "Needs a decision")):
        items = [row for row in actions if row["group"] == group_id]
        if items:
            groups.append({"id": group_id, "label": label, "items": items})
    return groups


def _latest_decision(session: Session, row: Recommendation) -> RecommendationDecision | None:
    return session.scalars(
        select(RecommendationDecision)
        .where(
            RecommendationDecision.organisation_id == SYNTHETIC_ORG_ID,
            RecommendationDecision.recommendation_id == row.id,
        )
        .order_by(RecommendationDecision.decided_at.desc())
    ).first()


def _json_object(raw: str) -> dict:
    text = raw.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[-1]
        text = text.rsplit("```", 1)[0]
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end < start:
        raise ValueError("no json")
    parsed = json.loads(text[start : end + 1])
    if not isinstance(parsed, dict):
        raise ValueError("not object")
    return parsed
