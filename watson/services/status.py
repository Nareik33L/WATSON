"""System status for live sources. Encryption and coverage are reported locally."""

from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from watson.db.models import ContextSource, HubSpotActivityCoverage, SourceCheckpoint
from watson.services.credentials import HUBSPOT_TOKEN, backend_name, has_secret, live_store_available
from watson.services.disk_encryption import verify_data_volume
from watson.services.hubspot.ingest import live_gate
from watson.services.sync_worker import HUBSPOT_ACTIVITY_TYPES, ensure_foundation
from watson.tenant import LIVE_ORG_ID


def system_status(session: Session, organisation_id: str, database_path: Path | None = None) -> dict:
    live_org = LIVE_ORG_ID
    ensure_foundation(session, organisation_id)
    ensure_foundation(session, live_org)
    encryption = verify_data_volume(database_path or Path("data/command.db"))
    gate = live_gate(session, database_path or Path("data/command.db"))
    sources = []
    for source in session.scalars(
        select(ContextSource)
        .where(ContextSource.organisation_id == live_org)
        .order_by(ContextSource.key)
    ):
        checkpoint = session.scalars(
            select(SourceCheckpoint).where(
                SourceCheckpoint.organisation_id == live_org,
                SourceCheckpoint.source_key == source.key,
            )
        ).first()
        sources.append(
            {
                "key": source.key,
                "name": source.name,
                "connected": source.status == "connected",
                "status": source.status,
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
            select(HubSpotActivityCoverage).where(HubSpotActivityCoverage.organisation_id == live_org)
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
    hubspot = next((item for item in sources if item["key"] == "hubspot"), None)
    connected = bool(hubspot and hubspot["connected"])
    return {
        "demo_fixture": True,
        "live_integrations": "read_only" if connected else "disconnected",
        "polling": False,
        "hubspot_connected": connected,
        "excel_connected": False,
        "hubspot_token_stored": has_secret(HUBSPOT_TOKEN),
        "credential_backend": backend_name(),
        "credential_store_available": live_store_available(),
        "encryption": encryption,
        "live_storage_allowed": bool(
            encryption["live_storage_allowed"] and live_store_available() and gate["schema_ready"]
        ),
        "live_gate": {
            "allowed": gate["allowed"],
            "schema_ready": gate["schema_ready"],
            "reasons": gate["reasons"],
        },
        "sources": sources,
        "hubspot_activity_coverage": coverage,
        "disclaimer": (
            f"{encryption['message']} HubSpot is read-only. Excel stays disconnected. "
            "Helios remains a labelled demo fixture."
        ),
    }
