"""Deterministic synthetic monitoring.

Findings are written only to org_synthetic. The engine uses the synthetic date,
the four clocks, activity coverage, matching, and stored discrepancies. It does
not call HubSpot, Excel, OneDrive, Graph, or a local AI model. It does not mark
either source correct, and it does not invent evidence.
"""

from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from watson.db.models import (
    ActivityContext,
    ContextSource,
    HubSpotActivityCoverage,
    MonitorFinding,
    OpportunityLink,
    OpportunitySnapshot,
    SyntheticDiscrepancy,
    SyntheticExcelExtract,
    SyntheticSourceChange,
)
from watson.seed.synthetic_hubspot import ACTIVITIES
from watson.services.audit import new_id
from watson.services.isolation import IsolationError, assert_data_origin
from watson.services.synthetic import read_synthetic_timeline
from watson.tenant import (
    SYNTHETIC_DATA_ORIGIN,
    SYNTHETIC_EXCEL_SOURCE,
    SYNTHETIC_HUBSPOT_SOURCE,
    SYNTHETIC_ORG_ID,
)

STALE_DAYS = 14
APPROACHING_DAYS = 14
CLOSED = frozenset({"closed won", "closedwon", "closed lost", "closedlost"})
MATERIAL_FIELDS = frozenset({"value", "deal_value", "stage", "close_date"})
TASKS = {row["id"]: row for row in ACTIVITIES if row["kind"] == "tasks"}
ACTIVITY_TYPES = ("notes", "emails", "calls", "meetings", "tasks")


def run_synthetic_monitoring(session: Session) -> dict:
    """Assess the loaded synthetic portfolio and store findings on org_synthetic."""
    timeline = read_synthetic_timeline(session)
    if timeline.organisation_id != SYNTHETIC_ORG_ID or timeline.data_origin != SYNTHETIC_DATA_ORIGIN:
        raise IsolationError("Synthetic monitoring writes stay on org_synthetic.")
    assert_data_origin(SYNTHETIC_ORG_ID, SYNTHETIC_DATA_ORIGIN)
    as_of = timeline.current_date
    as_of_text = as_of.isoformat()
    if not _demonstration_loaded(session):
        return {"ok": True, "loaded": False, "findings": [], "open": 0, "resolved": 0}
    drafts = _draft_findings(session, as_of)
    seen = set()
    now = datetime.now(timezone.utc)
    for draft in drafts:
        seen.add(draft["identity_key"])
        _upsert_finding(session, draft, as_of_text, now)
    for row in _org_findings(session):
        if row.identity_key in seen or row.status == "resolved":
            continue
        row.status = "resolved"
        row.surface = True
        row.resolved_date = as_of_text
        row.last_seen_date = as_of_text
        row.updated_at = now
        row.what_happened = (
            f"{row.what_happened} This finding is resolved on synthetic date {as_of_text} "
            "because the earlier circumstances are no longer present."
        ).strip()
    session.flush()
    open_rows = [row for row in _org_findings(session) if row.status != "resolved"]
    return {
        "ok": True,
        "loaded": True,
        "organisation_id": SYNTHETIC_ORG_ID,
        "data_origin": SYNTHETIC_DATA_ORIGIN,
        "current_date": as_of_text,
        "open": len(open_rows),
        "resolved": sum(1 for row in _org_findings(session) if row.status == "resolved"),
        "surfaced": sum(1 for row in open_rows if row.surface),
    }


def list_synthetic_findings(session: Session, *, include_resolved: bool = False) -> list[dict]:
    rows = _org_findings(session)
    if not include_resolved:
        rows = [row for row in rows if row.status != "resolved"]
    rows.sort(key=lambda row: (_category_rank(row.category), row.opportunity_name, row.kind))
    return [_finding_payload(row) for row in rows]


def findings_for_opportunity(session: Session, refs: set[str]) -> list[dict]:
    return [
        item
        for item in list_synthetic_findings(session, include_resolved=True)
        if item["opportunity_ref"] in refs
    ]


def _demonstration_loaded(session: Session) -> bool:
    hubspot = session.scalars(
        select(ContextSource).where(
            ContextSource.organisation_id == SYNTHETIC_ORG_ID,
            ContextSource.key == SYNTHETIC_HUBSPOT_SOURCE,
        )
    ).first()
    excel = session.scalars(
        select(ContextSource).where(
            ContextSource.organisation_id == SYNTHETIC_ORG_ID,
            ContextSource.key == SYNTHETIC_EXCEL_SOURCE,
        )
    ).first()
    return bool(hubspot and excel and hubspot.status == "loaded" and excel.status == "loaded")


