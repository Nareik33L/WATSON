"""Opportunity snapshots and material-change history.

History is appended only when monitored fields change. Re-reading unchanged
source data updates last-seen metadata at most; it does not add a history row.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from watson.db.models import OpportunitySnapshot, OpportunitySnapshotHistory
from watson.services.audit import new_id
from watson.services.isolation import assert_context_write

MONITORED_FIELDS = (
    "stage",
    "stage_label",
    "owner_id",
    "owner_name",
    "owner_status",
    "value",
    "currency",
    "close_date",
    "last_customer_engagement_at",
    "last_internal_activity_at",
    "last_progression_at",
    "last_record_update_at",
    "outstanding_action_status",
    "coverage",
    "summary",
    "display_name",
    "customer_ref",
)


def upsert_opportunity_snapshot(
    session: Session,
    *,
    organisation_id: str,
    source_system: str,
    source_opportunity_id: str,
    fields: dict,
    trigger_event_id: str = "",
) -> tuple[OpportunitySnapshot, bool]:
    assert_context_write(organisation_id, source_system)
    now = datetime.now(timezone.utc)
    current = session.scalars(
        select(OpportunitySnapshot).where(
            OpportunitySnapshot.organisation_id == organisation_id,
            OpportunitySnapshot.source_system == source_system,
            OpportunitySnapshot.source_opportunity_id == source_opportunity_id,
        )
    ).first()
    payload = {name: str(fields.get(name) or "") for name in MONITORED_FIELDS}
    digest = _hash(payload)
    if current is None:
        current = OpportunitySnapshot(
            id=new_id("snap"),
            organisation_id=organisation_id,
            source_system=source_system,
            source_opportunity_id=source_opportunity_id,
            content_hash=digest,
            updated_at=now,
            **payload,
        )
        session.add(current)
        session.flush()
        return current, False
    if current.content_hash == digest:
        current.updated_at = now
        return current, False
    session.add(
        OpportunitySnapshotHistory(
            id=new_id("snh"),
            organisation_id=organisation_id,
            snapshot_id=current.id,
            source_system=current.source_system,
            source_opportunity_id=current.source_opportunity_id,
            stage=current.stage,
            stage_label=current.stage_label,
            owner_id=current.owner_id,
            owner_name=current.owner_name,
            owner_status=current.owner_status,
            value=current.value,
            close_date=current.close_date,
            last_customer_engagement_at=current.last_customer_engagement_at,
            last_internal_activity_at=current.last_internal_activity_at,
            last_progression_at=current.last_progression_at,
            last_record_update_at=current.last_record_update_at,
            outstanding_action_status=current.outstanding_action_status,
            coverage=current.coverage,
            summary=current.summary,
            content_hash=current.content_hash,
            recorded_at=now,
            trigger_event_id=trigger_event_id,
        )
    )
    for name, value in payload.items():
        setattr(current, name, value)
    current.content_hash = digest
    current.updated_at = now
    session.flush()
    return current, True


def _hash(payload: dict) -> str:
    raw = "|".join(f"{key}={payload[key]}" for key in MONITORED_FIELDS)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()
