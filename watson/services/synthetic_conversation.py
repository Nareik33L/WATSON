"""Deterministic conversation intelligence for the synthetic portfolio.

Reads stored synthetic emails, calls, meetings, notes, and tasks. It does not
invent a conversation, commitment, or customer intention. An implied follow-up
is labelled as inference. A booked meeting is not completed engagement. An
internal note or Excel edit is not customer engagement.
"""

from __future__ import annotations

from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from watson.db.models import ActivityContext, OpportunitySnapshot
from watson.seed.synthetic_hubspot import ACTIVITIES
from watson.services.synthetic import read_synthetic_timeline
from watson.tenant import SYNTHETIC_ORG_ID

TASKS = {row["id"]: row for row in ACTIVITIES if row["kind"] == "tasks"}

CLOSED = frozenset({"closed won", "closedwon", "closed lost", "closedlost"})
CUSTOMER_TYPES = frozenset({"emails", "calls", "meetings"})
EXPLICIT_MARKERS = (
    "asked for",
    "please send",
    "finance asked",
    "customer asked",
    "said commit needs",
)
IMPLIED_MARKERS = ("no reply", "voicemail", "left a voicemail")
QUESTION_MARKERS = ("questions", "?")
REQUEST_MARKERS = ("asked for", "please send", "finance asked")
BUYING_MARKERS = ("three-year price", "phased payment", "confirmed the order", "confirmed pilot scope", "asked for a shorter pilot")
BLOCKER_MARKERS = ("objection", "validation outline", "champion has left", "fieldnote")


def conversation_findings(session: Session, snapshots: dict, activities: list, as_of: date) -> list[dict]:
    """Return conversation drafts. The caller stores them as monitoring findings."""
    from watson.services.synthetic_monitor import _draft

    findings = []
    by_deal: dict[str, list] = {}
    for row in activities:
        if row.organisation_id != SYNTHETIC_ORG_ID:
            continue
        occurred = _as_date(row.occurred_at)
        if occurred is not None and occurred > as_of:
            continue
        by_deal.setdefault(row.opportunity_ref, []).append(row)
    for snapshot in snapshots.values():
        if _closed(snapshot.stage_label or snapshot.stage):
            continue
        related = sorted(by_deal.get(snapshot.source_opportunity_id, []), key=lambda row: row.occurred_at or "")
        findings.extend(_deal_findings(snapshot, related, as_of, _draft))
    return findings


def interpret_opportunity(session: Session, opportunity_ref: str) -> dict:
    timeline = read_synthetic_timeline(session)
    snapshot = session.scalars(
        select(OpportunitySnapshot).where(
            OpportunitySnapshot.organisation_id == SYNTHETIC_ORG_ID,
            OpportunitySnapshot.source_opportunity_id == opportunity_ref,
        )
    ).first()
    activities = list(
        session.scalars(
            select(ActivityContext).where(
                ActivityContext.organisation_id == SYNTHETIC_ORG_ID,
                ActivityContext.opportunity_ref == opportunity_ref,
            )
        )
    )
    if snapshot is None:
        return {"opportunity_ref": opportunity_ref, "signals": [], "as_of": timeline.current_date.isoformat()}
    drafts = conversation_findings(session, {opportunity_ref: snapshot}, activities, timeline.current_date)
    return {
        "opportunity_ref": opportunity_ref,
        "as_of": timeline.current_date.isoformat(),
        "signals": [
            {
                "kind": row["kind"],
                "fact": row["facts"],
                "interpretation": row["possible_explanations"],
                "evidence": row["evidence"],
                "evidence_ids": row["evidence_ids"],
            }
            for row in drafts
        ],
    }