def _draft_findings(session: Session, as_of: date) -> list[dict]:
    snapshots = {
        row.source_opportunity_id: row
        for row in session.scalars(
            select(OpportunitySnapshot).where(
                OpportunitySnapshot.organisation_id == SYNTHETIC_ORG_ID,
                OpportunitySnapshot.source_system == SYNTHETIC_HUBSPOT_SOURCE,
            )
        )
    }
    extracts = {
        row.excel_opportunity_id: row
        for row in session.scalars(
            select(SyntheticExcelExtract).where(SyntheticExcelExtract.organisation_id == SYNTHETIC_ORG_ID)
        )
    }
    activities = list(
        session.scalars(select(ActivityContext).where(ActivityContext.organisation_id == SYNTHETIC_ORG_ID))
    )
    coverage_complete = _coverage_complete(session)
    drafts: list[dict] = []
    for snapshot in snapshots.values():
        if _closed(snapshot.stage_label or snapshot.stage):
            continue
        related = [row for row in activities if row.opportunity_ref == snapshot.source_opportunity_id]
        drafts.extend(_health_findings(snapshot, related, as_of, coverage_complete))
        drafts.extend(_signal_findings(session, snapshot, related, extracts, as_of))
    drafts.extend(_task_findings(activities, snapshots, as_of))
    drafts.extend(_follow_up_findings(extracts, snapshots, session, as_of))
    drafts.extend(_source_findings(session, snapshots, extracts, as_of))
    from watson.services.synthetic_conversation import conversation_findings

    drafts.extend(conversation_findings(session, snapshots, activities, as_of))
    return drafts


