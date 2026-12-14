"""Simulated sync.

A manual refresh writes a local job and a local event. It does not fetch
mail, calls, CRM rows, workbooks, or bookings. Failed jobs are kept; this
path does not delete them.
"""

import logging
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from watson.db.models import Integration, SyncEvent, SyncJob
from watson.services.audit import new_id, record

log = logging.getLogger("watson.sync")

REFRESH_MESSAGE = (
    "Simulated refresh finished locally. No records were fetched because this integration is not connected."
)


def manual_refresh(
    session: Session,
    integration: Integration,
    *,
    actor: str,
    actor_user_id: str | None,
    hubspot_base_url: str = "https://api.hubapi.com",
) -> SyncJob:
    if integration.key == "hubspot":
        return _refresh_hubspot(
            session,
            integration,
            actor=actor,
            actor_user_id=actor_user_id,
            base_url=hubspot_base_url,
        )
    now = datetime.now(timezone.utc)
    job = SyncJob(
        id=new_id("job"),
        organisation_id=integration.organisation_id,
        integration_id=integration.id,
        status="simulated_success",
        trigger="manual",
        records_processed=0,
        message=REFRESH_MESSAGE,
        started_at=now,
        finished_at=now,
    )
    session.add(job)
    session.flush()
    session.add(
        SyncEvent(
            id=new_id("evt"),
            organisation_id=integration.organisation_id,
            integration_id=integration.id,
            sync_job_id=job.id,
            event_type="manual_refresh",
            status="simulated_success",
            message=REFRESH_MESSAGE,
            dedup_key=job.id,
            occurred_at=now,
        )
    )
    integration.last_sync_at = now
    record(
        session,
        organisation_id=integration.organisation_id,
        actor=actor,
        actor_user_id=actor_user_id,
        action="refresh",
        entity_type="integration",
        entity_id=integration.id,
        detail=f"Manual refresh simulated for {integration.name}. {REFRESH_MESSAGE}",
    )
    log.info("Simulated refresh for %s. No external system was contacted.", integration.key)
    return job


def _refresh_hubspot(
    session: Session,
    integration: Integration,
    *,
    actor: str,
    actor_user_id: str | None,
    base_url: str,
) -> SyncJob:
    from watson.services.hubspot.client import HubSpotError
    from watson.services.hubspot.importing import pull
    from watson.services.hubspot.token import get_token

    now = datetime.now(timezone.utc)
    token = get_token(session, integration.organisation_id)
    if not token:
        message = (
            "HubSpot is not connected. Save a private app token in Settings. "
            "No records were fetched and nothing was written to HubSpot."
        )
        return _hubspot_job(
            session,
            integration,
            actor=actor,
            actor_user_id=actor_user_id,
            status="not_connected",
            records=0,
            message=message,
            now=now,
        )
    try:
        tally = pull(session, integration.organisation_id, token, base_url)
    except HubSpotError as exc:
        return _hubspot_job(
            session,
            integration,
            actor=actor,
            actor_user_id=actor_user_id,
            status="failed",
            records=0,
            message=exc.message,
            now=now,
        )
    message = (
        f"Fetched {tally['deals']} deals, {tally['companies']} companies, "
        f"{tally['contacts']} contacts, {tally['owners']} owners, and {tally['stages']} stages from HubSpot. "
        "Nothing was written back. Demo records were not changed."
    )
    if tally["truncated"]:
        message += " The import stopped at the page limit."
    integration.status = "connected"
    integration.mode = "read_only"
    integration.records_seen = tally["deals"] + tally["companies"] + tally["contacts"]
    integration.last_sync_at = now
    log.info("HubSpot read finished locally for %s records. Nothing was written back.", integration.records_seen)
    return _hubspot_job(
        session,
        integration,
        actor=actor,
        actor_user_id=actor_user_id,
        status="success",
        records=integration.records_seen,
        message=message,
        now=now,
    )


def _hubspot_job(
    session: Session,
    integration: Integration,
    *,
    actor: str,
    actor_user_id: str | None,
    status: str,
    records: int,
    message: str,
    now: datetime,
) -> SyncJob:
    job = SyncJob(
        id=new_id("job"),
        organisation_id=integration.organisation_id,
        integration_id=integration.id,
        status=status,
        trigger="manual",
        records_processed=records,
        message=message,
        started_at=now,
        finished_at=now,
    )
    session.add(job)
    session.flush()
    session.add(
        SyncEvent(
            id=new_id("evt"),
            organisation_id=integration.organisation_id,
            integration_id=integration.id,
            sync_job_id=job.id,
            event_type="manual_refresh",
            status=status,
            message=message,
            dedup_key=job.id,
            occurred_at=now,
        )
    )
    record(
        session,
        organisation_id=integration.organisation_id,
        actor=actor,
        actor_user_id=actor_user_id,
        action="refresh",
        entity_type="integration",
        entity_id=integration.id,
        detail=message,
    )
    return job
