"""Read live HubSpot context. Demo fixture rows stay on the demo organisation."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from watson.db.models import ActivityContext, CustomerContext, OpportunitySnapshot, SourceRef
from watson.services.recommendations import visible_recommendations
from watson.tenant import LIVE_ORG_ID


def live_opportunities(session: Session, organisation_id: str = LIVE_ORG_ID) -> dict:
    rows = list(
        session.scalars(
            select(OpportunitySnapshot)
            .where(OpportunitySnapshot.organisation_id == organisation_id)
            .order_by(OpportunitySnapshot.display_name)
        )
    )
    refs = _refs(session, organisation_id)
    items = []
    for row in rows:
        ref = refs.get(("deal", row.source_opportunity_id))
        items.append(
            {
                "id": row.source_opportunity_id,
                "name": row.display_name,
                "customer_ref": row.customer_ref,
                "stage": row.stage,
                "value": row.value,
                "currency": row.currency,
                "close_date": row.close_date,
                "last_customer_engagement_at": row.last_customer_engagement_at,
                "last_internal_activity_at": row.last_internal_activity_at,
                "last_progression_at": row.last_progression_at,
                "last_record_update_at": row.last_record_update_at,
                "outstanding_action_status": row.outstanding_action_status,
                "coverage": row.coverage,
                "summary": row.summary,
                "data_origin": "live",
                "source_system": "hubspot",
                "evidence": {
                    "label": ref.label if ref else row.display_name,
                    "source_reference": f"hubspot:deal:{row.source_opportunity_id}",
                    "deep_link": ref.deep_link if ref else "",
                },
            }
        )
    return {
        "demo": False,
        "data_origin": "live",
        "label": "Live HubSpot context",
        "items": items,
        "count": len(items),
    }


def live_customers(session: Session, organisation_id: str = LIVE_ORG_ID) -> dict:
    rows = list(
        session.scalars(
            select(CustomerContext)
            .where(CustomerContext.organisation_id == organisation_id)
            .order_by(CustomerContext.display_name)
        )
    )
    refs = _refs(session, organisation_id)
    items = []
    for row in rows:
        ref = refs.get(("company", row.source_customer_id))
        items.append(
            {
                "id": row.source_customer_id,
                "name": row.display_name,
                "summary": row.relationship_summary,
                "coverage": row.coverage,
                "data_origin": "live",
                "source_system": "hubspot",
                "evidence": {
                    "label": ref.label if ref else row.display_name,
                    "source_reference": f"hubspot:company:{row.source_customer_id}",
                    "deep_link": ref.deep_link if ref else "",
                },
            }
        )
    return {
        "demo": False,
        "data_origin": "live",
        "label": "Live HubSpot context",
        "items": items,
        "count": len(items),
    }


def live_activity(session: Session, organisation_id: str = LIVE_ORG_ID) -> dict:
    rows = list(
        session.scalars(
            select(ActivityContext)
            .where(ActivityContext.organisation_id == organisation_id)
            .order_by(ActivityContext.occurred_at.desc())
        )
    )
    items = [
        {
            "id": row.id,
            "occurred_at": row.occurred_at,
            "kind": row.event_type,
            "measure": row.measure,
            "source_system": row.source_system,
            "source_label": "HubSpot",
            "title": row.summary or row.event_type,
            "summary": row.summary,
            "customer_ref": row.customer_ref,
            "opportunity_ref": row.opportunity_ref,
            "source_reference": row.source_reference,
            "data_origin": "live",
        }
        for row in rows
    ]
    return {
        "demo": False,
        "data_origin": "live",
        "label": "Live HubSpot context",
        "items": items[:150],
        "count": len(items),
    }


def live_recommendations(session: Session, organisation_id: str = LIVE_ORG_ID) -> dict:
    rows = visible_recommendations(session, organisation_id)
    return {
        "demo": False,
        "data_origin": "live",
        "items": [
            {
                "id": row.id,
                "organisation_id": row.organisation_id,
                "opportunity_ref": row.opportunity_ref,
                "customer_ref": row.customer_ref,
                "text": row.current_text,
                "original_text": row.original_text,
                "action_key": row.action_key,
                "basis_key": row.basis_key,
                "evidence_ids": row.evidence_ids,
                "status": row.status,
            }
            for row in rows
        ],
    }


def _refs(session: Session, organisation_id: str) -> dict[tuple[str, str], SourceRef]:
    rows = session.scalars(select(SourceRef).where(SourceRef.organisation_id == organisation_id))
    return {(row.object_type, row.external_id): row for row in rows}
