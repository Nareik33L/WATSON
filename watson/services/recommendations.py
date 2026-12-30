"""Application-owned recommendation identity, decisions, and suppression.

Duplicate suppression does not depend on a model conversation.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from watson.db.models import Recommendation, RecommendationDecision
from watson.services.audit import new_id
from watson.services.isolation import assert_data_origin, assert_known_organisation

_SUPPRESSING = frozenset({"accept", "action", "reject"})


def identity_key(
    organisation_id: str,
    opportunity_ref: str,
    action_key: str,
    basis_key: str,
    evidence_ids: list[str],
) -> str:
    evidence = ",".join(sorted(item.strip() for item in evidence_ids if item.strip()))
    return "|".join(
        [
            organisation_id.strip(),
            opportunity_ref.strip(),
            action_key.strip(),
            basis_key.strip(),
            evidence,
        ]
    )


def circumstances_hash(circumstances: dict[str, str]) -> str:
    raw = "|".join(f"{key}={circumstances[key]}" for key in sorted(circumstances))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def record_recommendation(
    session: Session,
    *,
    organisation_id: str,
    opportunity_ref: str,
    customer_ref: str,
    action_key: str,
    basis_key: str,
    evidence_ids: list[str],
    circumstances: dict[str, str],
    text: str,
    kind: str = "recommendation",
    data_origin: str = "live",
) -> Recommendation:
    assert_known_organisation(organisation_id)
    assert_data_origin(organisation_id, data_origin)
    now = datetime.now(timezone.utc)
    key = identity_key(organisation_id, opportunity_ref, action_key, basis_key, evidence_ids)
    digest = circumstances_hash(circumstances)
    row = Recommendation(
        id=new_id("rec"),
        organisation_id=organisation_id,
        opportunity_ref=opportunity_ref,
        customer_ref=customer_ref,
        kind=kind,
        original_text=text,
        current_text=text,
        identity_key=key,
        action_key=action_key,
        basis_key=basis_key,
        evidence_ids=",".join(evidence_ids),
        circumstances=_encode(circumstances),
        circumstances_hash=digest,
        status="open",
        data_origin=data_origin,
        created_at=now,
        updated_at=now,
    )
    session.add(row)
    session.flush()
    return row


def record_decision(
    session: Session,
    recommendation: Recommendation,
    *,
    decision: str,
    reason: str = "",
    edited_text: str = "",
    decided_by: str = "",
    decision_scope: str = "individual",
) -> RecommendationDecision:
    now = datetime.now(timezone.utc)
    if decision == "edit" and edited_text.strip():
        recommendation.current_text = edited_text.strip()
        recommendation.status = "open"
    elif decision in {"accept", "action"}:
        recommendation.status = "accepted" if decision == "accept" else "actioned"
    elif decision == "reject":
        recommendation.status = "rejected"
    elif decision == "defer":
        recommendation.status = "deferred"
    recommendation.updated_at = now
    row = RecommendationDecision(
        id=new_id("rdc"),
        organisation_id=recommendation.organisation_id,
        recommendation_id=recommendation.id,
        identity_key=recommendation.identity_key,
        decision=decision,
        decision_scope=decision_scope if decision_scope in {"individual", "organisational"} else "individual",
        reason=reason.strip(),
        original_text=recommendation.original_text,
        edited_text=edited_text.strip() or recommendation.current_text,
        evidence_ids=recommendation.evidence_ids,
        circumstances=recommendation.circumstances,
        circumstances_hash=recommendation.circumstances_hash,
        decided_by=decided_by,
        decided_at=now,
        local_only=True,
    )
    session.add(row)
    session.flush()
    return row


def is_suppressed(
    session: Session,
    *,
    organisation_id: str,
    opportunity_ref: str,
    action_key: str,
    basis_key: str,
    evidence_ids: list[str],
    circumstances: dict[str, str],
) -> tuple[bool, RecommendationDecision | None]:
    key = identity_key(organisation_id, opportunity_ref, action_key, basis_key, evidence_ids)
    digest = circumstances_hash(circumstances)
    decision = session.scalars(
        select(RecommendationDecision)
        .where(
            RecommendationDecision.organisation_id == organisation_id,
            RecommendationDecision.identity_key == key,
            RecommendationDecision.circumstances_hash == digest,
            RecommendationDecision.decision.in_(tuple(_SUPPRESSING)),
        )
        .order_by(RecommendationDecision.decided_at.desc())
    ).first()
    return (decision is not None), decision


def evaluate_candidate(
    session: Session,
    *,
    organisation_id: str,
    opportunity_ref: str,
    action_key: str,
    basis_key: str,
    evidence_ids: list[str],
    circumstances: dict[str, str],
) -> dict:
    suppressed, previous = is_suppressed(
        session,
        organisation_id=organisation_id,
        opportunity_ref=opportunity_ref,
        action_key=action_key,
        basis_key=basis_key,
        evidence_ids=evidence_ids,
        circumstances=circumstances,
    )
    earlier = None
    key = identity_key(organisation_id, opportunity_ref, action_key, basis_key, evidence_ids)
    stored = session.scalars(
        select(RecommendationDecision)
        .where(
            RecommendationDecision.organisation_id == organisation_id,
            RecommendationDecision.identity_key == key,
        )
        .order_by(RecommendationDecision.decided_at.desc())
    ).first()
    if stored is not None:
        earlier = {
            "id": stored.id,
            "decision": stored.decision,
            "reason": stored.reason,
            "circumstances_hash": stored.circumstances_hash,
            "decided_at": stored.decided_at.isoformat(),
        }
    return {
        "suppressed": suppressed,
        "previous_decision": earlier,
        "recognised_previous": stored is not None,
        "matching_decision_id": previous.id if previous is not None else None,
    }


def visible_recommendations(session: Session, organisation_id: str) -> list[Recommendation]:
    rows = list(
        session.scalars(select(Recommendation).where(Recommendation.organisation_id == organisation_id))
    )
    visible = []
    for row in rows:
        suppressed, _previous = is_suppressed(
            session,
            organisation_id=organisation_id,
            opportunity_ref=row.opportunity_ref,
            action_key=row.action_key,
            basis_key=row.basis_key,
            evidence_ids=[item for item in row.evidence_ids.split(",") if item],
            circumstances=_decode(row.circumstances),
        )
        if not suppressed:
            visible.append(row)
    return visible


def decision_history(session: Session, organisation_id: str) -> list[dict]:
    rows = session.scalars(
        select(RecommendationDecision)
        .where(RecommendationDecision.organisation_id == organisation_id)
        .order_by(RecommendationDecision.decided_at.desc())
    )
    return [
        {
            "id": row.id,
            "recommendation_id": row.recommendation_id,
            "identity_key": row.identity_key,
            "decision": row.decision,
            "decision_scope": row.decision_scope,
            "reason": row.reason,
            "original_text": row.original_text,
            "edited_text": row.edited_text,
            "evidence_ids": row.evidence_ids,
            "circumstances": row.circumstances,
            "circumstances_hash": row.circumstances_hash,
            "decided_by": row.decided_by,
            "decided_at": row.decided_at.isoformat(),
        }
        for row in rows
    ]


def _encode(circumstances: dict[str, str]) -> str:
    return "|".join(f"{key}={circumstances[key]}" for key in sorted(circumstances))


def _decode(raw: str) -> dict[str, str]:
    values: dict[str, str] = {}
    if not raw:
        return values
    for part in raw.split("|"):
        if "=" in part:
            key, value = part.split("=", 1)
            values[key] = value
    return values
