"""Synthetic dashboard read models.

Every payload is scoped to org_synthetic. Helios and live rows are never mixed
into these totals, tables, or recommendations. Deterministic monitoring findings are stored on org_synthetic and shown here.
This module presents stored synthetic snapshots, activity, matches,
discrepancies, review recommendations, and monitoring findings.
"""

from __future__ import annotations

import json
from sqlalchemy import select
from sqlalchemy.orm import Session

from watson.db.models import (
    ActivityContext,
    ContextSource,
    CustomerContext,
    OpportunityLink,
    OpportunitySnapshot,
    OpportunitySnapshotHistory,
    Recommendation,
    SourceCheckpoint,
    SyncRun,
    SyntheticDiscrepancy,
    SyntheticExcelExtract,
    SyntheticSourceChange,
)
from watson.seed.synthetic_excel import VERSIONS
from watson.seed.synthetic_hubspot import CONTACTS
from watson.services.isolation import IsolationError
from watson.services.synthetic import ensure_synthetic_environment, read_synthetic_timeline
from watson.services.synthetic_monitor import (
    findings_for_opportunity,
    list_synthetic_findings,
    run_synthetic_monitoring,
)
from watson.services.synthetic_today_actions import assemble_today_actions
from watson.services.synthetic_timeline import _demonstration_loaded
from watson.tenant import (
    SYNTHETIC_DATA_ORIGIN,
    SYNTHETIC_EXCEL_SOURCE,
    SYNTHETIC_HUBSPOT_SOURCE,
    SYNTHETIC_ORG_ID,
)

CLOSED = frozenset({"closed won", "closedwon", "closed lost", "closedlost"})
MATCH_CONFIDENCE = {
    "strong": "High. Exact unique HubSpot deal id.",
    "confirmed": "Confirmed by a person after a name suggestion.",
    "suggested": "Suggestion only. Similar names are not a match until confirmed.",
    "rejected": "Rejected suggestion. The rows stay unmatched.",
    "conflict": "Conflict. The HubSpot deal id is duplicated.",
    "unmatched": "Unmatched. No reliable shared identity.",
}


def synthetic_shell(session: Session) -> dict:
    ensure_synthetic_environment(session)
    timeline = read_synthetic_timeline(session)
    loaded = _demonstration_loaded(session)
    version = timeline.workbook_version or ""
    meta = VERSIONS.get(version) or {}
    return {
        "organisation_id": SYNTHETIC_ORG_ID,
        "data_origin": SYNTHETIC_DATA_ORIGIN,
        "environment": "synthetic",
        "label": "Synthetic Sales Environment",
        "loaded": loaded,
        "current_date": timeline.current_date.isoformat(),
        "start_date": timeline.start_date.isoformat(),
        "workbook_version": version,
        "workbook_label": str(meta.get("label") or ""),
        "real_clock_note": "The synthetic date is independent of the real system clock.",
        "disclaimer": (
            "Synthetic Sales Environment. Fictional HubSpot and Excel records only. "
            "Helios and live HubSpot data are not shown here. "
            "The real system clock is unchanged."
        ),
        "empty_message": (
            "The synthetic portfolio is not loaded. Start the demonstration to load "
            "the fictional HubSpot pack and Excel workbook."
        ),
    }


def synthetic_today(session: Session, settings=None) -> dict:
    shell = synthetic_shell(session)
    if not shell["loaded"]:
        return {
            **shell,
            "question": "What should I do today to move my opportunities forward?",
            "control_note": (
                "Sales OS recommends and organises this work. It does not contact the customer "
                "or change HubSpot or Excel."
            ),
            "actions": [],
            "groups": [],
            "ai_used": False,
            "ai_state": "unavailable",
            "ai_message": "No local model ran. The short prioritised list is shown from stored evidence.",
            "remaining_count": 0,
            "remaining_note": "",
        }
    run_synthetic_monitoring(session)
    assembled = assemble_today_actions(session)
    if settings is None:
        from watson.services.synthetic_today_ai import AI_LIMIT, visible_today_actions

        visible = visible_today_actions(session, assembled)
        actions = visible[:AI_LIMIT]
        remaining = max(0, len(visible) - len(actions))
        return {
            **shell,
            **assembled,
            "actions": actions,
            "groups": [
                {"id": group_id, "label": label, "items": [row for row in actions if row["group"] == group_id]}
                for group_id, label in (("overdue", "Overdue"), ("do_today", "Do today"), ("needs_decision", "Needs a decision"))
                if any(row["group"] == group_id for row in actions)
            ],
            "ai_used": False,
            "ai_state": "unavailable",
            "ai_message": "No local model ran. The short prioritised list is shown from stored evidence.",
            "remaining_count": remaining,
            "remaining_note": (
                f"{remaining} further recommended action{'' if remaining == 1 else 's'} "
                f"{'is' if remaining == 1 else 'are'} on the opportunity detail."
                if remaining
                else ""
            ),
        }
    from watson.services.synthetic_today_ai import refine_today_list

    return {**shell, **refine_today_list(session, settings, assembled)}


