"""Read-only HubSpot ingest into the context store.

Live customer data is stored only when encryption is confirmed, the OS
credential store is available, migration 003 is applied, local file
protections are valid, the data directory is not cloud-synchronised, and a
token exists.
Raw payloads are discarded after extraction.
"""

from __future__ import annotations

import os
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from watson.db.models import (
    ActivityContext,
    ContextSource,
    CustomerContext,
    HubSpotActivityCoverage,
    OpportunitySnapshot,
    SourceCheckpoint,
    SourceRef,
    SyncBatch,
    SyncRun,
)
from watson.services.audit import new_id
from watson.services.cloud_sync import check_data_directory
from watson.services.isolation import IsolationError, assert_live_write, assert_synthetic_write
from watson.services.credentials import HUBSPOT_TOKEN, backend_name, get_secret, live_store_available
from watson.services.disk_encryption import CONFIRMED_ENCRYPTED, verify_data_volume
from watson.services.file_protection import inspect_data_files, protect_data_files
from watson.services.hubspot.client import HubSpotClient, HubSpotError
from watson.services.snapshots import upsert_opportunity_snapshot
from watson.services.sync_worker import HUBSPOT_ACTIVITY_TYPES, BatchError, ensure_foundation
from watson.tenant import LIVE_HUBSPOT_SOURCE, LIVE_ORG_ID, SYNTHETIC_HUBSPOT_SOURCE

OBJECT_PATHS = {
    "companies": "/crm/v3/objects/companies",
    "contacts": "/crm/v3/objects/contacts",
    "deals": "/crm/v3/objects/deals",
    "notes": "/crm/v3/objects/notes",
    "emails": "/crm/v3/objects/emails",
    "calls": "/crm/v3/objects/calls",
    "meetings": "/crm/v3/objects/meetings",
    "tasks": "/crm/v3/objects/tasks",
}
DEAL_PROPS = "dealname,dealstage,amount,deal_currency_code,closedate,pipeline,hubspot_owner_id,hs_lastmodifieddate,hs_next_step"
ASSOCIATION_TARGETS = {
    "deals": ("companies", "contacts"),
    "contacts": ("companies",),
    "notes": ("companies", "deals"),
    "emails": ("companies", "deals"),
    "calls": ("companies", "deals"),
    "meetings": ("companies", "deals"),
    "tasks": ("companies", "deals"),
}
COMPANY_PROPS = "name,hs_lastmodifieddate"
CONTACT_PROPS = "firstname,lastname,hs_lastmodifieddate"
ACTIVITY_PROPS = (
    "hs_timestamp,hs_lastmodifieddate,hs_note_body,hs_email_subject,hs_email_direction,hs_email_status,"
    "hs_call_title,hs_call_direction,hs_call_status,hs_meeting_title,hs_meeting_outcome,"
    "hs_task_subject,hs_task_status,hs_task_type"
)
ACTIVITY_COVERAGE_TYPES = ("notes", "emails", "calls", "meetings", "tasks")
CUSTOMER_FACING_KINDS = {"emails", "calls", "meetings"}
INTERNAL_KINDS = {"notes", "tasks"}


class LiveStoreBlocked(Exception):
    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


def hubspot_base_url() -> str:
    return (os.environ.get("WATSON_HUBSPOT_URL") or "https://api.hubapi.com").strip()


def schema_ready(session: Session) -> bool:
    versions = {row[0] for row in session.execute(text("SELECT version FROM schema_migrations"))}
    return "003_recommendation_decisions" in versions


def storage_gate(session: Session, database_path: Path) -> dict:
    encryption = verify_data_volume(database_path)
    store_ok = live_store_available()
    schema_ok = schema_ready(session)
    protection = inspect_data_files(database_path)
    cloud = check_data_directory(database_path.parent)
    token_present = bool(get_secret(HUBSPOT_TOKEN)) and store_ok
    visible = (
        encryption["result"] == CONFIRMED_ENCRYPTED
        and store_ok
        and schema_ok
        and protection["allowed"]
        and cloud["allowed"]
    )
    reasons = []
    if encryption["result"] != CONFIRMED_ENCRYPTED:
        reasons.append(encryption["message"])
    if not store_ok:
        reasons.append("The operating-system credential store is unavailable. HubSpot stays disconnected.")
    if not schema_ok:
        reasons.append("Decision-history schema 003 is not applied.")
    if not protection["allowed"]:
        reasons.append(protection["message"])
        reasons.extend(protection["reasons"])
    if not cloud["allowed"]:
        reasons.append(cloud["message"])
    token_save_allowed = visible
    return {
        "allowed": visible and token_present,
        "visible": visible,
        "token_save_allowed": token_save_allowed,
        "encryption": encryption,
        "credential_backend": backend_name(),
        "credential_store_available": store_ok,
        "schema_ready": schema_ok,
        "file_protection": protection,
        "cloud_sync": cloud,
        "token_present": token_present,
        "reasons": reasons,
    }


