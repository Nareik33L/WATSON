"""Read live HubSpot context. Demo fixture rows stay on the demo organisation.

When any live-storage gate is invalid, stored live rows are preserved and
hidden from the dashboard and APIs.
"""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from watson.db.models import (
    ActivityContext,
    ContextSource,
    CustomerContext,
    HubSpotActivityCoverage,
    OpportunitySnapshot,
    SourceRef,
    SyncRun,
)
from watson.services.hubspot.ingest import storage_gate
from watson.services.recommendations import visible_recommendations
from watson.services.sync_worker import HUBSPOT_ACTIVITY_TYPES
from watson.tenant import LIVE_ORG_ID

LIVE_ACTIVITY_PAGE_DEFAULT = 100
LIVE_ACTIVITY_PAGE_MAX = 200


def live_opportunities(session: Session, database_path: Path, organisation_id: str = LIVE_ORG_ID) -> dict:
    hidden = _hidden(session, database_path)
    if hidden:
        return hidden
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
                "stage_label": row.stage_label,
                "owner_id": row.owner_id,
                "owner_name": row.owner_name,
                "owner_status": row.owner_status,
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
        "hidden": False,
        "items": items,
        "count": len(items),
    }


def live_customers(session: Session, database_path: Path, organisation_id: str = LIVE_ORG_ID) -> dict:
    hidden = _hidden(session, database_path)
    if hidden:
        return hidden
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
        "hidden": False,
        "items": items,
        "count": len(items),
    }


def live_activity(
    session: Session,
    database_path: Path,
    organisation_id: str = LIVE_ORG_ID,
    limit: int = LIVE_ACTIVITY_PAGE_DEFAULT,
    offset: int = 0,
) -> dict:
    hidden = _hidden(session, database_path)
    if hidden:
        hidden.update(_page_fields([], 0, limit, offset))
        hidden["retrieval"] = retrieval_status(session, database_path, organisation_id)
        return hidden
    rows = list(
        session.scalars(
            select(ActivityContext)
            .where(ActivityContext.organisation_id == organisation_id)
            .order_by(ActivityContext.occurred_at.desc(), ActivityContext.id.desc())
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
    payload = {
        "demo": False,
        "data_origin": "live",
        "label": "Live HubSpot context",
        "hidden": False,
        "retrieval": retrieval_status(session, database_path, organisation_id),
    }
    payload.update(_page_fields(items, len(items), limit, offset))
    return payload


def retrieval_status(session: Session, database_path: Path, organisation_id: str = LIVE_ORG_ID) -> dict:
    gate = storage_gate(session, database_path)
    source = session.scalars(
        select(ContextSource).where(
            ContextSource.organisation_id == organisation_id,
            ContextSource.key == "hubspot",
        )
    ).first()
    latest = session.scalars(
        select(SyncRun)
        .where(SyncRun.organisation_id == organisation_id, SyncRun.source_key == "hubspot")
        .order_by(SyncRun.started_at.desc(), SyncRun.id.desc())
    ).first()
    coverage_rows = {
        row.activity_type: row
        for row in session.scalars(
            select(HubSpotActivityCoverage).where(HubSpotActivityCoverage.organisation_id == organisation_id)
        )
    }
    missing = [
        activity_type
        for activity_type in HUBSPOT_ACTIVITY_TYPES
        if not bool((coverage_rows.get(activity_type).available if coverage_rows.get(activity_type) else False))
    ]
    last_error = source.last_error if source else ""
    if not gate["visible"]:
        return {
            "status": "unavailable",
            "complete": False,
            "reason": " ".join(gate["reasons"]) or "Live HubSpot retrieval is unavailable because a security gate is invalid.",
        }
    if not gate["token_present"]:
        return {
            "status": "unavailable",
            "complete": False,
            "reason": last_error or "No HubSpot token is stored. Retrieval is unavailable, not proof that no activity occurred.",
        }
    if latest is not None and latest.status in {"failed", "interrupted", "running"}:
        return {
            "status": "failed" if latest.status == "failed" else "incomplete",
            "complete": False,
            "reason": latest.message or last_error or "HubSpot retrieval did not finish. Stored context may be incomplete.",
        }
    if last_error:
        return {
            "status": "failed",
            "complete": False,
            "reason": last_error,
        }
    if missing:
        return {
            "status": "incomplete",
            "complete": False,
            "reason": "Some HubSpot object types were not available or not read: "
            + ", ".join(missing)
            + ". Missing coverage is incomplete, not proof that no activity occurred.",
        }
    if source is None or source.last_success_at is None:
        return {
            "status": "incomplete",
            "complete": False,
            "reason": "HubSpot has not completed a successful retrieval yet.",
        }
    return {
        "status": "complete",
        "complete": True,
        "reason": "The last HubSpot retrieval finished for every monitored object type.",
    }


def _page_fields(items: list, total: int, limit: int, offset: int) -> dict:
    page_limit = min(max(int(limit), 1), LIVE_ACTIVITY_PAGE_MAX)
    page_offset = max(int(offset), 0)
    page = items[page_offset : page_offset + page_limit]
    next_offset = page_offset + page_limit if page_offset + page_limit < total else None
    return {
        "items": page,
        "count": total,
        "limit": page_limit,
        "offset": page_offset,
        "next_offset": next_offset,
        "page_complete": next_offset is None,
        "truncated": False,
    }


def live_recommendations(session: Session, database_path: Path, organisation_id: str = LIVE_ORG_ID) -> dict:
    hidden = _hidden(session, database_path)
    if hidden:
        return hidden
    rows = visible_recommendations(session, organisation_id)
    return {
        "demo": False,
        "data_origin": "live",
        "hidden": False,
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


def _hidden(session: Session, database_path: Path) -> dict | None:
    gate = storage_gate(session, database_path)
    if gate["visible"]:
        return None
    return {
        "demo": False,
        "data_origin": "live",
        "label": "Live HubSpot context",
        "hidden": True,
        "reason": " ".join(gate["reasons"]) or "Live HubSpot context is hidden because a security gate is invalid.",
        "items": [],
        "count": 0,
        "limit": LIVE_ACTIVITY_PAGE_DEFAULT,
        "offset": 0,
        "next_offset": None,
        "page_complete": True,
        "truncated": False,
    }


def _refs(session: Session, organisation_id: str) -> dict[tuple[str, str], SourceRef]:
    rows = session.scalars(select(SourceRef).where(SourceRef.organisation_id == organisation_id))
    return {(row.object_type, row.external_id): row for row in rows}