def synthetic_activity(session: Session, *, measure: str = "", source: str = "") -> dict:
    shell = synthetic_shell(session)
    if not shell["loaded"]:
        return {**shell, "items": [], "filters": {"measure": measure, "source": source}}
    rows = list(
        session.scalars(
            select(ActivityContext)
            .where(ActivityContext.organisation_id == SYNTHETIC_ORG_ID)
            .order_by(ActivityContext.occurred_at.desc())
        )
    )
    items = [_activity_payload(row) for row in rows]
    if measure:
        items = [row for row in items if row["measure"] == measure]
    if source:
        items = [row for row in items if row["source_system"] == source]
    return {**shell, "items": items, "filters": {"measure": measure, "source": source}}


def synthetic_opportunities(
    session: Session,
    *,
    q: str = "",
    stage: str = "",
    owner: str = "",
    match_state: str = "",
    source: str = "",
    scope: str = "open",
) -> dict:
    shell = synthetic_shell(session)
    if not shell["loaded"]:
        return {**shell, "items": [], "filters": _opportunity_filters()}
    items = _opportunity_rows(session)
    if scope != "all":
        items = [row for row in items if not row["closed"]]
    if q:
        needle = q.lower()
        items = [
            row
            for row in items
            if needle in row["name"].lower() or needle in row["company_name"].lower()
        ]
    if stage:
        items = [row for row in items if (row["stage"] or "").lower() == stage.lower()]
    if owner:
        items = [row for row in items if owner.lower() in (row["owner"] or "").lower()]
    if match_state:
        items = [row for row in items if row["match_state"] == match_state]
    if source == "hubspot":
        items = [row for row in items if row["hubspot"]]
    elif source == "excel":
        items = [row for row in items if row["excel"]]
    elif source == "hubspot_only":
        items = [row for row in items if row["hubspot"] and not row["excel"]]
    elif source == "excel_only":
        items = [row for row in items if row["excel"] and not row["hubspot"]]
    return {**shell, "items": items, "filters": _opportunity_filters(session)}


def synthetic_opportunity_detail(session: Session, opportunity_id: str) -> dict:
    shell = synthetic_shell(session)
    if not shell["loaded"]:
        raise IsolationError(shell["empty_message"])
    run_synthetic_monitoring(session)
    rows = _opportunity_rows(session)
    match = next(
        (
            row
            for row in rows
            if opportunity_id in {row["id"], row["hubspot_ref"], row["excel_ref"]}
            or opportunity_id.replace("%3A", ":") == row["id"]
        ),
        None,
    )
    if match is None:
        raise IsolationError("That synthetic opportunity is not in the loaded portfolio.")
    hubspot_ref = match["hubspot_ref"]
    excel_ref = match["excel_ref"]
    return {
        **shell,
        "opportunity": match,
        "hubspot": _hubspot_snapshot(session, hubspot_ref) if hubspot_ref else None,
        "excel": _excel_extract(session, excel_ref) if excel_ref else None,
        "match": {
            "state": match["match_state"],
            "rule_id": match["rule_id"],
            "confidence": MATCH_CONFIDENCE.get(match["match_state"], MATCH_CONFIDENCE["unmatched"]),
            "evidence": match["match_evidence"],
            "hubspot_ref": hubspot_ref,
            "excel_ref": excel_ref,
        },
        "discrepancies": [
            _discrepancy_payload(row)
            for row in _open_discrepancies(session)
            if (hubspot_ref and row.hubspot_ref == hubspot_ref) or (excel_ref and row.excel_ref == excel_ref)
        ],
        "history": _history(session, hubspot_ref, excel_ref),
        "changes": _with_opportunity_names(
            [
                row
                for row in _source_changes(session)
                if row["opportunity_ref"] in {hubspot_ref, excel_ref}
            ],
            _opportunity_names(rows),
        ),
        "activity": [
            _activity_payload(row)
            for row in session.scalars(
                select(ActivityContext)
                .where(ActivityContext.organisation_id == SYNTHETIC_ORG_ID)
                .order_by(ActivityContext.occurred_at.desc())
            )
            if row.opportunity_ref in {hubspot_ref, excel_ref} and row.opportunity_ref
        ],
        "recommendations": _with_opportunity_names(
            [
                row
                for row in _recommendations(session)
                if row["opportunity_ref"] in {hubspot_ref, excel_ref, match["id"]}
            ],
            _opportunity_names(rows),
        ),
        "findings": findings_for_opportunity(session, {hubspot_ref, excel_ref, match["id"]} - {""}),
        "recommended_actions": _recommended_actions_for(session, {hubspot_ref, excel_ref, match["id"]} - {""}),
        "review_note": "Neither HubSpot nor Excel is treated as automatically correct.",
    }