def live_gate(session: Session, database_path: Path) -> dict:
    gate = storage_gate(session, database_path)
    if not gate["token_present"]:
        gate["reasons"] = [*gate["reasons"], "No HubSpot token is stored."]
        gate["allowed"] = False
    return gate


def startup_catch_up(
    session: Session,
    database_path: Path,
    organisation_id: str = LIVE_ORG_ID,
) -> dict:
    """Catch up from the last committed checkpoint when every live gate allows.

    Failed gates, a missing token, or an unreachable stand-in must not stop
    dashboard start. Checkpoint advance stays with the committed-batch processor.
    """
    assert_live_write(organisation_id)
    ensure_foundation(session, organisation_id)
    _mark_interrupted_runs(session, organisation_id)
    gate = live_gate(session, database_path)
    source = _source(session, organisation_id)
    if not gate["allowed"]:
        source.status = "disconnected"
        source.last_error = " ".join(gate["reasons"]) or "Startup catch-up skipped."
        session.commit()
        return {
            "ok": False,
            "ran": False,
            "skipped": True,
            "connected": False,
            "stored": False,
            "message": source.last_error,
            "gate": gate,
        }
    result = refresh_hubspot(session, database_path, organisation_id, trigger="startup")
    result["ran"] = True
    result["skipped"] = False
    return result


def refresh_hubspot(
    session: Session,
    database_path: Path,
    organisation_id: str = LIVE_ORG_ID,
    fail_after: int | None = None,
    trigger: str = "manual",
) -> dict:
    assert_live_write(organisation_id)
    ensure_foundation(session, organisation_id)
    protect_data_files(database_path)
    gate = live_gate(session, database_path)
    source = _source(session, organisation_id)
    if not gate["allowed"]:
        source.status = "disconnected"
        source.last_error = " ".join(gate["reasons"])
        session.flush()
        return {"ok": False, "connected": False, "stored": False, "message": source.last_error, "gate": gate}

    token = get_secret(HUBSPOT_TOKEN)
    client = HubSpotClient(token, hubspot_base_url())
    checkpoint = _checkpoint(session, organisation_id)
    previous_cursor = checkpoint.cursor
    previous_watermark = checkpoint.watermark
    now = datetime.now(timezone.utc)
    run = SyncRun(
        id=new_id("run"),
        organisation_id=organisation_id,
        source_key="hubspot",
        trigger=trigger or "manual",
        status="running",
        message="",
        started_at=now,
    )
    session.add(run)
    session.flush()
    session.commit()
    run_id = run.id
    committed = 0
    methods: list[str] = []
    try:
        extracted = _extract(client, previous_watermark)
        methods = list(client.methods_used)
        events = sorted(extracted["events"], key=_event_sort_key)
        batch_size = 50
        committed_watermark = previous_watermark
        for start in range(0, len(events), batch_size):
            chunk = events[start : start + batch_size]
            batch = SyncBatch(
                id=new_id("bat"),
                organisation_id=organisation_id,
                run_id=run.id,
                source_key="hubspot",
                status="running",
                events_committed=0,
                checkpoint_after=previous_cursor,
                started_at=datetime.now(timezone.utc),
            )
            session.add(batch)
            session.flush()
            applied = 0
            batch_watermark = committed_watermark
            for event in chunk:
                if fail_after is not None and committed + applied >= fail_after:
                    raise BatchError("Refresh stopped before the batch committed.")
                apply_context_event(
                    session,
                    organisation_id,
                    event,
                    extracted["coverage"],
                    source_system=LIVE_HUBSPOT_SOURCE,
                )
                applied += 1
                modified = str(event.get("modified_at") or "")
                if modified and (not batch_watermark or modified > batch_watermark):
                    batch_watermark = modified
            checkpoint = _checkpoint(session, organisation_id)
            checkpoint.cursor = batch_watermark
            checkpoint.watermark = batch_watermark
            checkpoint.last_batch_id = batch.id
            checkpoint.updated_at = datetime.now(timezone.utc)
            batch.status = "committed"
            batch.events_committed = applied
            batch.checkpoint_after = batch_watermark
            batch.finished_at = checkpoint.updated_at
            session.commit()
            committed += applied
            committed_watermark = batch_watermark
            previous_cursor = batch_watermark
        recompute_activity_clocks(session, organisation_id, LIVE_HUBSPOT_SOURCE)
        apply_coverage(session, organisation_id, extracted["coverage"], LIVE_HUBSPOT_SOURCE)
        update_coverage(session, organisation_id, extracted["coverage"])
        source = _source(session, organisation_id)
        source.status = "connected"
        source.last_error = ""
        source.last_success_at = datetime.now(timezone.utc)
        source.records_processed = source.records_processed + committed
        run = session.get(SyncRun, run_id)
        if run is not None:
            run.status = "success"
            run.message = f"Committed {committed} HubSpot context rows. Nothing was written back."
            run.finished_at = source.last_success_at
        session.commit()
        return {
            "ok": True,
            "connected": True,
            "stored": True,
            "records": committed,
            "methods": methods,
            "message": f"Committed {committed} HubSpot context rows. Nothing was written back.",
            "gate": gate,
        }
    except (HubSpotError, BatchError) as exc:
        session.rollback()
        source = _source(session, organisation_id)
        source.status = "disconnected" if isinstance(exc, HubSpotError) else source.status
        source.last_error = getattr(exc, "message", str(exc))
        run = session.get(SyncRun, run_id)
        if run is not None:
            run.status = "failed"
            run.message = source.last_error
            run.finished_at = datetime.now(timezone.utc)
        session.commit()
        return {
            "ok": False,
            "connected": False,
            "stored": False,
            "message": source.last_error,
            "gate": gate,
        }