def _health_findings(snapshot, related, as_of: date, coverage_complete: bool) -> list[dict]:
    findings = []
    name = snapshot.display_name or snapshot.source_opportunity_id
    engagement = _as_date(snapshot.last_customer_engagement_at)
    if snapshot.coverage != "complete" or not coverage_complete:
        findings.append(
            _draft(
                kind="coverage_unknown",
                category="warning",
                opportunity_ref=snapshot.source_opportunity_id,
                opportunity_name=name,
                what_happened=f"Activity coverage for {name} is incomplete on the synthetic date.",
                why_it_matters="Missing activity coverage is unknown. It is not proof that the customer has gone quiet.",
                evidence=f"Snapshot coverage is {snapshot.coverage or 'incomplete'}.",
                evidence_ids=snapshot.source_opportunity_id,
                action="Restore complete activity coverage before treating missing engagement as inactivity.",
                consequence="A stale-engagement finding would be unreliable while coverage is incomplete.",
                facts=f"Coverage {snapshot.coverage or 'incomplete'}. Last evidenced customer engagement {snapshot.last_customer_engagement_at or 'none stored'}.",
                possible_explanations="A source object type may be unavailable, or the snapshot was stored before coverage was complete.",
            )
        )
    elif engagement is None:
        findings.append(
            _draft(
                kind="no_customer_engagement",
                category="risk",
                opportunity_ref=snapshot.source_opportunity_id,
                opportunity_name=name,
                what_happened=f"No completed customer-facing interaction is stored for {name}.",
                why_it_matters="Without evidenced customer engagement, opportunity health cannot be treated as current.",
                evidence="No activity classified as customer engagement is stored for this opportunity.",
                evidence_ids=snapshot.source_opportunity_id,
                action="Review whether a completed customer email, call, or meeting should be recorded.",
                consequence="The opportunity can progress on record updates alone, with no confirmed customer contact.",
                facts="Customer engagement clock is empty. Internal notes, tasks, CRM updates, and Excel edits are not engagement.",
                possible_explanations="The customer may not have been contacted yet, or a completed interaction may not have been stored.",
            )
        )
    else:
        age = (as_of - engagement).days
        if age >= STALE_DAYS:
            later_internal = snapshot.last_internal_activity_at or "none"
            later_record = snapshot.last_record_update_at or "none"
            findings.append(
                _draft(
                    kind="stale_engagement",
                    category="risk",
                    opportunity_ref=snapshot.source_opportunity_id,
                    opportunity_name=name,
                    what_happened=(
                        f"The last evidenced customer engagement on {name} is {age} days before the synthetic date."
                    ),
                    why_it_matters="Recent CRM or spreadsheet updates do not replace customer engagement.",
                    evidence=(
                        f"Last customer engagement {snapshot.last_customer_engagement_at}. "
                        f"Last internal activity {later_internal}. Last record update {later_record}."
                    ),
                    evidence_ids=_activity_ids(related, "customer_engagement"),
                    action="Contact the customer and confirm the next evidenced interaction.",
                    consequence="The opportunity can approach its close date with no recent customer engagement.",
                    facts=(
                        f"Last customer engagement {snapshot.last_customer_engagement_at}. "
                        f"Synthetic date {as_of.isoformat()}. Booked meetings, notes, tasks, and record updates are not counted as engagement."
                    ),
                    possible_explanations="The customer may be waiting on an internal step, or a later interaction may not have been stored.",
                )
            )
            if _recent(snapshot.last_internal_activity_at, as_of, 7) or _recent(snapshot.last_record_update_at, as_of, 7):
                findings.append(
                    _draft(
                        kind="declining_momentum",
                        category="warning",
                        opportunity_ref=snapshot.source_opportunity_id,
                        opportunity_name=name,
                        what_happened=(
                            f"{name} has recent internal activity or record updates, but customer engagement is stale."
                        ),
                        why_it_matters="Internal work can look busy while the customer conversation has stopped.",
                        evidence=f"Internal activity {later_internal}. Record update {later_record}. Engagement {snapshot.last_customer_engagement_at}.",
                        evidence_ids=_activity_ids(related, "internal_activity"),
                        action="Separate internal follow-up from customer engagement and confirm the customer position.",
                        consequence="The deal can appear active in the CRM while momentum with the customer is declining.",
                        facts=f"Customer engagement is {age} days old. Internal or record-update clocks are more recent.",
                        possible_explanations="The team may be preparing a response, or the customer may have gone quiet.",
                    )
                )
    close = _as_date(snapshot.close_date)
    if close is not None:
        delta = (close - as_of).days
        if delta < 0:
            findings.append(
                _draft(
                    kind="close_date_past",
                    category="risk",
                    opportunity_ref=snapshot.source_opportunity_id,
                    opportunity_name=name,
                    what_happened=f"The HubSpot close date for {name} is {snapshot.close_date}, which is before the synthetic date {as_of.isoformat()}.",
                    why_it_matters="A past close date on an open opportunity weakens forecast confidence.",
                    evidence=f"HubSpot close date {snapshot.close_date}. Stage {snapshot.stage_label or snapshot.stage}.",
                    evidence_ids=snapshot.source_opportunity_id,
                    action="Review whether the close date should be updated from evidenced customer timing.",
                    consequence="The open opportunity can remain in the forecast after its recorded close date.",
                    facts=f"Close date {snapshot.close_date}. Synthetic date {as_of.isoformat()}. Stage {snapshot.stage_label or snapshot.stage}.",
                    possible_explanations="The date may have slipped, or the deal may be waiting on a late customer decision.",
                )
            )
        elif delta <= APPROACHING_DAYS:
            findings.append(
                _draft(
                    kind="close_date_approaching",
                    category="warning",
                    opportunity_ref=snapshot.source_opportunity_id,
                    opportunity_name=name,
                    what_happened=f"The HubSpot close date for {name} is {snapshot.close_date}, {delta} days after the synthetic date.",
                    why_it_matters="An approaching close date needs a current customer position and a recorded next action.",
                    evidence=f"HubSpot close date {snapshot.close_date}.",
                    evidence_ids=snapshot.source_opportunity_id,
                    action="Confirm the close date against the latest customer evidence.",
                    consequence="The opportunity can reach its close date without a confirmed customer decision.",
                    facts=f"Close date {snapshot.close_date}. Synthetic date {as_of.isoformat()}.",
                    possible_explanations="The date may still be realistic, or it may already be slipping.",
                )
            )
    if snapshot.outstanding_action_status == "no next action recorded":
        findings.append(
            _draft(
                kind="no_next_action",
                category="warning",
                opportunity_ref=snapshot.source_opportunity_id,
                opportunity_name=name,
                what_happened=f"HubSpot has no next action recorded for {name}.",
                why_it_matters="Without a next action, follow-up can stall even when the deal is otherwise current.",
                evidence="Task coverage is present, and the HubSpot next step is empty.",
                evidence_ids=snapshot.source_opportunity_id,
                action="Record the next customer or internal action on the opportunity.",
                consequence="The opportunity can sit without a named follow-up.",
                facts="Outstanding action status is no next action recorded.",
                possible_explanations="The next step may have been completed and cleared, or it may never have been recorded.",
            )
        )
    return findings