def _recommended_actions_for(session: Session, refs: set[str]) -> list[dict]:
    from watson.services.synthetic_today_ai import actions_for_opportunity

    assembled = assemble_today_actions(session)
    return actions_for_opportunity(session, assembled, refs)


def synthetic_customers(session: Session, *, q: str = "") -> dict:
    shell = synthetic_shell(session)
    if not shell["loaded"]:
        return {**shell, "items": []}
    items = _customer_rows(session)
    if q:
        needle = q.lower()
        items = [row for row in items if needle in row["name"].lower()]
    return {**shell, "items": items}


def synthetic_customer_detail(session: Session, customer_id: str) -> dict:
    shell = synthetic_shell(session)
    if not shell["loaded"]:
        raise IsolationError(shell["empty_message"])
    customer = next((row for row in _customer_rows(session) if row["id"] == customer_id), None)
    if customer is None:
        raise IsolationError("That synthetic customer is not in the loaded portfolio.")
    opportunities = [
        row
        for row in _opportunity_rows(session)
        if row["customer_id"] == customer_id or row["company_name"] == customer["name"]
    ]
    opportunity_refs = {
        ref
        for row in opportunities
        for ref in (row["id"], row["hubspot_ref"], row["excel_ref"])
        if ref
    }
    activity = [
        _activity_payload(row)
        for row in session.scalars(
            select(ActivityContext)
            .where(ActivityContext.organisation_id == SYNTHETIC_ORG_ID)
            .order_by(ActivityContext.occurred_at.desc())
        )
        if row.customer_ref == customer_id or row.opportunity_ref in opportunity_refs
    ]
    return {
        **shell,
        "customer": customer,
        "contacts": _contacts_for(customer),
        "opportunities": opportunities,
        "activity": activity,
    }


def synthetic_insights(session: Session) -> dict:
    shell = synthetic_shell(session)
    if not shell["loaded"]:
        return {
            **shell,
            "discrepancies": [],
            "risks": [],
            "findings": [],
            "changes": [],
            "recommendations": [],
            "note": "",
        }
    run_synthetic_monitoring(session)
    names = _opportunity_names(_opportunity_rows(session))
    findings = list_synthetic_findings(session)
    discrepancies = [_discrepancy_payload(row) for row in _open_discrepancies(session)]
    return {
        **shell,
        "discrepancies": [
            {**row, "opportunity_name": names.get(row["hubspot_ref"] or row["excel_ref"], row["hubspot_ref"] or row["excel_ref"])}
            for row in discrepancies
            if _insight_discrepancy(row)
        ],
        "field_discrepancy_count": sum(1 for row in discrepancies if not _insight_discrepancy(row)),
        "risks": [],
        "findings": findings,
        "changes": _with_opportunity_names(_source_changes(session), names),
        "recommendations": _with_opportunity_names(_recommendations(session), names),
        "note": (
            "Insights is a support view. The daily to-do list is on Today. "
            "Material discrepancies, source changes, and review history stay here. "
            "Field-level differences stay on the opportunity detail. Neither source is marked correct."
        ),
    }