def _mark_interrupted_runs(session: Session, organisation_id: str) -> None:
    now = datetime.now(timezone.utc)
    for run in session.scalars(
        select(SyncRun).where(
            SyncRun.organisation_id == organisation_id,
            SyncRun.source_key == "hubspot",
            SyncRun.status == "running",
        )
    ):
        run.status = "interrupted"
        run.message = "Refresh was interrupted before it finished. The checkpoint stayed at the last committed batch."
        run.finished_at = now
    session.flush()


def _extract(client: HubSpotClient, watermark: str) -> dict:
    coverage = {}
    owners, owner_available = _read_owners(client, coverage)
    pipelines, pipeline_available = _read_pipelines(client, coverage)
    companies = {}
    events = []
    latest = watermark
    for kind, path in OBJECT_PATHS.items():
        props = {
            "deals": DEAL_PROPS,
            "companies": COMPANY_PROPS,
            "contacts": CONTACT_PROPS,
        }.get(kind, ACTIVITY_PROPS)
        try:
            associations = "companies,contacts,deals" if kind not in {"companies"} else ""
            rows = client.collect(path, {"properties": props, "associations": associations})
            coverage[kind] = {"available": True, "reason": ""}
        except HubSpotError as exc:
            if exc.status in {401, 403}:
                if kind in {"deals", "companies", "contacts"}:
                    raise
                coverage[kind] = {"available": False, "reason": "permissions or scopes"}
                continue
            raise
        for row in rows:
            if not isinstance(row.get("properties"), dict):
                row["properties"] = {}
            _resolve_associations(client, kind, row)
            modified = _modified(row)
            if modified and (not latest or modified > latest):
                latest = modified
            if watermark and modified and modified < watermark:
                continue
            # Equal timestamps are re-read. That overlap plus dedup keys catches
            # records updated at the checkpoint boundary.
            if kind == "companies":
                companies[str(row.get("id"))] = _company_name(row)
                events.append(_company_event(row))
            elif kind == "contacts":
                events.append(_contact_event(row))
            elif kind == "deals":
                events.append(_deal_event(row, companies, pipelines, owners, owner_available, pipeline_available))
            else:
                events.append(_activity_event(kind, row))
    return {"events": events, "coverage": coverage, "watermark": latest}


def _read_owners(client: HubSpotClient, coverage: dict) -> tuple[dict[str, str], bool]:
    try:
        rows = client.read_owners()
    except HubSpotError as exc:
        if exc.status == 401:
            raise
        if exc.status == 403:
            coverage["owners"] = {"available": False, "reason": "permissions or scopes"}
            return {}, False
        raise
    names = {}
    for row in rows:
        if not isinstance(row, dict) or not row.get("id"):
            continue
        name = " ".join(part for part in [row.get("firstName"), row.get("lastName")] if part).strip()
        names[str(row["id"])] = name or str(row.get("email") or row["id"])
    coverage["owners"] = {"available": True, "reason": ""}
    return names, True


def _read_pipelines(client: HubSpotClient, coverage: dict) -> tuple[dict[str, str], bool]:
    try:
        rows = client.read_deal_pipelines()
    except HubSpotError as exc:
        if exc.status == 401:
            raise
        if exc.status == 403:
            coverage["pipelines"] = {"available": False, "reason": "permissions or scopes"}
            return {}, False
        raise
    labels = {}
    for pipeline in rows:
        if not isinstance(pipeline, dict):
            continue
        for stage in pipeline.get("stages") or []:
            if isinstance(stage, dict) and stage.get("id") and stage.get("label"):
                labels[str(stage["id"])] = str(stage["label"])
    coverage["pipelines"] = {"available": True, "reason": ""}
    return labels, True