def _signal_findings(session: Session, snapshot, related, extracts, as_of: date) -> list[dict]:
    findings = []
    name = snapshot.display_name or snapshot.source_opportunity_id
    text = " ".join(row.summary or "" for row in related).lower()
    excel = next((row for row in extracts.values() if row.hubspot_deal_id == snapshot.source_opportunity_id), None)
    if excel is None:
        link = session.scalars(
            select(OpportunityLink).where(
                OpportunityLink.organisation_id == SYNTHETIC_ORG_ID,
                OpportunityLink.hubspot_ref == snapshot.source_opportunity_id,
            )
        ).first()
        if link and link.excel_ref:
            excel = extracts.get(link.excel_ref)
    excel_notes = (excel.commercial_notes if excel else "") or ""
    if "three-year price" in text or "phased payment" in text:
        findings.append(
            _draft(
                kind="pricing_request",
                category="risk",
                opportunity_ref=snapshot.source_opportunity_id,
                opportunity_name=name,
                what_happened=f"A stored customer message on {name} asks for a three-year price or phased payment schedule.",
                why_it_matters="A pricing request is a buying signal. It is not itself a forecast change.",
                evidence=_matching_summaries(related, ("three-year price", "phased payment")),
                evidence_ids=_matching_ids(related, ("three-year price", "phased payment")),
                action="Prepare the requested commercial option and review the HubSpot and Excel values. Do not invent a discount.",
                consequence="The customer can wait without a priced answer while the two sources continue to disagree.",
                facts=_matching_summaries(related, ("three-year price", "phased payment")),
                possible_explanations="Finance may be comparing options, or the request may already have been answered outside the stored record.",
            )
        )
    if "validation outline" in text or "objection" in text:
        findings.append(
            _draft(
                kind="objection",
                category="risk",
                opportunity_ref=snapshot.source_opportunity_id,
                opportunity_name=name,
                what_happened=f"Stored activity on {name} records a customer objection or a missing validation outline.",
                why_it_matters="An unresolved objection can block progression even if a spreadsheet stage looks further ahead.",
                evidence=_matching_summaries(related, ("validation outline", "objection")),
                evidence_ids=_matching_ids(related, ("validation outline", "objection")),
                action="Agree who will provide the outstanding customer condition. Do not treat the deal as ready to commit from the spreadsheet alone.",
                consequence="The forecast can treat the deal as further advanced than the customer evidence supports.",
                facts=_matching_summaries(related, ("validation outline", "objection")),
                possible_explanations="The outline may be in progress, or the objection may already have been answered outside the stored record.",
            )
        )
    if "fieldnote" in text or "fieldnote" in excel_notes.lower():
        findings.append(
            _draft(
                kind="competitor",
                category="risk",
                opportunity_ref=snapshot.source_opportunity_id,
                opportunity_name=name,
                what_happened=f"Stored evidence on {name} mentions the fictional competitor Fieldnote.",
                why_it_matters="A competitor mention is a risk signal. It does not mean the deal is lost.",
                evidence=_matching_summaries(related, ("fieldnote",)) or excel_notes,
                evidence_ids=_matching_ids(related, ("fieldnote",)) or (excel.excel_opportunity_id if excel else snapshot.source_opportunity_id),
                action="Confirm decision criteria and implementation timetable from the stored email, call, and Excel notes. Do not write the competitor into either source.",
                consequence="The competitive threat can remain unrecorded in one source while the close date slips.",
                facts=f"Activity or Excel notes mention Fieldnote. Excel notes: {excel_notes or 'none stored'}.",
                possible_explanations="Procurement may still be comparing options, or the competitor mention may already be known to the owner.",
            )
        )
    if excel and excel.last_contact_date:
        excel_contact = _as_date(excel.last_contact_date)
        engagement = _as_date(snapshot.last_customer_engagement_at)
        if excel_contact and (engagement is None or excel_contact > engagement):
            findings.append(
                _draft(
                    kind="spreadsheet_not_engagement",
                    category="warning",
                    opportunity_ref=snapshot.source_opportunity_id,
                    opportunity_name=name,
                    what_happened=(
                        f"Excel last-contact date for {name} is {excel.last_contact_date}, "
                        f"later than the last evidenced customer engagement {snapshot.last_customer_engagement_at or 'none stored'}."
                    ),
                    why_it_matters="An Excel last-contact edit is a spreadsheet update. It is not customer engagement.",
                    evidence=f"Excel last contact {excel.last_contact_date}. HubSpot customer engagement {snapshot.last_customer_engagement_at or 'none stored'}.",
                    evidence_ids=excel.excel_opportunity_id,
                    action="Review the Excel last-contact date against stored customer emails, calls, and meetings.",
                    consequence="The spreadsheet can look recently contacted while customer engagement has not moved.",
                    facts=f"Excel last contact {excel.last_contact_date}. Evidenced customer engagement {snapshot.last_customer_engagement_at or 'none stored'}.",
                    possible_explanations="The sheet may have been edited without a matching customer interaction, or a customer interaction may not have been stored.",
                )
            )
    return findings


