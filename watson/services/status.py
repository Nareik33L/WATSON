"""System status for disconnected sources. No live call is made."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from watson.db.models import ContextSource, HubSpotActivityCoverage, SourceCheckpoint
from watson.services.credentials import HUBSPOT_TOKEN, backend_name, has_secret
from watson.services.sync_worker import HUBSPOT_ACTIVITY_TYPES, ensure_foundation


def system_status(session: Session, organisation_id: str) -> dict:
    ensure_foundation(session, organisation_id)
    sources = []
    for source in session.scalars(
        select(ContextSource)
        .where(ContextSource.organisation_id == organisation_id)
        .order_by(ContextSource.key)
    ):
        checkpoint = session.scalars(
            select(SourceCheckpoint).where(
                SourceCheckpoint.organisation_id == organisation_id,
                SourceCheckpoint.source_key == source.key,
            )
        ).first()
        sources.append(
            {
                "key": source.key,
                "name": source.name,
                "connected": False,
                "status": "disconnected",
                "last_successful_sync": source.last_success_at.isoformat() if source.last_success_at else None,
                "last_error": source.last_error,
                "records_processed": source.records_processed,
                "checkpoint": checkpoint.cursor if checkpoint else "",
            }
        )
    coverage = []
    rows = {
        row.activity_type: row
        for row in session.scalars(
            select(HubSpotActivityCoverage).where(HubSpotActivityCoverage.organisation_id == organisation_id)
        )
    }
    for activity_type in HUBSPOT_ACTIVITY_TYPES:
        row = rows.get(activity_type)
        coverage.append(
            {
                "activity_type": activity_type,
                "available": bool(row.available) if row else False,
                "monitored": bool(row.monitored) if row else False,
                "unavailable_reason": (row.unavailable_reason if row else "disconnected"),
                "last_successful_check": (
                    row.last_success_at.isoformat() if row and row.last_success_at else None
                ),
            }
        )
    return {
        "demo_fixture": True,
        "live_integrations": "disabled",
        "polling": False,
        "hubspot_connected": False,
        "excel_connected": False,
        "hubspot_token_stored": has_secret(HUBSPOT_TOKEN),
        "credential_backend": backend_name(),
        "sources": sources,
        "hubspot_activity_coverage": coverage,
        "disclaimer": (
            "Live sources are disconnected. System status does not contact HubSpot or Microsoft. "
            "Helios remains a labelled demo fixture."
        ),
    }