def _resolve_associations(client: HubSpotClient, kind: str, row: dict) -> None:
    wanted = ASSOCIATION_TARGETS.get(kind, ())
    if not wanted or not row.get("id"):
        return
    associations = row.get("associations")
    if associations is None:
        associations = {}
        row["associations"] = associations
    if not isinstance(associations, dict):
        associations = {}
        row["associations"] = associations
    for target in wanted:
        group = associations.get(target)
        if _association_complete(group):
            continue
        try:
            ids = client.collect_associations(kind, str(row["id"]), target)
        except HubSpotError as exc:
            if exc.status == 401:
                raise
            if exc.status in {403, 404}:
                associations[target] = {"results": [], "incomplete": True, "reason": "permissions or scopes"}
                continue
            raise
        associations[target] = {"results": [{"id": item} for item in ids]}


def _association_complete(group) -> bool:
    if not isinstance(group, dict):
        return False
    if group.get("paging") or group.get("incomplete"):
        return False
    results = group.get("results")
    return isinstance(results, list)


def _deal_event(
    row: dict,
    companies: dict[str, str],
    pipelines: dict[str, str] | None = None,
    owners: dict[str, str] | None = None,
    owner_available: bool = False,
    pipeline_available: bool = False,
) -> dict:
    props = row.get("properties") or {}
    deal_id = str(row.get("id") or "")
    company_id = _first_association(row, "companies")
    stage = str(props.get("dealstage") or "")
    stage_label = ""
    if pipeline_available and stage:
        stage_label = (pipelines or {}).get(stage, "")
    owner_id = str(props.get("hubspot_owner_id") or "")
    if not owner_available:
        owner_status = "unavailable"
        owner_name = ""
    elif not owner_id:
        owner_status = "unknown"
        owner_name = ""
    elif owner_id in (owners or {}):
        owner_status = "available"
        owner_name = (owners or {})[owner_id]
    else:
        owner_status = "unknown"
        owner_name = ""
    value = str(props.get("amount") or "")
    close_date = str(props.get("closedate") or "")[:10]
    modified = _modified(row)
    next_step = str(props.get("hs_next_step") or "").strip()
    stage_text = stage_label or stage or "an unknown stage"
    return {
        "dedup_key": f"hubspot:deal:{deal_id}:{modified or stage}:{value}:{close_date}",
        "source_event_id": deal_id,
        "occurred_at": modified,
        "event_type": "deal_update",
        "measure": "record_update",
        "customer_ref": company_id,
        "opportunity_ref": deal_id,
        "summary": f"HubSpot deal {props.get('dealname') or deal_id} is at {stage_text}.",
        "source_reference": f"hubspot:deal:{deal_id}",
        "modified_at": modified,
        "next_step": next_step,
        "snapshot": {
            "display_name": str(props.get("dealname") or deal_id),
            "customer_ref": company_id,
            "stage": stage,
            "stage_label": stage_label,
            "owner_id": owner_id,
            "owner_name": owner_name,
            "owner_status": owner_status,
            "value": value,
            "currency": str(props.get("deal_currency_code") or ""),
            "close_date": close_date,
            "outstanding_action_status": "recorded" if next_step else "no next action recorded",
            "coverage": "incomplete",
            "summary": f"HubSpot deal {props.get('dealname') or deal_id}.",
            "last_record_update_at": modified,
            "last_progression_at": "",
        },
        "source_ref": {
            "object_type": "deal",
            "external_id": deal_id,
            "label": str(props.get("dealname") or deal_id),
            "deep_link": f"https://app.hubspot.com/contacts/deal/{deal_id}",
        },
    }


def _company_event(row: dict) -> dict:
    props = row.get("properties") or {}
    company_id = str(row.get("id") or "")
    modified = _modified(row)
    name = str(props.get("name") or company_id)
    return {
        "dedup_key": f"hubspot:company:{company_id}:{modified}",
        "source_event_id": company_id,
        "occurred_at": modified,
        "event_type": "company_update",
        "measure": "record_update",
        "customer_ref": company_id,
        "opportunity_ref": "",
        "summary": f"HubSpot company {name}.",
        "source_reference": f"hubspot:company:{company_id}",
        "modified_at": modified,
        "customer": {"source_customer_id": company_id, "display_name": name, "relationship_summary": f"HubSpot company {name}."},
        "source_ref": {
            "object_type": "company",
            "external_id": company_id,
            "label": name,
            "deep_link": f"https://app.hubspot.com/contacts/company/{company_id}",
        },
    }