def _task_findings(activities, snapshots, as_of: date) -> list[dict]:
    findings = []
    stored = {row.source_event_id: row for row in activities if row.event_type == "tasks"}
    for task_id, task in TASKS.items():
        activity = stored.get(task_id)
        if activity is None:
            continue
        status = str((task.get("props") or {}).get("hs_task_status") or "").upper()
        due = _as_date(task.get("due") or "")
        snapshot = snapshots.get(task.get("deal") or "")
        if snapshot is None or _closed(snapshot.stage_label or snapshot.stage):
            continue
        name = snapshot.display_name or snapshot.source_opportunity_id
        subject = str((task.get("props") or {}).get("hs_task_subject") or activity.summary or task_id)
        if status != "COMPLETED" and due is not None and due < as_of:
            findings.append(
                _draft(
                    kind="overdue_task",
                    category="overdue",
                    opportunity_ref=snapshot.source_opportunity_id,
                    opportunity_name=name,
                    what_happened=f"Task '{subject}' on {name} was due on {due.isoformat()} and is still {status or 'open'}.",
                    why_it_matters="An overdue follow-up is a missed action. Opening the deal record does not complete it.",
                    evidence=f"Task {task_id} due {due.isoformat()} status {status or 'unknown'}.",
                    evidence_ids=task_id,
                    action="Complete or reschedule the overdue task and record the customer follow-up.",
                    consequence="A promised follow-up can remain outstanding and the opportunity can stall.",
                    facts=f"Task {subject}. Due {due.isoformat()}. Status {status or 'unknown'}. Synthetic date {as_of.isoformat()}.",
                    possible_explanations="The work may have been done without the task being completed, or the due date may need a customer-agreed change.",
                )
            )
        elif status and status != "COMPLETED":
            findings.append(
                _draft(
                    kind="incomplete_task",
                    category="warning",
                    opportunity_ref=snapshot.source_opportunity_id,
                    opportunity_name=name,
                    what_happened=f"Task '{subject}' on {name} is still {status}.",
                    why_it_matters="An incomplete task is outstanding work. It is not customer engagement.",
                    evidence=f"Task {task_id} status {status}.",
                    evidence_ids=task_id,
                    action="Complete the task or record why it remains open.",
                    consequence="The next action can remain unfinished without a visible owner.",
                    facts=f"Task {subject}. Status {status}.",
                    possible_explanations="The task may still be in progress, or it may have been left open after the work moved on.",
                )
            )
    return findings


def _follow_up_findings(extracts, snapshots, session: Session, as_of: date) -> list[dict]:
    findings = []
    links = {
        row.excel_ref: row
        for row in session.scalars(select(OpportunityLink).where(OpportunityLink.organisation_id == SYNTHETIC_ORG_ID))
        if row.excel_ref
    }
    for extract in extracts.values():
        due = _as_date(extract.follow_up_date)
        if due is None or due >= as_of or _closed(extract.stage):
            continue
        link = links.get(extract.excel_opportunity_id)
        snapshot = snapshots.get(link.hubspot_ref) if link and link.hubspot_ref else None
        if snapshot and _closed(snapshot.stage_label or snapshot.stage):
            continue
        name = (snapshot.display_name if snapshot else "") or extract.opportunity_name or extract.excel_opportunity_id
        ref = (snapshot.source_opportunity_id if snapshot else "") or extract.excel_opportunity_id
        findings.append(
            _draft(
                kind="overdue_follow_up",
                category="overdue",
                opportunity_ref=ref,
                opportunity_name=name,
                what_happened=(
                    f"Excel follow-up date for {name} is {extract.follow_up_date}, "
                    f"which is before the synthetic date {as_of.isoformat()}."
                ),
                why_it_matters="An overdue follow-up date is a missed action. A spreadsheet date is not customer engagement.",
                evidence=f"Excel {extract.excel_opportunity_id} follow-up {extract.follow_up_date}. Next step {extract.next_step or 'blank'}.",
                evidence_ids=extract.excel_opportunity_id,
                action="Complete the follow-up or record a revised date from evidenced customer timing.",
                consequence="The promised follow-up can remain outstanding after the recorded date.",
                facts=f"Excel follow-up date {extract.follow_up_date}. Synthetic date {as_of.isoformat()}.",
                possible_explanations="The follow-up may have happened without the spreadsheet being updated, or the date may have slipped.",
            )
        )
    return findings


