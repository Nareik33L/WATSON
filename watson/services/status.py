"""System status for live sources. Encryption, file protection, and cloud-sync are reported locally."""

from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from watson.db.models import ContextSource, HubSpotActivityCoverage, SourceCheckpoint, SyncRun
from watson.services.credentials import HUBSPOT_TOKEN, backend_name, has_secret, live_store_available
from watson.services.hubspot.ingest import live_gate, storage_gate
from watson.services.live_context import retrieval_status
from watson.services.sync_worker import HUBSPOT_ACTIVITY_TYPES, ensure_foundation
from watson.tenant import LIVE_ORG_ID


def system_status(session: Session, organisation_id: str, database_path: Path | None = None) -> dict:
    live_org = LIVE_ORG_ID
    path = database_path or Path("data/command.db")
    ensure_foundation(session, organisation_id)
    ensure_foundation(session, live_org)
    gate = live_gate(session, path)
    visibility = storage_gate(session, path)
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
        connected = source.status == "connected" and visibility["visible"] and gate["token_present"]
        sources.append(
            {
                "key": source.key,
                "name": source.name,
                "connected": connected if source.key == "hubspot" else False,
                "status": "connected" if connected and source.key == "hubspot" else "disconnected",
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
    for activity_type in (*HUBSPOT_ACTIVITY_TYPES, "owners", "pipelines"):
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
    encryption = visibility["encryption"]
    reasons = list(visibility["reasons"])
    if not gate["token_present"]:
        reasons.append("No HubSpot token is stored.")
    latest = session.scalars(
        select(SyncRun)
        .where(SyncRun.organisation_id == live_org, SyncRun.source_key == "hubspot")
        .order_by(SyncRun.started_at.desc(), SyncRun.id.desc())
    ).first()
    retrieval = retrieval_status(session, path, live_org)
    return {
        "demo_fixture": True,
        "live_integrations": "read_only" if connected else "disconnected",
        "polling": False,
        "hubspot_connected": connected,
        "excel_connected": False,
        "hubspot_token_stored": has_secret(HUBSPOT_TOKEN) and live_store_available(),
        "credential_backend": backend_name(),
        "credential_store_available": live_store_available(),
        "encryption": encryption,
        "file_protection": visibility["file_protection"],
        "cloud_sync": visibility["cloud_sync"],
        "live_storage_allowed": visibility["visible"],
        "live_context_visible": visibility["visible"],
        "live_gate": {
            "allowed": gate["allowed"],
            "visible": visibility["visible"],
            "token_save_allowed": visibility["token_save_allowed"],
            "schema_ready": visibility["schema_ready"],
            "reasons": reasons,
        },
        "sources": sources,
        "hubspot_activity_coverage": coverage,
        "hubspot_retrieval": retrieval,
        "last_hubspot_run": None
        if latest is None
        else {
            "trigger": latest.trigger,
            "status": latest.status,
            "message": latest.message,
            "started_at": latest.started_at.isoformat() if latest.started_at else None,
            "finished_at": latest.finished_at.isoformat() if latest.finished_at else None,
        },
        "disclaimer": (
            f"{encryption['message']} {visibility['file_protection']['message']} "
            f"{visibility['cloud_sync']['message']} HubSpot is read-only. Excel stays disconnected. "
            "Helios remains a labelled demo fixture."
        ),
    }