def _contact_event(row: dict) -> dict:
    props = row.get("properties") or {}
    contact_id = str(row.get("id") or "")
    modified = _modified(row)
    name = " ".join(part for part in [props.get("firstname"), props.get("lastname")] if part).strip() or contact_id
    company_id = _first_association(row, "companies")
    return {
        "dedup_key": f"hubspot:contact:{contact_id}:{modified}",
        "source_event_id": contact_id,
        "occurred_at": modified,
        "event_type": "contact_update",
        "measure": "record_update",
        "customer_ref": company_id,
        "opportunity_ref": "",
        "summary": f"HubSpot contact {name}.",
        "source_reference": f"hubspot:contact:{contact_id}",
        "modified_at": modified,
        "source_ref": {
            "object_type": "contact",
            "external_id": contact_id,
            "label": name,
            "deep_link": f"https://app.hubspot.com/contacts/contact/{contact_id}",
        },
    }


def _activity_event(kind: str, row: dict) -> dict:
    props = row.get("properties") or {}
    event_id = str(row.get("id") or "")
    modified = _modified(row)
    opportunity_ref = _first_association(row, "deals")
    customer_ref = _first_association(row, "companies")
    measure = classify_activity(kind, props, customer_ref, opportunity_ref)
    title = (
        props.get("hs_email_subject")
        or props.get("hs_call_title")
        or props.get("hs_meeting_title")
        or props.get("hs_task_subject")
        or props.get("hs_note_body")
        or kind
    )
    summary = str(title).strip().replace("\n", " ")[:240]
    return {
        "dedup_key": f"hubspot:{kind}:{event_id}:{modified}",
        "source_event_id": event_id,
        "occurred_at": str(props.get("hs_timestamp") or modified),
        "event_type": kind,
        "measure": measure,
        "customer_ref": customer_ref,
        "opportunity_ref": opportunity_ref,
        "summary": summary,
        "source_reference": f"hubspot:{kind}:{event_id}",
        "modified_at": modified,
        "source_ref": {
            "object_type": kind,
            "external_id": event_id,
            "label": summary or event_id,
            "deep_link": "",
        },
        "engagement_at": modified if measure == "customer_engagement" else "",
        "internal_at": modified if measure == "internal_activity" else "",
    }


def classify_activity(kind: str, props: dict, customer_ref: str, opportunity_ref: str) -> str:
    """Classify one HubSpot activity.

    Customer engagement requires evidenced direction, completion, and an
    association to the customer or opportunity. Exact portal property mapping
    is unresolved until live HubSpot records are inspected. Missing evidence
    stays unverified or unknown.
    """
    associated = bool(customer_ref or opportunity_ref)
    if kind in INTERNAL_KINDS:
        if kind == "notes":
            evidenced = bool(str(props.get("hs_note_body") or props.get("hs_timestamp") or "").strip())
            return "internal_activity" if evidenced else "unknown"
        status = str(props.get("hs_task_status") or "").strip().upper()
        if not status:
            return "unknown"
        if status == "COMPLETED":
            return "internal_activity"
        return "unverified"
    if kind not in CUSTOMER_FACING_KINDS:
        return "unknown"
    direction = _activity_direction(kind, props)
    completion = _activity_completion(kind, props)
    if direction is None or completion is None or not associated:
        return "unknown"
    if direction is False or completion is False:
        return "unverified"
    return "customer_engagement"


def _activity_direction(kind: str, props: dict) -> bool | None:
    if kind == "emails":
        raw = str(props.get("hs_email_direction") or "").strip().upper()
        if not raw:
            return None
        return raw in {"EMAIL", "INCOMING_EMAIL", "FORWARDED_EMAIL", "INCOMING", "OUTGOING"}
    if kind == "calls":
        raw = str(props.get("hs_call_direction") or "").strip().upper()
        if not raw:
            return None
        return raw in {"INBOUND", "OUTBOUND"}
    if kind == "meetings":
        raw = str(props.get("hs_meeting_direction") or props.get("hs_activity_direction") or "").strip().upper()
        if not raw:
            return None
        return raw in {"INBOUND", "OUTBOUND", "CUSTOMER", "EXTERNAL"}
    return None


def _activity_completion(kind: str, props: dict) -> bool | None:
    if kind == "emails":
        raw = str(props.get("hs_email_status") or "").strip().upper()
        if not raw:
            return None
        return raw in {"SENT", "RECEIVED", "COMPLETED"}
    if kind == "calls":
        raw = str(props.get("hs_call_status") or "").strip().upper()
        if not raw:
            return None
        return raw in {"COMPLETED", "COMPLETE"}
    if kind == "meetings":
        raw = str(props.get("hs_meeting_outcome") or "").strip().upper()
        if not raw:
            return None
        return raw in {"COMPLETED", "COMPLETE"}
    return None


def _coverage_complete(coverage: dict) -> bool:
    return all(bool((coverage.get(kind) or {}).get("available")) for kind in ACTIVITY_COVERAGE_TYPES)