def _deal_findings(snapshot: OpportunitySnapshot, related: list, as_of: date, draft) -> list[dict]:
    findings = []
    name = snapshot.display_name or snapshot.source_opportunity_id
    ref = snapshot.source_opportunity_id
    customer_rows = [row for row in related if row.event_type in CUSTOMER_TYPES]
    notes = [row for row in related if row.event_type == "notes"]
    tasks = [row for row in related if row.event_type == "tasks"]

    for row in related:
        summary = (row.summary or "").strip()
        lower = summary.lower()
        if not summary:
            continue
        if row.event_type == "meetings" and row.measure != "customer_engagement":
            findings.append(
                draft(
                    kind="booked_meeting_not_engagement",
                    category="warning",
                    opportunity_ref=ref,
                    opportunity_name=name,
                    what_happened=f"A stored meeting on {name} is not completed customer engagement.",
                    why_it_matters="A booked or incomplete meeting is not evidence that the customer conversation happened.",
                    evidence=summary,
                    evidence_ids=row.source_event_id,
                    action="Hold or confirm the meeting. Do not treat the booking as completed engagement.",
                    consequence="The opportunity can look active while the customer meeting has not taken place.",
                    facts=f"{summary}. Measure {row.measure or 'unknown'}. Occurred {row.occurred_at or 'unknown'}.",
                    possible_explanations="Inference: the meeting may still be scheduled, or completion and direction may be missing.",
                    identity_suffix=row.source_event_id,
                )
            )
        if row.measure == "customer_engagement" and _contains(lower, EXPLICIT_MARKERS):
            findings.append(
                draft(
                    kind="explicit_commitment",
                    category="risk",
                    opportunity_ref=ref,
                    opportunity_name=name,
                    what_happened=f"Stored customer activity on {name} records an explicit request or commitment.",
                    why_it_matters="An explicit customer request is a recorded conversation. It is not an implied intention.",
                    evidence=summary,
                    evidence_ids=row.source_event_id,
                    action="Complete the evidenced request or record why it remains open. Do not invent a reply.",
                    consequence="A recorded customer request can remain unanswered.",
                    facts=summary,
                    possible_explanations="The request may already have been answered outside the stored record.",
                    identity_suffix=row.source_event_id,
                )
            )
        if row.measure == "customer_engagement" and _contains(lower, BUYING_MARKERS):
            findings.append(
                draft(
                    kind="buying_signal",
                    category="warning",
                    opportunity_ref=ref,
                    opportunity_name=name,
                    what_happened=f"Stored customer activity on {name} records a request or buying signal.",
                    why_it_matters="A buying signal is stored evidence. It is not a forecast change.",
                    evidence=summary,
                    evidence_ids=row.source_event_id,
                    action="Respond from the stored request. Do not invent a commercial offer.",
                    consequence="The customer can wait without a recorded answer.",
                    facts=summary,
                    possible_explanations="The signal may already have been handled outside the stored record.",
                    identity_suffix=row.source_event_id,
                )
            )
        if (
            row.measure == "customer_engagement"
            and row.event_type in CUSTOMER_TYPES
            and _contains(lower, QUESTION_MARKERS)
            and not _later_outbound(customer_rows, row)
        ):
            findings.append(
                draft(
                    kind="unanswered_question",
                    category="warning",
                    opportunity_ref=ref,
                    opportunity_name=name,
                    what_happened=f"Stored customer activity on {name} records a question with no later stored reply.",
                    why_it_matters="An unanswered customer question can stall progression.",
                    evidence=summary,
                    evidence_ids=row.source_event_id,
                    action="Answer the stored question or record that it was answered outside this evidence.",
                    consequence="The customer can wait without a stored reply.",
                    facts=f"{summary}. No later stored outbound customer reply is present.",
                    possible_explanations="A reply may have happened outside the stored record.",
                    identity_suffix=row.source_event_id,
                )
            )
        if _contains(lower, IMPLIED_MARKERS):
            findings.append(
                draft(
                    kind="implied_follow_up",
                    category="warning",
                    opportunity_ref=ref,
                    opportunity_name=name,
                    what_happened=f"Stored activity on {name} suggests a follow-up. It is not a recorded promise.",
                    why_it_matters="An implied follow-up is inference. It is not an explicit commitment.",
                    evidence=summary,
                    evidence_ids=row.source_event_id,
                    action="Decide whether a follow-up is needed. Do not treat the note as a recorded customer promise.",
                    consequence="A possible follow-up can be missed, or an implied intention can be overstated.",
                    facts=summary,
                    possible_explanations="Inference: the customer may still reply, or a later contact may not have been stored.",
                    identity_suffix=row.source_event_id,
                )
            )
        if row.measure == "customer_engagement" and _contains(lower, BLOCKER_MARKERS):
            findings.append(
                draft(
                    kind="conversation_blocker",
                    category="risk",
                    opportunity_ref=ref,
                    opportunity_name=name,
                    what_happened=f"Stored customer activity on {name} records an objection, competitor, or blocker.",
                    why_it_matters="A stored blocker can stop progression even if a spreadsheet stage looks further ahead.",
                    evidence=summary,
                    evidence_ids=row.source_event_id,
                    action="Resolve the stored blocker from the recorded evidence. Do not invent a customer intention.",
                    consequence="The opportunity can progress on record updates while the blocker remains.",
                    facts=summary,
                    possible_explanations="The blocker may already have been resolved outside the stored record.",
                    identity_suffix=row.source_event_id,
                )
            )

    for note in notes:
        summary = (note.summary or "").strip()
        if _contains(summary.lower(), IMPLIED_MARKERS) and not any(
            row["kind"] == "implied_follow_up" and note.source_event_id in (row.get("evidence_ids") or "")
            for row in findings
        ):
            findings.append(
                draft(
                    kind="implied_follow_up",
                    category="warning",
                    opportunity_ref=ref,
                    opportunity_name=name,
                    what_happened=f"An internal note on {name} suggests a follow-up. The note is not customer engagement.",
                    why_it_matters="An internal note is not a customer conversation and is not a recorded promise.",
                    evidence=summary,
                    evidence_ids=note.source_event_id,
                    action="Decide whether a customer follow-up is needed. Do not treat the note as engagement.",
                    consequence="Internal activity can be mistaken for a customer conversation.",
                    facts=f"{summary}. Measure {note.measure or 'internal_activity'}.",
                    possible_explanations="Inference: a later customer reply may still arrive, or it may not have been stored.",
                    identity_suffix=note.source_event_id,
                )
            )
        if "champion has left" in summary.lower():
            findings.append(
                draft(
                    kind="conversation_blocker",
                    category="risk",
                    opportunity_ref=ref,
                    opportunity_name=name,
                    what_happened=f"An internal note on {name} records that the champion has left.",
                    why_it_matters="A departed champion is a stored blocker. The note is not customer engagement.",
                    evidence=summary,
                    evidence_ids=note.source_event_id,
                    action="Identify the new customer owner from stored evidence. Do not invent a replacement contact.",
                    consequence="The opportunity can stall without a current customer owner.",
                    facts=summary,
                    possible_explanations="A new owner may already exist outside the stored record.",
                    identity_suffix=note.source_event_id,
                )
            )

    request = next((row for row in findings if row["kind"] == "explicit_commitment"), None)
    overdue_task = next((row for row in tasks if _task_overdue(row, as_of)), None)
    if request and overdue_task:
        findings.append(
            draft(
                kind="missed_promised_follow_up",
                category="overdue",
                opportunity_ref=ref,
                opportunity_name=name,
                what_happened=(
                    f"An explicit customer request on {name} is still outstanding after the related task due date."
                ),
                why_it_matters="A missed promised follow-up is overdue work. Opening the record does not complete it.",
                evidence=f"{request['evidence']}; task {overdue_task.source_event_id} {overdue_task.summary or ''}".strip(),
                evidence_ids=",".join(part for part in (request["evidence_ids"], overdue_task.source_event_id) if part),
                action="Complete the promised follow-up or record a revised date from evidenced customer timing.",
                consequence="The customer request can remain unanswered after the recorded due date.",
                facts=f"{request['facts']}. Related task {overdue_task.summary or overdue_task.source_event_id} is overdue on {as_of.isoformat()}.",
                possible_explanations="The work may have been done without the task being completed.",
            )
        )
    return findings


def _later_outbound(rows: list, current) -> bool:
    current_at = current.occurred_at or ""
    for row in rows:
        if row.source_event_id == current.source_event_id:
            continue
        if (row.occurred_at or "") <= current_at:
            continue
        summary = (row.summary or "").lower()
        if row.measure == "customer_engagement" and row.event_type in {"emails", "calls", "meetings"}:
            if "incoming" not in summary and "asked" not in summary:
                return True
            if row.event_type in {"calls", "meetings"}:
                return True
    return False


def _task_overdue(row, as_of: date) -> bool:
    task = TASKS.get(row.source_event_id) or {}
    status = str((task.get("props") or {}).get("hs_task_status") or "").upper()
    due = _as_date(str(task.get("due") or ""))
    if status == "COMPLETED" or due is None:
        return False
    return due < as_of


def _contains(text: str, markers) -> bool:
    return any(marker in text for marker in markers)


def _closed(stage: str) -> bool:
    return (stage or "").strip().lower() in CLOSED


def _as_date(value: str) -> date | None:
    text = (value or "")[:10]
    if len(text) != 10:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None
