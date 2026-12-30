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
        visible.append(_present(action, row, session))
    shortlist = [row for row in visible if not _background_match(row)]
    ai = _maybe_refine_with_model(session, settings, shortlist, synthetic_date)
    actions = ai["actions"][:AI_LIMIT]
    shown = {row["id"] for row in actions}
    remaining = [row for row in shortlist if row["id"] not in shown]
    groups = _groups(actions)
    remaining_note = ""
    if remaining:
        remaining_note = (
            f"{len(remaining)} further recommended action"
            f"{'' if len(remaining) == 1 else 's'} "
            f"{'is' if len(remaining) == 1 else 'are'} on the opportunity detail."
        )
    return {
        **assembled,
        "actions": actions,
        "groups": groups,
        "ai_used": ai["ai_used"],
        "ai_message": ai["ai_message"],
        "ai_state": ai.get("ai_state") or ("ready" if ai["ai_used"] else "unavailable"),
        "candidate_count": len(candidates),
        "remaining_count": len(remaining),
        "remaining_note": remaining_note,
        "control_note": assembled.get("control_note")
        or (
            "Sales OS recommends and organises this work. It does not contact the customer "
            "or change HubSpot or Excel."
        ),
    }


def visible_today_actions(session: Session, assembled: dict) -> list[dict]:
    timeline = read_synthetic_timeline(session)
    synthetic_date = timeline.current_date
    candidates = [_with_identity(row, synthetic_date) for row in assembled.get("actions") or []]
    stored = _sync_recommendations(session, candidates)
    visible = []
    for action in candidates:
        row = stored[action["identity_key"]]
        if not _is_visible(session, row, synthetic_date):
            continue
        visible.append(_present(action, row, session))
    return [row for row in visible if not _background_match(row)]


def actions_for_opportunity(session: Session, assembled: dict, refs: set[str]) -> list[dict]:
    return [row for row in visible_today_actions(session, assembled) if row.get("opportunity_ref") in refs]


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
        if not reason.strip():
            recorded.reason = "Explicitly confirmed by the user. This is not evidenced customer work."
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
        "confirmed": decision == "complete",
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
            edited = row.current_text != row.original_text
            kept = row.current_text
            row.original_text = action["what_to_do"]
            row.current_text = kept if edited else action["what_to_do"]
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