def _outstanding_action(next_step: str, coverage: dict) -> str:
    if next_step:
        return "recorded"
    tasks = coverage.get("tasks") or {}
    if tasks.get("available"):
        return "no next action recorded"
    return "next-action coverage incomplete"


def apply_context_event(
    session: Session,
    organisation_id: str,
    event: dict,
    coverage: dict | None = None,
    source_system: str = LIVE_HUBSPOT_SOURCE,
) -> None:
    _assert_processor_write(organisation_id, source_system)
    coverage = coverage or {}
    dedup_key = str(event.get("dedup_key") or "")
    if not dedup_key:
        raise BatchError("Each HubSpot event needs a dedup key.")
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
                source_system=source_system,
                source_event_id=str(event.get("source_event_id") or dedup_key),
                occurred_at=str(event.get("occurred_at") or ""),
                event_type=str(event.get("event_type") or "hubspot"),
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
    ref = event.get("source_ref")
    if isinstance(ref, dict):
        _upsert_ref(session, organisation_id, ref, source_system)
    customer = event.get("customer")
    if isinstance(customer, dict):
        _upsert_customer(session, organisation_id, customer, source_system)
    snapshot = event.get("snapshot")
    opportunity_ref = str(event.get("opportunity_ref") or "")
    if isinstance(snapshot, dict) and opportunity_ref:
        current = session.scalars(
            select(OpportunitySnapshot).where(
                OpportunitySnapshot.organisation_id == organisation_id,
                OpportunitySnapshot.source_system == source_system,
                OpportunitySnapshot.source_opportunity_id == opportunity_ref,
            )
        ).first()
        fields = dict(snapshot)
        modified = str(event.get("modified_at") or event.get("occurred_at") or "")
        fields["coverage"] = "complete" if _coverage_complete(coverage) else "incomplete"
        fields["outstanding_action_status"] = _outstanding_action(str(event.get("next_step") or ""), coverage)
        if current is None:
            fields["last_progression_at"] = ""
            fields["last_record_update_at"] = modified
            fields["last_customer_engagement_at"] = ""
            fields["last_internal_activity_at"] = ""
        else:
            progressed = (
                current.stage != str(fields.get("stage") or "")
                or current.value != str(fields.get("value") or "")
                or current.close_date != str(fields.get("close_date") or "")
            )
            record_changed = (
                progressed
                or current.display_name != str(fields.get("display_name") or "")
                or current.customer_ref != str(fields.get("customer_ref") or "")
                or current.owner_id != str(fields.get("owner_id") or "")
            )
            fields["last_progression_at"] = modified if progressed else current.last_progression_at
            fields["last_record_update_at"] = modified if record_changed else current.last_record_update_at
            fields["last_customer_engagement_at"] = current.last_customer_engagement_at
            fields["last_internal_activity_at"] = current.last_internal_activity_at
        upsert_opportunity_snapshot(
            session,
            organisation_id=organisation_id,
            source_system=source_system,
            source_opportunity_id=opportunity_ref,
            fields=fields,
            trigger_event_id=dedup_key,
        )
    elif opportunity_ref and event.get("measure") in {"customer_engagement", "internal_activity"}:
        current = session.scalars(
            select(OpportunitySnapshot).where(
                OpportunitySnapshot.organisation_id == organisation_id,
                OpportunitySnapshot.source_system == source_system,
                OpportunitySnapshot.source_opportunity_id == opportunity_ref,
            )
        ).first()
        if current is not None:
            fields = {
                "display_name": current.display_name,
                "customer_ref": current.customer_ref,
                "stage": current.stage,
                "stage_label": current.stage_label,
                "owner_id": current.owner_id,
                "owner_name": current.owner_name,
                "owner_status": current.owner_status,
                "value": current.value,
                "currency": current.currency,
                "close_date": current.close_date,
                "last_customer_engagement_at": event.get("occurred_at")
                if event.get("measure") == "customer_engagement"
                else current.last_customer_engagement_at,
                "last_internal_activity_at": event.get("occurred_at")
                if event.get("measure") == "internal_activity"
                else current.last_internal_activity_at,
                "last_progression_at": current.last_progression_at,
                "last_record_update_at": current.last_record_update_at,
                "outstanding_action_status": current.outstanding_action_status,
                "coverage": current.coverage,
                "summary": current.summary,
            }
            upsert_opportunity_snapshot(
                session,
                organisation_id=organisation_id,
                source_system=source_system,
                source_opportunity_id=opportunity_ref,
                fields=fields,
                trigger_event_id=dedup_key,
            )


def _apply_live_event(session: Session, organisation_id: str, event: dict, coverage: dict | None = None) -> None:
    apply_context_event(session, organisation_id, event, coverage, source_system=LIVE_HUBSPOT_SOURCE)