def _source_findings(session: Session, snapshots, extracts, as_of: date) -> list[dict]:
    findings = []
    links = list(session.scalars(select(OpportunityLink).where(OpportunityLink.organisation_id == SYNTHETIC_ORG_ID)))
    for link in links:
        snapshot = snapshots.get(link.hubspot_ref) if link.hubspot_ref else None
        extract = extracts.get(link.excel_ref) if link.excel_ref else None
        name = (snapshot.display_name if snapshot else "") or (extract.opportunity_name if extract else "") or link.hubspot_ref or link.excel_ref
        ref = link.hubspot_ref or link.excel_ref
        if snapshot and not _closed(snapshot.stage_label or snapshot.stage) and not extract:
            findings.append(
                _draft(
                    kind="hubspot_only",
                    category="warning",
                    opportunity_ref=ref,
                    opportunity_name=name,
                    what_happened=f"{name} is present in synthetic HubSpot and has no matched Excel row.",
                    why_it_matters="A one-source opportunity can be missed in the other forecast view.",
                    evidence=link.evidence or "No Excel row is linked to this HubSpot deal.",
                    evidence_ids=link.hubspot_ref,
                    action="Review whether an Excel row should exist. Do not invent a match from the name alone.",
                    consequence="The opportunity can be absent from the spreadsheet forecast.",
                    facts=f"HubSpot id {link.hubspot_ref}. Match state {link.match_state}.",
                    possible_explanations="The spreadsheet may not yet include the deal, or the Excel HubSpot id may be missing or invalid.",
                )
            )
        if extract and not snapshot:
            findings.append(
                _draft(
                    kind="excel_only",
                    category="warning",
                    opportunity_ref=ref,
                    opportunity_name=name,
                    what_happened=f"{name} is present in synthetic Excel and has no matched HubSpot deal.",
                    why_it_matters="A spreadsheet-only opportunity is not a HubSpot deal until a reliable id match exists.",
                    evidence=link.evidence or "No HubSpot deal is linked to this Excel row.",
                    evidence_ids=link.excel_ref,
                    action="Review the Excel row and HubSpot deal id. Do not match on similar names alone.",
                    consequence="The spreadsheet opportunity can remain outside the CRM forecast.",
                    facts=f"Excel id {link.excel_ref}. HubSpot deal id on the row {extract.hubspot_deal_id or 'blank'}. Match state {link.match_state}.",
                    possible_explanations="The HubSpot deal may not exist, or the Excel id may be missing, invalid, or duplicated.",
                )
            )
    discrepancies = list(
        session.scalars(select(SyntheticDiscrepancy).where(SyntheticDiscrepancy.organisation_id == SYNTHETIC_ORG_ID))
    )
    for row in discrepancies:
        snapshot = snapshots.get(row.hubspot_ref)
        extract = extracts.get(row.excel_ref)
        name = (snapshot.display_name if snapshot else "") or (extract.opportunity_name if extract else "") or row.hubspot_ref or row.excel_ref
        closed = bool(snapshot and _closed(snapshot.stage_label or snapshot.stage)) or bool(extract and _closed(extract.stage))
        material = row.field_name in MATERIAL_FIELDS or row.field_name in {"forecast_category", "probability"}
        if row.status == "resolved":
            findings.append(
                _draft(
                    kind="discrepancy_resolved",
                    category="info",
                    opportunity_ref=row.hubspot_ref or row.excel_ref,
                    opportunity_name=name,
                    identity_suffix=row.identity_key,
                    what_happened=(
                        f"The HubSpot and Excel difference on {row.field_name} for {name} is resolved. "
                        "Neither source was marked correct."
                    ),
                    why_it_matters=row.why_it_matters or "A resolved difference should stay visible as history, not as an open forecast risk.",
                    evidence=row.supporting_evidence or row.facts,
                    evidence_ids=row.evidence_ids or row.identity_key,
                    action="Keep the resolved difference in the history. Reopen review only if a later source change recreates it.",
                    consequence="If the difference returns, forecast confidence can weaken again.",
                    facts=row.facts or f"HubSpot {row.hubspot_value or 'blank'}. Excel {row.excel_value or 'blank'}. Status resolved.",
                    possible_explanations=row.possible_explanations or "The two sources may now agree, or one value may have been corrected.",
                )
            )
            continue
        category = "info" if closed or not material else "risk"
        findings.append(
            _draft(
                kind="source_discrepancy",
                category=category,
                opportunity_ref=row.hubspot_ref or row.excel_ref,
                opportunity_name=name,
                identity_suffix=row.identity_key,
                what_happened=f"HubSpot and Excel differ on {row.field_name} for {name}.",
                why_it_matters=row.why_it_matters or "A source difference can affect forecast confidence. Neither source is marked correct.",
                evidence=row.supporting_evidence or row.facts,
                evidence_ids=row.evidence_ids or row.identity_key,
                action=row.review_action or "Review both source values. Do not mark either source correct.",
                consequence="Leaving the difference unresolved can keep the forecast dependent on two conflicting values.",
                facts=(row.facts or f"HubSpot {row.hubspot_value or 'blank'}. Excel {row.excel_value or 'blank'}.")
                + f" Stored discrepancy status: {row.status}.",
                possible_explanations=row.possible_explanations or "One source may have been updated later than the other.",
            )
        )
    changes = list(
        session.scalars(select(SyntheticSourceChange).where(SyntheticSourceChange.organisation_id == SYNTHETIC_ORG_ID))
    )
    for change in changes:
        if change.field_name not in MATERIAL_FIELDS and change.field_name not in {"deal_value", "stage", "close_date"}:
            continue
        snapshot = snapshots.get(change.opportunity_ref)
        extract = extracts.get(change.opportunity_ref)
        name = (snapshot.display_name if snapshot else "") or (extract.opportunity_name if extract else change.opportunity_ref)
        findings.append(
            _draft(
                kind="material_change",
                category="info",
                opportunity_ref=change.opportunity_ref,
                opportunity_name=name,
                identity_suffix=f"{change.source_system}:{change.field_name}:{change.changed_at}:{change.current_value}",
                what_happened=(
                    f"{change.source_system} changed {change.field_name} on {name} "
                    f"from {change.previous_value or 'blank'} to {change.current_value or 'blank'}."
                ),
                why_it_matters="A material value, stage, or close-date change needs review against the other source and the customer evidence.",
                evidence=change.evidence or f"{change.source_system} {change.field_name} {change.previous_value} -> {change.current_value}",
                evidence_ids=change.id,
                action="Review the change against the other source. Do not copy the value automatically.",
                consequence="The forecast can move on one source while the other source and the customer evidence stay behind.",
                facts=f"{change.source_system} {change.field_name}: {change.previous_value or 'blank'} -> {change.current_value or 'blank'} at {change.changed_at}.",
                possible_explanations="The other source may not yet have been updated, or the change may be a correction.",
            )
        )
        other_unreflected = _other_source_unreflected(change, snapshots, extracts, session)
        if other_unreflected:
            findings.append(
                _draft(
                    kind="source_change_unreflected",
                    category="warning",
                    opportunity_ref=change.opportunity_ref,
                    opportunity_name=name,
                    identity_suffix=f"{change.source_system}:{change.field_name}:{change.changed_at}",
                    what_happened=other_unreflected,
                    why_it_matters="When one source changes and the other does not, the two forecasts can diverge.",
                    evidence=change.evidence or other_unreflected,
                    evidence_ids=change.id,
                    action="Review both source values. Do not mark either source correct.",
                    consequence="Sales and forecast reviews can use different values for the same opportunity.",
                    facts=other_unreflected,
                    possible_explanations="The other source may be waiting for an update, or the change may be intentional.",
                )
            )
    return findings


