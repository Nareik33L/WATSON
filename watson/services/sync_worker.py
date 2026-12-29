"""Sync worker skeleton.

Phase 1 keeps every live source disconnected. Simulated batches prove
transactional checkpoints and idempotent replay. This module does not call
HubSpot, Microsoft, or any other external system.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from watson.db.models import (
    ActivityContext,
    ContextSource,
    HubSpotActivityCoverage,
    SourceCheckpoint,
    SyncBatch,
    SyncRun,
)
from watson.services.audit import new_id
from watson.services.isolation import assert_context_write, assert_live_foundation
from watson.services.snapshots import upsert_opportunity_snapshot

LIVE_SOURCES = (
    ("hubspot", "HubSpot"),
    ("excel_graph", "OneDrive Excel"),
)
HUBSPOT_ACTIVITY_TYPES = (
    "deals",
    "companies",
    "contacts",
    "notes",
    "emails",
    "calls",
    "meetings",
    "tasks",
)


class BatchError(Exception):
    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


def ensure_foundation(session: Session, organisation_id: str) -> None:
    assert_live_foundation(organisation_id)
    for key, name in LIVE_SOURCES:
        source = session.scalars(
            select(ContextSource).where(
                ContextSource.organisation_id == organisation_id,
                ContextSource.key == key,
            )
        ).first()
        if source is None:
            session.add(
                ContextSource(
                    id=new_id("src"),
                    organisation_id=organisation_id,
                    key=key,
                    name=name,
                    status="disconnected",
                    last_error="",
                    records_processed=0,
                )
            )
        checkpoint = session.scalars(
            select(SourceCheckpoint).where(
                SourceCheckpoint.organisation_id == organisation_id,
                SourceCheckpoint.source_key == key,
            )
        ).first()
        if checkpoint is None:
            session.add(
                SourceCheckpoint(
                    id=new_id("chk"),
                    organisation_id=organisation_id,
                    source_key=key,
                    cursor="",
                    watermark="",
                    last_batch_id="",
                )
            )
    for activity_type in HUBSPOT_ACTIVITY_TYPES:
        row = session.scalars(
            select(HubSpotActivityCoverage).where(
                HubSpotActivityCoverage.organisation_id == organisation_id,
                HubSpotActivityCoverage.activity_type == activity_type,
            )
        ).first()
        if row is None:
            session.add(
                HubSpotActivityCoverage(
                    id=new_id("cov"),
                    organisation_id=organisation_id,
                    activity_type=activity_type,
                    available=False,
                    monitored=False,
                    unavailable_reason="disconnected",
                    last_success_at=None,
                )
            )
    session.flush()


def commit_batch(
    session: Session,
    *,
    organisation_id: str,
    source_key: str,
    events: list[dict],
    checkpoint_after: str,
    fail_after: int | None = None,
    trigger: str = "simulated",
) -> SyncBatch:
    """Commit a batch and advance the checkpoint in the same transaction.

    If fail_after is set, processing stops before commit. The checkpoint stays
    at the last successfully committed batch.
    """
    assert_context_write(organisation_id, source_key)
    ensure_foundation(session, organisation_id)
    now = datetime.now(timezone.utc)
    run = SyncRun(
        id=new_id("run"),
        organisation_id=organisation_id,
        source_key=source_key,
        trigger=trigger,
        status="running",
        message="",
        started_at=now,
    )
    session.add(run)
    session.flush()
    batch = SyncBatch(
        id=new_id("bat"),
        organisation_id=organisation_id,
        run_id=run.id,
        source_key=source_key,
        status="running",
        events_committed=0,
        checkpoint_after=checkpoint_after,
        started_at=now,
    )
    session.add(batch)
    session.flush()
    committed = 0
    try:
        for index, event in enumerate(events):
            if fail_after is not None and index >= fail_after:
                raise BatchError("Simulated batch failed before commit.")
            _apply_event(session, organisation_id, source_key, event)
            committed += 1
        checkpoint = _checkpoint(session, organisation_id, source_key)
        checkpoint.cursor = checkpoint_after
        checkpoint.last_batch_id = batch.id
        checkpoint.updated_at = datetime.now(timezone.utc)
        source = _source(session, organisation_id, source_key)
        source.records_processed = source.records_processed + committed
        batch.status = "committed"
        batch.events_committed = committed
        batch.finished_at = datetime.now(timezone.utc)
        run.status = "success"
        run.message = f"Committed {committed} simulated events. No external system was contacted."
        run.finished_at = batch.finished_at
        session.flush()
        return batch
    except BatchError as exc:
        session.rollback()
        raise BatchError(exc.message) from exc


def _apply_event(session: Session, organisation_id: str, source_key: str, event: dict) -> None:
    assert_context_write(organisation_id, source_key)
    dedup_key = str(event.get("dedup_key") or "")
    if not dedup_key:
        raise BatchError("Each simulated event needs a dedup key.")
    existing = session.scalars(
        select(ActivityContext).where(
            ActivityContext.organisation_id == organisation_id,
            ActivityContext.dedup_key == dedup_key,
        )
    ).first()
    if existing is None:
        session.add(
            ActivityContext(
                id=new_id("act"),
                organisation_id=organisation_id,
                source_system=source_key,
                source_event_id=str(event.get("source_event_id") or dedup_key),
                occurred_at=str(event.get("occurred_at") or ""),
                event_type=str(event.get("event_type") or "simulated"),
                measure=str(event.get("measure") or "record_update"),
                customer_ref=str(event.get("customer_ref") or ""),
                opportunity_ref=str(event.get("opportunity_ref") or ""),
                summary=str(event.get("summary") or ""),
                source_reference=str(event.get("source_reference") or ""),
                processing_status="processed",
                dedup_key=dedup_key,
            )
        )
        session.flush()
    snapshot = event.get("snapshot")
    if isinstance(snapshot, dict) and event.get("opportunity_ref"):
        upsert_opportunity_snapshot(
            session,
            organisation_id=organisation_id,
            source_system=source_key,
            source_opportunity_id=str(event["opportunity_ref"]),
            fields=snapshot,
            trigger_event_id=dedup_key,
        )


def _checkpoint(session: Session, organisation_id: str, source_key: str) -> SourceCheckpoint:
    row = session.scalars(
        select(SourceCheckpoint).where(
            SourceCheckpoint.organisation_id == organisation_id,
            SourceCheckpoint.source_key == source_key,
        )
    ).first()
    if row is None:
        raise BatchError("That source has no checkpoint.")
    return row


def _source(session: Session, organisation_id: str, source_key: str) -> ContextSource:
    row = session.scalars(
        select(ContextSource).where(
            ContextSource.organisation_id == organisation_id,
            ContextSource.key == source_key,
        )
    ).first()
    if row is None:
        raise BatchError("Unknown source.")
    return row