def _upsert_ref(session: Session, organisation_id: str, ref: dict, source_system: str = LIVE_HUBSPOT_SOURCE) -> None:
    _assert_processor_write(organisation_id, source_system)
    existing = session.scalars(
        select(SourceRef).where(
            SourceRef.organisation_id == organisation_id,
            SourceRef.source_system == source_system,
            SourceRef.object_type == ref["object_type"],
            SourceRef.external_id == ref["external_id"],
        )
    ).first()
    now = datetime.now(timezone.utc)
    if existing is None:
        session.add(
            SourceRef(
                id=new_id("ref"),
                organisation_id=organisation_id,
                source_system=source_system,
                object_type=ref["object_type"],
                external_id=ref["external_id"],
                label=ref.get("label") or "",
                deep_link=ref.get("deep_link") or "",
                last_seen_at=now,
            )
        )
    else:
        existing.label = ref.get("label") or existing.label
        existing.deep_link = ref.get("deep_link") or existing.deep_link
        existing.last_seen_at = now
    session.flush()


def _upsert_customer(
    session: Session,
    organisation_id: str,
    customer: dict,
    source_system: str = LIVE_HUBSPOT_SOURCE,
) -> None:
    _assert_processor_write(organisation_id, source_system)
    existing = session.scalars(
        select(CustomerContext).where(
            CustomerContext.organisation_id == organisation_id,
            CustomerContext.source_system == source_system,
            CustomerContext.source_customer_id == customer["source_customer_id"],
        )
    ).first()
    now = datetime.now(timezone.utc)
    if existing is None:
        session.add(
            CustomerContext(
                id=new_id("cus"),
                organisation_id=organisation_id,
                source_system=source_system,
                source_customer_id=customer["source_customer_id"],
                display_name=customer.get("display_name") or "",
                relationship_summary=customer.get("relationship_summary") or "",
                coverage="incomplete",
                content_hash="",
                updated_at=now,
            )
        )
    else:
        existing.display_name = customer.get("display_name") or existing.display_name
        existing.relationship_summary = customer.get("relationship_summary") or existing.relationship_summary
        existing.updated_at = now
    session.flush()


def recompute_activity_clocks(
    session: Session,
    organisation_id: str,
    source_system: str = LIVE_HUBSPOT_SOURCE,
) -> None:
    _assert_processor_write(organisation_id, source_system)
    snapshots = list(
        session.scalars(
            select(OpportunitySnapshot).where(
                OpportunitySnapshot.organisation_id == organisation_id,
                OpportunitySnapshot.source_system == source_system,
            )
        )
    )
    activities = list(
        session.scalars(
            select(ActivityContext).where(
                ActivityContext.organisation_id == organisation_id,
                ActivityContext.source_system == source_system,
            )
        )
    )
    for snapshot in snapshots:
        engagement = ""
        internal = ""
        for activity in activities:
            if activity.opportunity_ref != snapshot.source_opportunity_id:
                continue
            stamp = activity.occurred_at or ""
            if activity.measure == "customer_engagement" and stamp >= engagement:
                engagement = stamp
            if activity.measure == "internal_activity" and stamp >= internal:
                internal = stamp
        if snapshot.last_customer_engagement_at == engagement and snapshot.last_internal_activity_at == internal:
            continue
        upsert_opportunity_snapshot(
            session,
            organisation_id=organisation_id,
            source_system=source_system,
            source_opportunity_id=snapshot.source_opportunity_id,
            fields={
                "display_name": snapshot.display_name,
                "customer_ref": snapshot.customer_ref,
                "stage": snapshot.stage,
                "stage_label": snapshot.stage_label,
                "owner_id": snapshot.owner_id,
                "owner_name": snapshot.owner_name,
                "owner_status": snapshot.owner_status,
                "value": snapshot.value,
                "currency": snapshot.currency,
                "close_date": snapshot.close_date,
                "last_customer_engagement_at": engagement,
                "last_internal_activity_at": internal,
                "last_progression_at": snapshot.last_progression_at,
                "last_record_update_at": snapshot.last_record_update_at,
                "outstanding_action_status": snapshot.outstanding_action_status,
                "coverage": snapshot.coverage,
                "summary": snapshot.summary,
            },
            trigger_event_id="activity-clocks",
        )