def _present(action: dict, row: Recommendation, session: Session | None = None) -> dict:
    edited = row.current_text != row.original_text
    note = ""
    if session is not None:
        latest = _latest_decision(session, row)
        if latest and latest.decision in {"reject", "complete", "accept", "action"} and latest.circumstances_hash != row.circumstances_hash:
            note = (
                f"This was previously {latest.decision}ed. It is shown again because the stored evidence or circumstances changed."
            )
        elif latest and latest.decision == "defer":
            note = "This deferred action is shown again because the synthetic date reached the reconsideration date."
    interpretation = action.get("interpretation") or ""
    if interpretation and not interpretation.lower().startswith("inference"):
        interpretation = f"Inference: {interpretation}"
    return {
        **action,
        "recommendation_id": row.id,
        "what_to_do": row.current_text or action["what_to_do"],
        "original_text": row.original_text,
        "edited": edited,
        "status": row.status,
        "facts": action.get("facts") or action["why_now"],
        "interpretation": interpretation,
        "reconsideration_note": note,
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
    short = actions[:AI_LIMIT]
    fallback = {
        "actions": short,
        "ai_used": False,
        "ai_state": "unavailable",
        "ai_message": "No local model ran. The short prioritised list is shown from stored evidence.",
    }
    if not actions:
        return fallback
    current = status_for(session, settings)
    if current.get("state") != "ready":
        message = current.get("message") or fallback["ai_message"]
        state = current.get("state") or "unavailable"
        if state == "timeout":
            ai_state = "timeout"
        elif state == "busy":
            ai_state = "busy"
        else:
            ai_state = "unavailable"
        return {
            **fallback,
            "ai_state": ai_state,
            "ai_message": f"{message} The short prioritised list is shown from stored evidence.",
        }
    model = selected_model(session, settings)
    provider = current.get("provider") or ""
    digest = _evidence_digest(actions, synthetic_date)
    from watson.services.ai.inference import cached_inference, start_inference
    from watson.services.ai.runtime_config import selected_provider

    provider = provider or selected_provider(settings)
    cached = cached_inference(
        session,
        organisation_id=SYNTHETIC_ORG_ID,
        task_key="today_refine",
        digest=digest,
        provider=provider,
        model=model,
    )
    if cached is not None:
        if cached.status == "ready":
            stored = _stored_actions(cached.result_json)
            refined = _apply_stored_choice(actions, stored)
            if refined:
                return {
                    "actions": refined,
                    "ai_used": True,
                    "ai_state": "ready",
                    "ai_message": cached.message
                    or f"Local model {model} refined this list. Facts stay tied to stored evidence. Nothing left this machine.",
                }
        if cached.status == "timeout":
            return {
                **fallback,
                "ai_state": "timeout",
                "ai_message": (
                    (cached.message or "The local model timed out.")
                    + " The short prioritised list is shown from stored evidence."
                ),
            }
        return {
            **fallback,
            "ai_state": "invalid",
            "ai_message": (
                (cached.message or "The local model did not return a usable Today list.")
                + " The short prioritised list is shown from stored evidence."
            ),
        }
    prompt = _prompt(actions, synthetic_date)

    def validate(raw: str) -> dict:
        parsed = _json_object(raw)
        refined = _apply_model_choice(actions, parsed)
        if not refined:
            raise ValueError("unusable today list")
        return {"actions": [_cache_row(row) for row in refined]}

    state = start_inference(
        settings,
        organisation_id=SYNTHETIC_ORG_ID,
        task_key="today_refine",
        digest=digest,
        prompt=prompt,
        data_origin=SYNTHETIC_DATA_ORIGIN,
        validate=validate,
    )
    if state == "busy":
        return {
            **fallback,
            "ai_state": "busy",
            "ai_message": "Local AI is busy with another request. The short prioritised list is shown from stored evidence.",
        }
    return {
        **fallback,
        "ai_state": "processing",
        "ai_message": "Local AI is interpreting the latest evidence. The short prioritised list is shown from stored evidence.",
    }


def retry_today_inference(session: Session, settings: Settings) -> dict:
    """Clear a stored timeout or invalid result so the next Today read can try once more."""
    from watson.services.ai.inference import clear_cached_inference
    from watson.services.ai.runtime_config import selected_provider
    from watson.services.synthetic_dashboard import synthetic_shell, synthetic_today
    from watson.services.synthetic_monitor import run_synthetic_monitoring
    from watson.services.synthetic_today_actions import assemble_today_actions

    shell = synthetic_shell(session)
    if shell.get("loaded"):
        run_synthetic_monitoring(session)
        assembled = assemble_today_actions(session)
        actions = visible_today_actions(session, assembled)
        if actions:
            timeline = read_synthetic_timeline(session)
            digest = _evidence_digest(actions, timeline.current_date)
            clear_cached_inference(
                session,
                organisation_id=SYNTHETIC_ORG_ID,
                task_key="today_refine",
                digest=digest,
                provider=selected_provider(settings),
                model=selected_model(session, settings),
            )
    return synthetic_today(session, settings)


def _evidence_digest(actions: list[dict], synthetic_date: date) -> str:
    from watson.services.ai.inference import evidence_hash

    pack = []
    for row in actions:
        pack.append(
            {
                "id": row["id"],
                "group": row["group"],
                "what_to_do": row["what_to_do"],
                "why_now": row.get("why_now") or "",
                "evidence": row.get("evidence") or "",
                "evidence_ids": row.get("evidence_ids") or "",
                "next_step": row.get("next_step") or "",
                "edited": bool(row.get("edited")),
                "circumstances_hash": row.get("circumstances_hash") or "",
            }
        )
    return evidence_hash({"date": synthetic_date.isoformat(), "actions": pack})


def _cache_row(row: dict) -> dict:
    return {
        "id": row["id"],
        "what_to_do": row["what_to_do"],
        "why_now": row["why_now"],
        "next_step": row["next_step"],
        "interpretation": row.get("interpretation") or "",
    }


def _stored_actions(raw: str) -> list[dict]:
    try:
        payload = json.loads(raw or "{}")
    except json.JSONDecodeError:
        return []
    actions = payload.get("actions") if isinstance(payload, dict) else None
    return actions if isinstance(actions, list) else []


def _apply_stored_choice(actions: list[dict], stored: list[dict]) -> list[dict]:
    by_id = {row["id"]: row for row in actions}
    refined = []
    seen = set()
    for item in stored:
        if not isinstance(item, dict):
            continue
        action_id = str(item.get("id") or "")
        if action_id not in by_id or action_id in seen:
            continue
        base = dict(by_id[action_id])
        rewritten = _validated_rewrite(base, item, actions)
        if not base.get("edited"):
            base["what_to_do"] = rewritten["what_to_do"]
            base["why_now"] = rewritten["why_now"]
            base["next_step"] = rewritten["next_step"]
        base["interpretation"] = rewritten["interpretation"] or base.get("interpretation") or ""
        base["ai_rewritten"] = (not base.get("edited")) and (
            base["what_to_do"] != by_id[action_id]["what_to_do"] or bool(rewritten["interpretation"])
        )
        refined.append(base)
        seen.add(action_id)
        if len(refined) >= AI_LIMIT:
            break
    return refined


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
                "why_now": _clip(row.get("why_now") or "", 110),
                "facts": _clip(row.get("facts") or "", 110),
                "interpretation": _clip(row.get("interpretation") or "", 90),
                "evidence": _clip(row.get("evidence") or "", 90),
                "evidence_ids": row.get("evidence_ids") or "",
                "next_step": _clip(row.get("next_step") or "", 90),
                "finding_kinds": row.get("finding_kinds") or [],
            }
        )
    return (
        "You refine a sales to-do list. Use only the supplied actions and evidence. "
        "Do not invent an email, call, meeting, commitment, or customer intention. "
        "Distinguish facts from inference. An implied follow-up is not an explicit commitment. "
        "A booked meeting, internal note, or Excel edit is not customer engagement. "
        "Do not add an action id that is not in the list. "
        "Return JSON only: {\"actions\":[{\"id\":\"...\",\"what_to_do\":\"...\",\"why_now\":\"...\",\"next_step\":\"...\",\"interpretation\":\"...\"}]}. "
        f"Synthetic date: {synthetic_date.isoformat()}. "
        f"Choose at most {AI_LIMIT} actions, most urgent first. "
        "Keep overdue commitments. Drop routine background items. "
        "interpretation must be labelled as inference and must not add new facts.\n"
        + json.dumps(pack, ensure_ascii=True, separators=(",", ":"))
    )