def synthetic_monitoring(session: Session, *, include_resolved: bool = False) -> dict:
    shell = synthetic_shell(session)
    if not shell["loaded"]:
        return {**shell, "findings": [], "open": 0, "resolved": 0}
    run_synthetic_monitoring(session)
    findings = list_synthetic_findings(session, include_resolved=include_resolved)
    open_findings = [row for row in findings if row["status"] != "resolved"]
    return {
        **shell,
        "findings": findings,
        "open": len(open_findings),
        "resolved": sum(1 for row in list_synthetic_findings(session, include_resolved=True) if row["status"] == "resolved"),
        "surfaced": sum(1 for row in open_findings if row["surface"]),
    }


def synthetic_crm_updates(session: Session) -> dict:
    shell = synthetic_shell(session)
    if not shell["loaded"]:
        return {**shell, "items": []}
    items = []
    for change in _with_opportunity_names(_source_changes(session), _opportunity_names(_opportunity_rows(session))):
        items.append(
            {
                **change,
                "kind": "record_change",
                "engagement_note": "This is a source-record update. It is not customer engagement.",
            }
        )
    return {**shell, "items": items}


def synthetic_status(session: Session) -> dict:
    shell = synthetic_shell(session)
    sources = []
    for key in (SYNTHETIC_HUBSPOT_SOURCE, SYNTHETIC_EXCEL_SOURCE):
        source = session.scalars(
            select(ContextSource).where(
                ContextSource.organisation_id == SYNTHETIC_ORG_ID,
                ContextSource.key == key,
            )
        ).first()
        checkpoint = session.scalars(
            select(SourceCheckpoint).where(
                SourceCheckpoint.organisation_id == SYNTHETIC_ORG_ID,
                SourceCheckpoint.source_key == key,
            )
        ).first()
        last_run = session.scalars(
            select(SyncRun)
            .where(SyncRun.organisation_id == SYNTHETIC_ORG_ID, SyncRun.source_key == key)
            .order_by(SyncRun.started_at.desc())
        ).first()
        sources.append(
            {
                "key": key,
                "name": source.name if source else key,
                "status": source.status if source else "not_loaded",
                "records_processed": source.records_processed if source else 0,
                "last_success_at": source.last_success_at.isoformat() if source and source.last_success_at else "",
                "last_error": source.last_error if source else "",
                "checkpoint": checkpoint.cursor if checkpoint else "",
                "last_run": last_run.message if last_run else "",
            }
        )
    extracts = list(
        session.scalars(
            select(SyntheticExcelExtract).where(SyntheticExcelExtract.organisation_id == SYNTHETIC_ORG_ID)
        )
    )
    warning_count = 0
    warning_rows = 0
    for extract in extracts:
        warnings = json.loads(extract.validation_warnings or "[]")
        warning_count += len(warnings)
        if warnings:
            warning_rows += 1
    links = list(
        session.scalars(select(OpportunityLink).where(OpportunityLink.organisation_id == SYNTHETIC_ORG_ID))
    )
    return {
        **shell,
        "sources": sources,
        "excel_warning_count": warning_count,
        "excel_warning_rows": warning_rows,
        "matching": {
            "strong": sum(1 for row in links if row.match_state == "strong"),
            "suggested": sum(1 for row in links if row.match_state == "suggested"),
            "confirmed": sum(1 for row in links if row.match_state == "confirmed"),
            "conflict": sum(1 for row in links if row.match_state == "conflict"),
            "unmatched": sum(1 for row in links if row.match_state == "unmatched"),
        },
        "hubspot_connected": False,
        "onedrive_connected": False,
        "graph_connected": False,
        "live_hidden": True,
        "processing_note": "Synthetic HubSpot and Excel are local fictional sources. No HubSpot, OneDrive, or Microsoft Graph connection is used.",
    }