def apply_coverage(
    session: Session,
    organisation_id: str,
    coverage: dict,
    source_system: str = LIVE_HUBSPOT_SOURCE,
) -> None:
    _assert_processor_write(organisation_id, source_system)
    status = "complete" if _coverage_complete(coverage) else "incomplete"
    for snapshot in session.scalars(
        select(OpportunitySnapshot).where(
            OpportunitySnapshot.organisation_id == organisation_id,
            OpportunitySnapshot.source_system == source_system,
        )
    ):
        if snapshot.coverage == status:
            continue
        upsert_opportunity_snapshot(
            session,
            organisation_id=organisation_id,
            source_system=source_system,
            source_opportunity_id=snapshot.source_opportunity_id,
            fields={
                "display_name": snapshot.display_name,
                "customer_ref": snapshot.customer_ref,
                "stage": snapshot.stage,
                "stage_label": snapshot.stage_label,
                "owner_id": snapshot.owner_id,
                "owner_name": snapshot.owner_name,
                "owner_status": snapshot.owner_status,
                "value": snapshot.value,
                "currency": snapshot.currency,
                "close_date": snapshot.close_date,
                "last_customer_engagement_at": snapshot.last_customer_engagement_at,
                "last_internal_activity_at": snapshot.last_internal_activity_at,
                "last_progression_at": snapshot.last_progression_at,
                "last_record_update_at": snapshot.last_record_update_at,
                "outstanding_action_status": snapshot.outstanding_action_status,
                "coverage": status,
                "summary": snapshot.summary,
            },
            trigger_event_id="coverage",
        )
    for customer in session.scalars(
        select(CustomerContext).where(
            CustomerContext.organisation_id == organisation_id,
            CustomerContext.source_system == source_system,
        )
    ):
        customer.coverage = status
    session.flush()


def update_coverage(session: Session, organisation_id: str, coverage: dict) -> None:
    _update_coverage(session, organisation_id, coverage)


def _update_coverage(session: Session, organisation_id: str, coverage: dict) -> None:
    now = datetime.now(timezone.utc)
    for activity_type in (*HUBSPOT_ACTIVITY_TYPES, "owners", "pipelines"):
        row = session.scalars(
            select(HubSpotActivityCoverage).where(
                HubSpotActivityCoverage.organisation_id == organisation_id,
                HubSpotActivityCoverage.activity_type == activity_type,
            )
        ).first()
        info = coverage.get(activity_type) or {"available": False, "reason": "not read"}
        if row is None:
            row = HubSpotActivityCoverage(
                id=new_id("cov"),
                organisation_id=organisation_id,
                activity_type=activity_type,
                available=False,
                monitored=False,
                unavailable_reason="disconnected",
                last_success_at=None,
            )
            session.add(row)
        row.available = bool(info.get("available"))
        row.monitored = bool(info.get("available"))
        row.unavailable_reason = "" if row.available else (info.get("reason") or "unavailable")
        row.last_success_at = now if row.available else row.last_success_at
    session.flush()


def _assert_processor_write(organisation_id: str, source_system: str) -> None:
    if source_system == LIVE_HUBSPOT_SOURCE:
        assert_live_write(organisation_id, source_system)
        return
    if source_system == SYNTHETIC_HUBSPOT_SOURCE:
        assert_synthetic_write(organisation_id, source_system)
        return
    raise IsolationError(f"Source {source_system} cannot use the HubSpot-shaped processor.")


def _recompute_activity_clocks(session: Session, organisation_id: str) -> None:
    recompute_activity_clocks(session, organisation_id, LIVE_HUBSPOT_SOURCE)


def _apply_coverage(session: Session, organisation_id: str, coverage: dict) -> None:
    apply_coverage(session, organisation_id, coverage, LIVE_HUBSPOT_SOURCE)


def _source(session: Session, organisation_id: str) -> ContextSource:
    row = session.scalars(
        select(ContextSource).where(
            ContextSource.organisation_id == organisation_id,
            ContextSource.key == "hubspot",
        )
    ).first()
    if row is None:
        raise BatchError("HubSpot source is not registered.")
    return row


def _checkpoint(session: Session, organisation_id: str) -> SourceCheckpoint:
    row = session.scalars(
        select(SourceCheckpoint).where(
            SourceCheckpoint.organisation_id == organisation_id,
            SourceCheckpoint.source_key == "hubspot",
        )
    ).first()
    if row is None:
        raise BatchError("HubSpot checkpoint is missing.")
    return row


def _event_sort_key(event: dict) -> tuple[str, str, str]:
    ref = event.get("source_ref") if isinstance(event.get("source_ref"), dict) else {}
    return (
        str(event.get("modified_at") or ""),
        str(ref.get("object_type") or event.get("event_type") or ""),
        str(event.get("source_event_id") or ""),
    )


def _modified(row: dict) -> str:
    props = row.get("properties") or {}
    return str(props.get("hs_lastmodifieddate") or row.get("updatedAt") or "")


def _company_name(row: dict) -> str:
    props = row.get("properties") or {}
    return str(props.get("name") or row.get("id") or "")


def _first_association(row: dict, kind: str) -> str:
    associations = row.get("associations") or {}
    group = associations.get(kind) or {}
    if not isinstance(group, dict) or group.get("incomplete"):
        return ""
    results = group.get("results")
    if isinstance(results, list) and results:
        first = results[0]
        if isinstance(first, dict):
            return str(first.get("id") or first.get("toObjectId") or "")
    return ""
