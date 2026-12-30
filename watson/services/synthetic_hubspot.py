"""Local synthetic HubSpot adapter.

This is a source adapter, not a HubSpot connection. It reads the fictional
pack in process, emits the same extract shape as live HubSpot ingest, and
writes only to org_synthetic through the shared processor. It does not call
HubSpot, read credentials, or use the network.
"""

from __future__ import annotations

from datetime import date, datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from watson.db.models import (
    ActivityContext,
    ContextSource,
    OpportunitySnapshot,
    SourceCheckpoint,
    SyncBatch,
    SyncRun,
)
from watson.seed.synthetic_hubspot import (
    ACTIVITIES,
    COMPANIES,
    CONTACTS,
    DEALS,
    OWNERS,
    PACK_LABEL,
    PIPELINES,
)
from watson.services.audit import new_id
from watson.services.hubspot.ingest import (
    _activity_event,
    _company_event,
    _contact_event,
    _deal_event,
    _event_sort_key,
    apply_context_event,
    apply_coverage,
    recompute_activity_clocks,
    update_coverage,
)
from watson.services.isolation import IsolationError, assert_synthetic_write
from watson.services.sync_worker import BatchError
from watson.services.synthetic import ensure_synthetic_environment, read_synthetic_timeline
from watson.tenant import SYNTHETIC_DATA_ORIGIN, SYNTHETIC_HUBSPOT_SOURCE, SYNTHETIC_ORG_ID

COVERAGE = {
    "deals": {"available": True, "reason": ""},
    "companies": {"available": True, "reason": ""},
    "contacts": {"available": True, "reason": ""},
    "notes": {"available": True, "reason": ""},
    "emails": {"available": True, "reason": ""},
    "calls": {"available": True, "reason": ""},
    "meetings": {"available": True, "reason": ""},
    "tasks": {"available": True, "reason": ""},
    "owners": {"available": True, "reason": ""},
    "pipelines": {"available": True, "reason": ""},
}


def extract_synthetic_hubspot(as_of: date) -> dict:
    """Build a HubSpot-shaped extract from the local pack as of the synthetic date."""
    owners = {row["id"]: f"{row['firstName']} {row['lastName']}".strip() for row in OWNERS}
    pipelines = {
        str(stage["id"]): str(stage["label"])
        for pipeline in PIPELINES
        for stage in pipeline["stages"]
    }
    companies = {row["id"]: row["name"] for row in COMPANIES}
    events = []
    latest = ""
    for company in COMPANIES:
        if not _on_or_before(company["modified"], as_of):
            continue
        event = _synthetic_event(_company_event(_company_row(company)))
        events.append(event)
        latest = _later(latest, event.get("modified_at") or "")
    for contact in CONTACTS:
        if not _on_or_before(contact["modified"], as_of):
            continue
        event = _synthetic_event(_contact_event(_contact_row(contact)))
        events.append(event)
        latest = _later(latest, event.get("modified_at") or "")
    for deal in DEALS:
        for version in deal["versions"]:
            if not _on_or_before(version["modified"], as_of):
                continue
            event = _synthetic_event(
                _deal_event(
                    _deal_row(deal, version),
                    companies,
                    pipelines,
                    owners,
                    True,
                    True,
                )
            )
            if version.get("next_step"):
                event["summary"] = f"Synthetic HubSpot deal {version['name']} is at {event['snapshot']['stage_label'] or version['stage']}."
            events.append(event)
            latest = _later(latest, event.get("modified_at") or "")
    for activity in ACTIVITIES:
        if not _on_or_before(activity["occurred"], as_of):
            continue
        event = _synthetic_event(_activity_event(activity["kind"], _activity_row(activity)))
        events.append(event)
        latest = _later(latest, event.get("modified_at") or "")
    events.sort(key=_event_sort_key)
    return {
        "events": events,
        "coverage": dict(COVERAGE),
        "watermark": latest,
        "as_of": as_of.isoformat(),
        "pack": PACK_LABEL,
    }