def _opportunity_rows(session: Session) -> list[dict]:
    hubspot = {
        row.source_opportunity_id: row
        for row in session.scalars(
            select(OpportunitySnapshot).where(
                OpportunitySnapshot.organisation_id == SYNTHETIC_ORG_ID,
                OpportunitySnapshot.source_system == SYNTHETIC_HUBSPOT_SOURCE,
            )
        )
    }
    excel = {
        row.excel_opportunity_id: row
        for row in session.scalars(
            select(SyntheticExcelExtract).where(SyntheticExcelExtract.organisation_id == SYNTHETIC_ORG_ID)
        )
    }
    customers = {
        row.source_customer_id: row.display_name
        for row in session.scalars(
            select(CustomerContext).where(
                CustomerContext.organisation_id == SYNTHETIC_ORG_ID,
                CustomerContext.source_system == SYNTHETIC_HUBSPOT_SOURCE,
            )
        )
    }
    links = list(
        session.scalars(select(OpportunityLink).where(OpportunityLink.organisation_id == SYNTHETIC_ORG_ID))
    )
    used_hubspot = set()
    used_excel = set()
    rows = []
    for link in links:
        hs = hubspot.get(link.hubspot_ref) if link.hubspot_ref else None
        xl = excel.get(link.excel_ref) if link.excel_ref else None
        if hs:
            used_hubspot.add(hs.source_opportunity_id)
        if xl:
            used_excel.add(xl.excel_opportunity_id)
        rows.append(_pair_payload(link, hs, xl, customers))
    for snapshot in hubspot.values():
        if snapshot.source_opportunity_id not in used_hubspot:
            rows.append(_pair_payload(None, snapshot, None, customers))
    for extract in excel.values():
        if extract.excel_opportunity_id not in used_excel:
            rows.append(_pair_payload(None, None, extract, customers))
    rows.sort(key=lambda row: (row["company_name"], row["name"]))
    return rows


def _pair_payload(link, hubspot, excel, customers: dict[str, str]) -> dict:
    hubspot_ref = hubspot.source_opportunity_id if hubspot else (link.hubspot_ref if link else "")
    excel_ref = excel.excel_opportunity_id if excel else (link.excel_ref if link else "")
    name = (hubspot.display_name if hubspot else "") or (excel.opportunity_name if excel else "") or hubspot_ref or excel_ref
    company = ""
    customer_id = ""
    if hubspot:
        customer_id = hubspot.customer_ref
        company = customers.get(hubspot.customer_ref, hubspot.customer_ref)
    elif excel:
        company = excel.company_name
        customer_id = f"excel:{excel.company_name}"
    stage = (hubspot.stage_label or hubspot.stage) if hubspot else (excel.stage if excel else "")
    value = hubspot.value if hubspot else (excel.deal_value if excel else "")
    owner = hubspot.owner_name if hubspot else (excel.owner if excel else "")
    close_date = hubspot.close_date if hubspot else (excel.close_date if excel else "")
    match_state = link.match_state if link else "unmatched"
    return {
        "id": f"{hubspot_ref or '-'}::{excel_ref or '-'}",
        "name": name,
        "company_name": company,
        "customer_id": customer_id,
        "hubspot_ref": hubspot_ref,
        "excel_ref": excel_ref,
        "hubspot": bool(hubspot),
        "excel": bool(excel),
        "source_label": _source_label(bool(hubspot), bool(excel)),
        "stage": stage,
        "excel_stage": excel.stage if excel else "",
        "value": value,
        "excel_value": excel.deal_value if excel else "",
        "currency": (hubspot.currency if hubspot else "") or (excel.currency if excel else "GBP"),
        "owner": owner,
        "excel_owner": excel.owner if excel else "",
        "close_date": close_date,
        "excel_close_date": excel.close_date if excel else "",
        "closed": (stage or "").strip().lower() in CLOSED,
        "match_state": match_state,
        "rule_id": link.rule_id if link else "",
        "match_evidence": link.evidence if link else "",
        "match_confidence": MATCH_CONFIDENCE.get(match_state, MATCH_CONFIDENCE["unmatched"]),
        "last_customer_engagement_at": hubspot.last_customer_engagement_at if hubspot else "",
        "last_internal_activity_at": hubspot.last_internal_activity_at if hubspot else "",
        "last_progression_at": hubspot.last_progression_at if hubspot else "",
        "last_record_update_at": hubspot.last_record_update_at if hubspot else "",
        "outstanding_action_status": hubspot.outstanding_action_status if hubspot else "",
        "coverage": hubspot.coverage if hubspot else (excel.validation_status if excel else "incomplete"),
        "data_origin": SYNTHETIC_DATA_ORIGIN,
    }