def _other_source_unreflected(change, snapshots, extracts, session: Session) -> str:
    field = "value" if change.field_name == "deal_value" else change.field_name
    if change.source_system == SYNTHETIC_EXCEL_SOURCE:
        link = session.scalars(
            select(OpportunityLink).where(
                OpportunityLink.organisation_id == SYNTHETIC_ORG_ID,
                OpportunityLink.excel_ref == change.opportunity_ref,
            )
        ).first()
        snapshot = snapshots.get(link.hubspot_ref) if link and link.hubspot_ref else None
        if snapshot is None:
            return ""
        hubspot_value = getattr(snapshot, field if field != "deal_value" else "value", "")
        if field == "stage":
            hubspot_value = snapshot.stage_label or snapshot.stage
        if str(hubspot_value or "") != str(change.current_value or ""):
            return (
                f"Excel changed {change.field_name} to {change.current_value or 'blank'} on {change.opportunity_ref}. "
                f"HubSpot still shows {hubspot_value or 'blank'}."
            )
    if change.source_system == SYNTHETIC_HUBSPOT_SOURCE:
        link = session.scalars(
            select(OpportunityLink).where(
                OpportunityLink.organisation_id == SYNTHETIC_ORG_ID,
                OpportunityLink.hubspot_ref == change.opportunity_ref,
            )
        ).first()
        extract = extracts.get(link.excel_ref) if link and link.excel_ref else None
        if extract is None:
            return ""
        excel_value = extract.deal_value if field == "value" else getattr(extract, field, "")
        if str(excel_value or "") != str(change.current_value or ""):
            return (
                f"HubSpot changed {change.field_name} to {change.current_value or 'blank'} on {change.opportunity_ref}. "
                f"Excel still shows {excel_value or 'blank'}."
            )
    return ""


def _upsert_finding(session: Session, draft: dict, as_of: str, now: datetime) -> MonitorFinding:
    current = session.scalars(
        select(MonitorFinding).where(
            MonitorFinding.organisation_id == SYNTHETIC_ORG_ID,
            MonitorFinding.identity_key == draft["identity_key"],
        )
    ).first()
    digest = draft["circumstances_hash"]
    if current is None:
        current = MonitorFinding(
            id=new_id("mon"),
            organisation_id=SYNTHETIC_ORG_ID,
            opportunity_ref=draft["opportunity_ref"],
            kind=draft["kind"],
            status="new",
            summary=draft["what_happened"],
            created_at=now,
            identity_key=draft["identity_key"],
            data_origin=SYNTHETIC_DATA_ORIGIN,
            first_seen_date=as_of,
        )
        session.add(current)
        _apply_draft(current, draft, as_of, now, surface=True)
        session.flush()
        return current
    if current.status == "resolved":
        current.status = "new"
        current.resolved_date = ""
        _apply_draft(current, draft, as_of, now, surface=True)
        return current
    if current.circumstances_hash == digest:
        current.status = "existing" if current.status == "new" else current.status
        current.surface = False
        current.last_seen_date = as_of
        current.updated_at = now
        return current
    current.status = "changed"
    _apply_draft(current, draft, as_of, now, surface=True)
    return current