def _clip(text: str, limit: int) -> str:
    value = " ".join(str(text).split())
    if len(value) <= limit:
        return value
    return value[: limit - 1].rstrip() + "…"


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
        rewritten = _validated_rewrite(base, item, actions, allowed_tokens)
        if not rewritten["interpretation"]:
            rewritten["interpretation"] = base.get("interpretation") or ""
        base.update(rewritten)
        base["ai_rewritten"] = rewritten["what_to_do"] != by_id[action_id]["what_to_do"] or bool(item.get("interpretation"))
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


def _validated_rewrite(base: dict, item: dict, actions: list[dict], allowed_tokens: set[str] | None = None) -> dict:
    rewritten = {
        "what_to_do": str(item.get("what_to_do") or base["what_to_do"]).strip() or base["what_to_do"],
        "why_now": str(item.get("why_now") or base["why_now"]).strip() or base["why_now"],
        "next_step": str(item.get("next_step") or base["next_step"]).strip() or base["next_step"],
        "interpretation": str(item.get("interpretation") or "").strip(),
    }
    tokens = allowed_tokens
    if tokens is None:
        tokens = set()
        for row in actions:
            tokens.update(_EVIDENCE_TOKEN.findall(" ".join([row.get("evidence") or "", row.get("evidence_ids") or "", row.get("why_now") or ""])))
    blob = " ".join(rewritten.values())
    invented = [token for token in _EVIDENCE_TOKEN.findall(blob) if token not in tokens]
    if invented:
        return {
            "what_to_do": base["what_to_do"],
            "why_now": base["why_now"],
            "next_step": base["next_step"],
            "interpretation": "",
        }
    for field in ("what_to_do", "why_now", "next_step", "interpretation"):
        if "…" in rewritten[field] or "..." in rewritten[field]:
            rewritten[field] = base[field] if field != "interpretation" else ""
    for field in ("what_to_do", "why_now", "next_step"):
        if rewritten[field] != base[field] and any(
            rewritten[field] == (row.get(field) or "") and row["id"] != base["id"] for row in actions
        ):
            rewritten[field] = base[field]
        if field != "what_to_do" and rewritten[field] != base[field] and not _shares_action_terms(base, rewritten[field]):
            rewritten[field] = base[field]
    return rewritten


def _shares_action_terms(base: dict, text: str) -> bool:
    source = " ".join(
        [
            base.get("what_to_do") or "",
            base.get("why_now") or "",
            base.get("next_step") or "",
            base.get("customer_name") or "",
            base.get("opportunity_name") or "",
            base.get("evidence") or "",
        ]
    ).lower()
    words = [word for word in re.findall(r"[a-z0-9]{4,}", text.lower()) if word not in {"this", "that", "with", "from", "have", "been"}]
    if not words:
        return False
    return any(word in source for word in words)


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