def _customer_rows(session: Session) -> list[dict]:
    rows = []
    seen_names = set()
    for customer in session.scalars(
        select(CustomerContext).where(
            CustomerContext.organisation_id == SYNTHETIC_ORG_ID,
            CustomerContext.source_system == SYNTHETIC_HUBSPOT_SOURCE,
        )
    ):
        seen_names.add(customer.display_name)
        rows.append(
            {
                "id": customer.source_customer_id,
                "name": customer.display_name,
                "summary": customer.relationship_summary,
                "coverage": customer.coverage,
                "source_system": SYNTHETIC_HUBSPOT_SOURCE,
                "excel_only": False,
                "data_origin": SYNTHETIC_DATA_ORIGIN,
            }
        )
    for extract in session.scalars(
        select(SyntheticExcelExtract).where(SyntheticExcelExtract.organisation_id == SYNTHETIC_ORG_ID)
    ):
        if extract.company_name and extract.company_name not in seen_names:
            seen_names.add(extract.company_name)
            rows.append(
                {
                    "id": f"excel:{extract.company_name}",
                    "name": extract.company_name,
                    "summary": "Excel-only company. No synthetic HubSpot company record is stored.",
                    "coverage": "excel_only",
                    "source_system": SYNTHETIC_EXCEL_SOURCE,
                    "excel_only": True,
                    "data_origin": SYNTHETIC_DATA_ORIGIN,
                    "open_count": 0,
                    "opportunity_count": 0,
                    "pipeline": 0,
                }
            )
    opportunities = _opportunity_rows(session)
    for row in rows:
        related = [item for item in opportunities if item["customer_id"] == row["id"] or item["company_name"] == row["name"]]
        open_related = [item for item in related if not item["closed"]]
        row["open_count"] = len(open_related)
        row["opportunity_count"] = len(related)
        row["pipeline"] = _pipeline_value(open_related)
    rows.sort(key=lambda row: row["name"])
    return rows


def _contacts_for(customer: dict) -> list[dict]:
    if customer.get("excel_only"):
        return []
    contacts = []
    for contact in CONTACTS:
        if contact["company"] != customer["id"]:
            continue
        contacts.append(
            {
                "id": contact["id"],
                "name": f"{contact['firstname']} {contact['lastname']}".strip(),
                "role": contact["role"],
                "deal_ref": contact["deal"],
                "source_system": SYNTHETIC_HUBSPOT_SOURCE,
            }
        )
    return contacts


def _hubspot_snapshot(session: Session, opportunity_id: str) -> dict | None:
    row = session.scalars(
        select(OpportunitySnapshot).where(
            OpportunitySnapshot.organisation_id == SYNTHETIC_ORG_ID,
            OpportunitySnapshot.source_system == SYNTHETIC_HUBSPOT_SOURCE,
            OpportunitySnapshot.source_opportunity_id == opportunity_id,
        )
    ).first()
    if row is None:
        return None
    return {
        "source_system": SYNTHETIC_HUBSPOT_SOURCE,
        "source_label": "Synthetic HubSpot",
        "id": row.source_opportunity_id,
        "name": row.display_name,
        "stage": row.stage_label or row.stage,
        "value": row.value,
        "currency": row.currency,
        "owner": row.owner_name,
        "close_date": row.close_date,
        "last_customer_engagement_at": row.last_customer_engagement_at,
        "last_internal_activity_at": row.last_internal_activity_at,
        "last_progression_at": row.last_progression_at,
        "last_record_update_at": row.last_record_update_at,
        "outstanding_action_status": row.outstanding_action_status,
        "coverage": row.coverage,
        "summary": row.summary,
    }


def _excel_extract(session: Session, excel_id: str) -> dict | None:
    row = session.scalars(
        select(SyntheticExcelExtract).where(
            SyntheticExcelExtract.organisation_id == SYNTHETIC_ORG_ID,
            SyntheticExcelExtract.excel_opportunity_id == excel_id,
        )
    ).first()
    if row is None:
        return None
    return {
        "source_system": SYNTHETIC_EXCEL_SOURCE,
        "source_label": "Synthetic Excel",
        "id": row.excel_opportunity_id,
        "hubspot_deal_id": row.hubspot_deal_id,
        "name": row.opportunity_name,
        "company_name": row.company_name,
        "stage": row.stage,
        "value": row.deal_value,
        "currency": row.currency,
        "owner": row.owner,
        "probability": row.probability,
        "close_date": row.close_date,
        "forecast_category": row.forecast_category,
        "last_contact_date": row.last_contact_date,
        "next_step": row.next_step,
        "follow_up_date": row.follow_up_date,
        "commercial_notes": row.commercial_notes,
        "workbook_version": row.workbook_version,
        "validation_status": row.validation_status,
        "validation_warnings": json.loads(row.validation_warnings or "[]"),
        "source_row_ref": row.source_row_ref,
    }