def load_synthetic_hubspot(session: Session, organisation_id: str = SYNTHETIC_ORG_ID) -> dict:
    """Load the fictional HubSpot pack into org_synthetic only."""
    if organisation_id != SYNTHETIC_ORG_ID:
        raise IsolationError("Synthetic HubSpot load writes only to org_synthetic.")
    assert_synthetic_write(organisation_id, SYNTHETIC_HUBSPOT_SOURCE, SYNTHETIC_DATA_ORIGIN)
    ensure_synthetic_environment(session)
    timeline = read_synthetic_timeline(session)
    extracted = extract_synthetic_hubspot(timeline.current_date)
    source = _source(session)
    checkpoint = _checkpoint(session)
    now = datetime.now(timezone.utc)
    run = SyncRun(
        id=new_id("run"),
        organisation_id=SYNTHETIC_ORG_ID,
        source_key=SYNTHETIC_HUBSPOT_SOURCE,
        trigger="synthetic",
        status="running",
        message="",
        started_at=now,
    )
    session.add(run)
    session.flush()
    batch = SyncBatch(
        id=new_id("bat"),
        organisation_id=SYNTHETIC_ORG_ID,
        run_id=run.id,
        source_key=SYNTHETIC_HUBSPOT_SOURCE,
        status="running",
        events_committed=0,
        checkpoint_after=checkpoint.cursor,
        started_at=now,
    )
    session.add(batch)
    session.flush()
    committed = 0
    try:
        for event in extracted["events"]:
            if _already_stored(session, event) or _stale_deal_version(session, event):
                continue
            apply_context_event(
                session,
                SYNTHETIC_ORG_ID,
                event,
                extracted["coverage"],
                source_system=SYNTHETIC_HUBSPOT_SOURCE,
            )
            committed += 1
        recompute_activity_clocks(session, SYNTHETIC_ORG_ID, SYNTHETIC_HUBSPOT_SOURCE)
        apply_coverage(session, SYNTHETIC_ORG_ID, extracted["coverage"], SYNTHETIC_HUBSPOT_SOURCE)
        update_coverage(session, SYNTHETIC_ORG_ID, extracted["coverage"])
        checkpoint.cursor = extracted["watermark"]
        checkpoint.watermark = extracted["watermark"]
        checkpoint.last_batch_id = batch.id
        checkpoint.updated_at = datetime.now(timezone.utc)
        source.status = "loaded"
        source.last_error = ""
        source.last_success_at = checkpoint.updated_at
        source.records_processed = committed
        batch.status = "committed"
        batch.events_committed = committed
        batch.checkpoint_after = extracted["watermark"]
        batch.finished_at = checkpoint.updated_at
        run.status = "success"
        run.message = (
            f"Loaded {committed} synthetic HubSpot context rows as of {extracted['as_of']}. "
            "No HubSpot connection was used."
        )
        run.finished_at = checkpoint.updated_at
        session.flush()
        return {
            "ok": True,
            "stored": True,
            "records": committed,
            "as_of": extracted["as_of"],
            "source": SYNTHETIC_HUBSPOT_SOURCE,
            "organisation_id": SYNTHETIC_ORG_ID,
            "message": run.message,
        }
    except (BatchError, IsolationError) as exc:
        session.rollback()
        raise IsolationError(getattr(exc, "message", str(exc))) from exc


def _already_stored(session: Session, event: dict) -> bool:
    dedup_key = str(event.get("dedup_key") or "")
    if not dedup_key:
        return False
    existing = session.scalars(
        select(ActivityContext).where(
            ActivityContext.organisation_id == SYNTHETIC_ORG_ID,
            ActivityContext.dedup_key == dedup_key,
        )
    ).first()
    return existing is not None


def _stale_deal_version(session: Session, event: dict) -> bool:
    """Skip an older deal version once a later snapshot is already stored.

    Replaying the first version would rewrite the current snapshot backwards
    and append false history. Live HubSpot extract emits only the current deal.
    """
    snapshot = event.get("snapshot")
    opportunity_ref = str(event.get("opportunity_ref") or "")
    if not isinstance(snapshot, dict) or not opportunity_ref:
        return False
    current = session.scalars(
        select(OpportunitySnapshot).where(
            OpportunitySnapshot.organisation_id == SYNTHETIC_ORG_ID,
            OpportunitySnapshot.source_system == SYNTHETIC_HUBSPOT_SOURCE,
            OpportunitySnapshot.source_opportunity_id == opportunity_ref,
        )
    ).first()
    if current is None:
        return False
    modified = str(event.get("modified_at") or event.get("occurred_at") or "")
    current_stamp = current.last_record_update_at or current.last_progression_at or ""
    return bool(modified and current_stamp and modified < current_stamp)