def _apply_draft(row: MonitorFinding, draft: dict, as_of: str, now: datetime, *, surface: bool) -> None:
    row.kind = draft["kind"]
    row.category = draft["category"]
    row.opportunity_ref = draft["opportunity_ref"]
    row.opportunity_name = draft["opportunity_name"]
    row.summary = draft["what_happened"]
    row.what_happened = draft["what_happened"]
    row.why_it_matters = draft["why_it_matters"]
    row.evidence = draft["evidence"]
    row.evidence_ids = draft["evidence_ids"]
    row.action = draft["action"]
    row.consequence = draft["consequence"]
    row.facts = draft["facts"]
    row.possible_explanations = draft["possible_explanations"]
    row.circumstances_hash = draft["circumstances_hash"]
    row.surface = surface
    row.last_seen_date = as_of
    row.data_origin = SYNTHETIC_DATA_ORIGIN
    row.updated_at = now


def _draft(**kwargs) -> dict:
    identity = kwargs.get("identity_key") or ":".join(
        part for part in (kwargs["kind"], kwargs["opportunity_ref"], kwargs.get("identity_suffix", "")) if part
    )
    payload = {
        "identity_key": identity,
        "kind": kwargs["kind"],
        "category": kwargs["category"],
        "opportunity_ref": kwargs["opportunity_ref"],
        "opportunity_name": kwargs["opportunity_name"],
        "what_happened": kwargs["what_happened"],
        "why_it_matters": kwargs["why_it_matters"],
        "evidence": kwargs["evidence"],
        "evidence_ids": kwargs["evidence_ids"],
        "action": kwargs["action"],
        "consequence": kwargs["consequence"],
        "facts": kwargs["facts"],
        "possible_explanations": kwargs["possible_explanations"],
    }
    payload["circumstances_hash"] = hashlib.sha256(
        json.dumps({key: payload[key] for key in payload if key != "identity_key"}, sort_keys=True).encode()
    ).hexdigest()
    return payload


def _finding_payload(row: MonitorFinding) -> dict:
    return {
        "id": row.id,
        "identity_key": row.identity_key,
        "kind": row.kind,
        "category": row.category,
        "status": row.status,
        "surface": bool(row.surface),
        "opportunity_ref": row.opportunity_ref,
        "opportunity_name": row.opportunity_name,
        "what_happened": row.what_happened or row.summary,
        "why_it_matters": row.why_it_matters,
        "evidence": row.evidence,
        "evidence_ids": row.evidence_ids,
        "action": row.action,
        "consequence": row.consequence,
        "facts": row.facts,
        "possible_explanations": row.possible_explanations,
        "first_seen_date": row.first_seen_date,
        "last_seen_date": row.last_seen_date,
        "resolved_date": row.resolved_date,
        "data_origin": row.data_origin or SYNTHETIC_DATA_ORIGIN,
        "neither_source_correct": True,
    }


def _org_findings(session: Session) -> list[MonitorFinding]:
    return list(
        session.scalars(
            select(MonitorFinding).where(
                MonitorFinding.organisation_id == SYNTHETIC_ORG_ID,
                MonitorFinding.data_origin == SYNTHETIC_DATA_ORIGIN,
            )
        )
    )


def _coverage_complete(session: Session) -> bool:
    rows = {
        row.activity_type: row
        for row in session.scalars(
            select(HubSpotActivityCoverage).where(HubSpotActivityCoverage.organisation_id == SYNTHETIC_ORG_ID)
        )
    }
    if not rows:
        return False
    return all(bool(rows.get(kind) and rows[kind].available) for kind in ACTIVITY_TYPES)


def _activity_ids(related, measure: str) -> str:
    ids = [row.source_event_id for row in related if row.measure == measure]
    return ",".join(ids)


def _matching_summaries(related, needles: tuple[str, ...]) -> str:
    hits = [row.summary for row in related if any(needle in (row.summary or "").lower() for needle in needles)]
    return "; ".join(hits)


def _matching_ids(related, needles: tuple[str, ...]) -> str:
    hits = [row.source_event_id for row in related if any(needle in (row.summary or "").lower() for needle in needles)]
    return ",".join(hits)


def _closed(stage: str) -> bool:
    return (stage or "").strip().lower() in CLOSED


def _as_date(value: str) -> date | None:
    text = (value or "")[:10]
    if len(text) != 10 or text[4] != "-" or text[7] != "-":
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def _recent(value: str, as_of: date, days: int) -> bool:
    stamp = _as_date(value)
    if stamp is None:
        return False
    return 0 <= (as_of - stamp).days <= days


def _category_rank(category: str) -> int:
    return {"risk": 0, "overdue": 1, "warning": 2, "info": 3}.get(category, 4)