def _history(session: Session, hubspot_ref: str, excel_ref: str) -> list[dict]:
    refs = [item for item in (hubspot_ref, excel_ref) if item]
    if not refs:
        return []
    rows = list(
        session.scalars(
            select(OpportunitySnapshotHistory)
            .where(
                OpportunitySnapshotHistory.organisation_id == SYNTHETIC_ORG_ID,
                OpportunitySnapshotHistory.source_opportunity_id.in_(refs),
            )
            .order_by(OpportunitySnapshotHistory.recorded_at.desc())
        )
    )
    return [
        {
            "id": row.id,
            "source_system": row.source_system,
            "opportunity_ref": row.source_opportunity_id,
            "stage": row.stage_label or row.stage,
            "value": row.value,
            "close_date": row.close_date,
            "recorded_at": row.recorded_at.isoformat() if row.recorded_at else "",
            "trigger_event_id": row.trigger_event_id,
        }
        for row in rows
    ]


def _activity_payload(row: ActivityContext) -> dict:
    measure = row.measure or "unknown"
    return {
        "id": row.id,
        "source_event_id": row.source_event_id,
        "occurred_at": row.occurred_at,
        "event_type": row.event_type,
        "measure": measure,
        "measure_label": _measure_label(measure),
        "customer_ref": row.customer_ref,
        "opportunity_ref": row.opportunity_ref,
        "summary": row.summary,
        "source_system": row.source_system,
        "source_label": "Synthetic HubSpot" if row.source_system == SYNTHETIC_HUBSPOT_SOURCE else "Synthetic Excel",
        "source_reference": row.source_reference,
        "data_origin": SYNTHETIC_DATA_ORIGIN,
    }


def _measure_label(measure: str) -> str:
    return {
        "customer_engagement": "Customer engagement",
        "internal_activity": "Internal sales activity",
        "record_update": "Record update",
        "progression": "Progression",
        "unknown": "Unknown",
        "unverified": "Unverified",
    }.get(measure, measure.replace("_", " "))


def _discrepancy_payload(row: SyntheticDiscrepancy) -> dict:
    return {
        "id": row.id,
        "identity_key": row.identity_key,
        "hubspot_ref": row.hubspot_ref,
        "excel_ref": row.excel_ref,
        "field_name": row.field_name,
        "hubspot_value": row.hubspot_value,
        "excel_value": row.excel_value,
        "what_differs": row.field_name,
        "why_it_matters": row.why_it_matters,
        "review_action": row.review_action,
        "supporting_evidence": row.supporting_evidence,
        "facts": row.facts,
        "possible_explanations": row.possible_explanations,
        "status": row.status,
        "neither_source_correct": True,
    }


def _open_discrepancies(session: Session) -> list[SyntheticDiscrepancy]:
    return list(
        session.scalars(
            select(SyntheticDiscrepancy).where(
                SyntheticDiscrepancy.organisation_id == SYNTHETIC_ORG_ID,
                SyntheticDiscrepancy.status != "resolved",
            )
        )
    )


def _opportunity_names(rows: list[dict]) -> dict[str, str]:
    names = {}
    for row in rows:
        for ref in (row["id"], row["hubspot_ref"], row["excel_ref"]):
            if ref:
                names[ref] = row["name"] or ref
    return names


def _with_opportunity_names(items: list[dict], names: dict[str, str]) -> list[dict]:
    labelled = []
    for item in items:
        labelled.append({**item, "opportunity_name": names.get(item.get("opportunity_ref", ""), item.get("opportunity_ref", ""))})
    return labelled