def _company_row(company: dict) -> dict:
    return {
        "id": company["id"],
        "properties": {
            "name": company["name"],
            "hs_lastmodifieddate": company["modified"],
        },
    }


def _contact_row(contact: dict) -> dict:
    return {
        "id": contact["id"],
        "properties": {
            "firstname": contact["firstname"],
            "lastname": contact["lastname"],
            "hs_lastmodifieddate": contact["modified"],
        },
        "associations": {
            "companies": {"results": [{"id": contact["company"]}]},
            "deals": {"results": [{"id": contact["deal"]}]},
        },
    }


def _deal_row(deal: dict, version: dict) -> dict:
    return {
        "id": deal["id"],
        "properties": {
            "dealname": version["name"],
            "dealstage": version["stage"],
            "amount": version["value"],
            "deal_currency_code": "GBP",
            "closedate": version["close"],
            "pipeline": "syn_pipe_sales",
            "hubspot_owner_id": deal["owner"],
            "hs_lastmodifieddate": version["modified"],
            "hs_next_step": version.get("next_step") or "",
        },
        "associations": {"companies": {"results": [{"id": deal["company"]}]}},
    }


def _activity_row(activity: dict) -> dict:
    props = dict(activity["props"])
    props.setdefault("hs_timestamp", activity["occurred"])
    props.setdefault("hs_lastmodifieddate", activity["occurred"])
    associations = {}
    if activity.get("company"):
        associations["companies"] = {"results": [{"id": activity["company"]}]}
    if activity.get("deal"):
        associations["deals"] = {"results": [{"id": activity["deal"]}]}
    return {"id": activity["id"], "properties": props, "associations": associations}


def _synthetic_event(event: dict) -> dict:
    rewritten = dict(event)
    rewritten["dedup_key"] = _rewrite_key(str(event.get("dedup_key") or ""))
    rewritten["source_reference"] = _rewrite_key(str(event.get("source_reference") or ""))
    rewritten["summary"] = str(event.get("summary") or "").replace("HubSpot ", "Synthetic HubSpot ")
    snapshot = event.get("snapshot")
    if isinstance(snapshot, dict):
        snap = dict(snapshot)
        snap["summary"] = str(snap.get("summary") or "").replace("HubSpot ", "Synthetic HubSpot ")
        rewritten["snapshot"] = snap
    customer = event.get("customer")
    if isinstance(customer, dict):
        cust = dict(customer)
        cust["relationship_summary"] = str(cust.get("relationship_summary") or "").replace(
            "HubSpot ", "Synthetic HubSpot "
        )
        rewritten["customer"] = cust
    ref = event.get("source_ref")
    if isinstance(ref, dict):
        object_type = str(ref.get("object_type") or "")
        external_id = str(ref.get("external_id") or "")
        rewritten["source_ref"] = {
            "object_type": object_type,
            "external_id": external_id,
            "label": ref.get("label") or external_id,
            "deep_link": f"/synthetic/sources/{SYNTHETIC_HUBSPOT_SOURCE}/{object_type}/{external_id}",
        }
    return rewritten


def _rewrite_key(value: str) -> str:
    if value.startswith("hubspot:"):
        return "synthetic_hubspot:" + value[len("hubspot:") :]
    return value


def _on_or_before(stamp: str, as_of: date) -> bool:
    day = _as_date(stamp)
    return day is not None and day <= as_of


def _as_date(stamp: str) -> date | None:
    text = str(stamp or "")[:10]
    if len(text) != 10:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def _later(current: str, candidate: str) -> str:
    if candidate and (not current or candidate > current):
        return candidate
    return current


def _source(session: Session) -> ContextSource:
    row = session.scalars(
        select(ContextSource).where(
            ContextSource.organisation_id == SYNTHETIC_ORG_ID,
            ContextSource.key == SYNTHETIC_HUBSPOT_SOURCE,
        )
    ).first()
    if row is None:
        raise IsolationError("Synthetic HubSpot source is not registered.")
    return row


def _checkpoint(session: Session) -> SourceCheckpoint:
    row = session.scalars(
        select(SourceCheckpoint).where(
            SourceCheckpoint.organisation_id == SYNTHETIC_ORG_ID,
            SourceCheckpoint.source_key == SYNTHETIC_HUBSPOT_SOURCE,
        )
    ).first()
    if row is None:
        raise IsolationError("Synthetic HubSpot checkpoint is missing.")
    return row