def _recommendations(session: Session) -> list[dict]:
    rows = list(
        session.scalars(
            select(Recommendation).where(
                Recommendation.organisation_id == SYNTHETIC_ORG_ID,
                Recommendation.data_origin == SYNTHETIC_DATA_ORIGIN,
            )
        )
    )
    items = []
    for row in rows:
        text = row.current_text or ""
        items.append(
            {
                "id": row.id,
                "opportunity_ref": row.opportunity_ref,
                "customer_ref": row.customer_ref,
                "text": text,
                "facts": _extract_clause(text, "Facts:"),
                "possible_explanations": _extract_clause(text, "Possible explanations:"),
                "review_next": _extract_clause(text, "Review next:"),
                "why_it_matters": _extract_clause(text, "Why it matters:"),
                "evidence_ids": row.evidence_ids,
                "data_origin": row.data_origin,
                "status": row.status,
            }
        )
    return items


def _source_changes(session: Session) -> list[dict]:
    rows = list(
        session.scalars(
            select(SyntheticSourceChange)
            .where(SyntheticSourceChange.organisation_id == SYNTHETIC_ORG_ID)
            .order_by(SyntheticSourceChange.changed_at.desc())
        )
    )
    return [
        {
            "id": row.id,
            "source_system": row.source_system,
            "source_label": "Synthetic HubSpot" if row.source_system == SYNTHETIC_HUBSPOT_SOURCE else "Synthetic Excel",
            "opportunity_ref": row.opportunity_ref,
            "field_name": row.field_name,
            "previous_value": row.previous_value,
            "current_value": row.current_value,
            "changed_at": row.changed_at,
            "workbook_version": row.workbook_version,
            "evidence": row.evidence,
        }
        for row in rows
    ]


def _opportunity_filters(session: Session | None = None) -> dict:
    if session is None:
        return {"stages": [], "owners": [], "match_states": []}
    rows = _opportunity_rows(session)
    return {
        "stages": sorted({row["stage"] for row in rows if row["stage"]}),
        "owners": sorted({row["owner"] for row in rows if row["owner"]}),
        "match_states": sorted({row["match_state"] for row in rows if row["match_state"]}),
    }


def _pipeline_value(rows: list[dict]) -> int:
    total = 0
    for row in rows:
        try:
            total += int(float(row["value"]))
        except (TypeError, ValueError):
            continue
    return total


INSIGHT_DISCREPANCY_FIELDS = frozenset(
    {
        "deal_value",
        "stage",
        "close_date",
        "closed_status",
        "match_unconfirmed",
        "hubspot_only",
        "excel_only",
    }
)


def _insight_discrepancy(row: dict) -> bool:
    field = row.get("field_name") or ""
    if field in INSIGHT_DISCREPANCY_FIELDS:
        return True
    if field.endswith("_only_change"):
        text = " ".join(
            [
                row.get("facts") or "",
                row.get("possible_explanations") or "",
                row.get("why_it_matters") or "",
                row.get("supporting_evidence") or "",
            ]
        ).lower()
        return any(token in text for token in ("deal_value", "stage", "close_date", "value"))
    return False


def _attention_from_findings(findings: list[dict]) -> list[dict]:
    items = []
    for row in findings:
        if row["category"] not in {"risk", "overdue", "warning"}:
            continue
        items.append(
            {
                "id": row["id"],
                "label": f"{row['opportunity_name']}: {row['kind'].replace('_', ' ')}",
                "detail": row["what_happened"],
                "category": row["category"],
                "opportunity_ref": row["opportunity_ref"],
            }
        )
    return items


def _empty_totals() -> dict:
    return {
        "open_count": 0,
        "hubspot_open": 0,
        "excel_open": 0,
        "pipeline": 0,
        "discrepancies": 0,
        "suggested_matches": 0,
        "unmatched": 0,
    }


def _source_label(hubspot: bool, excel: bool) -> str:
    if hubspot and excel:
        return "HubSpot and Excel"
    if hubspot:
        return "HubSpot only"
    if excel:
        return "Excel only"
    return "Unmatched"


def _extract_clause(text: str, label: str) -> str:
    if label not in text:
        return ""
    rest = text.split(label, 1)[1].strip()
    for stop in ("What differs:", "HubSpot value:", "Excel value:", "Supporting source", "Why it matters:", "Review next:", "Facts:", "Possible explanations:", "Neither source"):
        if stop != label and stop in rest:
            rest = rest.split(stop, 1)[0].strip()
    return rest
