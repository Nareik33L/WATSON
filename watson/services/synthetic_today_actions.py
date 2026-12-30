"""Deterministic Today action assembler.

Reads stored synthetic monitoring findings and turns them into a prioritised
daily to-do list. It does not write findings, contact customers, or change
HubSpot or Excel. Monitoring stays in the background. Today only shows the
actions to consider.
"""

from __future__ import annotations

import re
import json
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from watson.db.models import CustomerContext, OpportunityLink, OpportunitySnapshot, SyntheticExcelExtract
from watson.services.synthetic_monitor import list_synthetic_findings
from watson.tenant import SYNTHETIC_HUBSPOT_SOURCE, SYNTHETIC_ORG_ID

FOLLOW_UP_KINDS = frozenset(
    {
        "stale_engagement",
        "declining_momentum",
        "overdue_follow_up",
        "overdue_task",
        "incomplete_task",
        "spreadsheet_not_engagement",
        "missed_promised_follow_up",
        "implied_follow_up",
        "explicit_commitment",
    }
)
OVERDUE_KINDS = frozenset({"overdue_follow_up", "overdue_task", "missed_promised_follow_up"})
STALE_KINDS = frozenset({"stale_engagement", "declining_momentum"})
ATTENTION_KINDS = frozenset({"no_customer_engagement", "no_next_action", "close_date_approaching"})
URGENT_KINDS = frozenset({"pricing_request", "objection", "competitor", "close_date_past", "unanswered_question"})
MATCH_KINDS = frozenset({"hubspot_only", "excel_only"})
MATERIAL_FIELDS = frozenset({"deal_value", "value", "stage", "close_date", "closed_status"})
OFF_TODAY_KINDS = frozenset(
    {
        "coverage_unknown",
        "material_change",
        "discrepancy_resolved",
        "incomplete_task",
        "spreadsheet_not_engagement",
        "booked_meeting_not_engagement",
        "buying_signal",
        "conversation_blocker",
        "explicit_commitment",
        "implied_follow_up",
    }
)
GROUP_ORDER = ("overdue", "do_today", "needs_decision")
GROUP_LABELS = {
    "overdue": "Overdue",
    "do_today": "Do today",
    "needs_decision": "Needs a decision",
}
CONTROL_NOTE = (
    "Sales OS recommends and organises this work. It does not contact the customer "
    "or change HubSpot or Excel."
)


def assemble_today_actions(session: Session) -> dict:
    findings = [row for row in list_synthetic_findings(session) if row["status"] != "resolved"]
    opportunities = _opportunity_index(session)
    grouped = _group_findings(findings, opportunities)
    actions: list[dict] = []

    for unit in _working_units(opportunities):
        opportunity = unit["opportunity"]
        rows = []
        for member in unit["members"]:
            rows.extend(grouped.get(member["key"], []))
        if unit["match"] is not None:
            unit["match"]["findings"] = [
                row
                for row in rows
                if row["kind"] in MATCH_KINDS or _discrepancy_field(row) in {"hubspot_only", "excel_only", "match_unconfirmed"}
            ]
        follow_up = _follow_up_findings(rows)
        approaching = [row for row in rows if row["kind"] == "close_date_approaching"]
        if follow_up:
            actions.append(_follow_up_action(opportunity, follow_up, rows + approaching))
        urgent = [row for row in rows if row["kind"] in URGENT_KINDS]
        conversation = [
            row
            for row in rows
            if row["kind"] in {"explicit_commitment", "buying_signal", "conversation_blocker", "booked_meeting_not_engagement"}
        ]
        for row in urgent:
            related = [item for item in conversation if item["opportunity_ref"] == row["opportunity_ref"]]
            actions.append(_urgent_action(opportunity, row, related))
        attention = [
            row
            for row in rows
            if row["kind"] in ATTENTION_KINDS and not (follow_up and row["kind"] == "close_date_approaching")
        ]
        if follow_up:
            attention = [row for row in attention if row["kind"] == "no_next_action"]
        match_rows = unit["match"]
        if attention:
            actions.append(_attention_action(opportunity, attention, match_rows))
        decision_rows = _decision_findings(rows)
        if match_rows and not attention:
            actions.append(_decision_action(opportunity, decision_rows, match_rows) if decision_rows else _match_action(opportunity, match_rows))
        elif decision_rows:
            actions.append(_decision_action(opportunity, decision_rows))

    actions.sort(key=_action_sort)
    groups = []
    for group_id in GROUP_ORDER:
        items = [row for row in actions if row["group"] == group_id]
        if items:
            groups.append({"id": group_id, "label": GROUP_LABELS[group_id], "items": items})
    return {
        "question": "What should I do today to move my opportunities forward?",
        "control_note": CONTROL_NOTE,
        "actions": actions,
        "groups": groups,
    }


def _opportunity_index(session: Session) -> dict:
    customers = {
        row.source_customer_id: row.display_name
        for row in session.scalars(
            select(CustomerContext).where(
                CustomerContext.organisation_id == SYNTHETIC_ORG_ID,
                CustomerContext.source_system == SYNTHETIC_HUBSPOT_SOURCE,
            )
        )
    }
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
    links = list(session.scalars(select(OpportunityLink).where(OpportunityLink.organisation_id == SYNTHETIC_ORG_ID)))
    used_hubspot: set[str] = set()
    used_excel: set[str] = set()
    rows = []
    for link in links:
        snapshot = hubspot.get(link.hubspot_ref) if link.hubspot_ref else None
        extract = excel.get(link.excel_ref) if link.excel_ref else None
        if snapshot:
            used_hubspot.add(snapshot.source_opportunity_id)
        if extract:
            used_excel.add(extract.excel_opportunity_id)
        rows.append(_opportunity_payload(link, snapshot, extract, customers))
    for snapshot in hubspot.values():
        if snapshot.source_opportunity_id not in used_hubspot:
            rows.append(_opportunity_payload(None, snapshot, None, customers))
    for extract in excel.values():
        if extract.excel_opportunity_id not in used_excel:
            rows.append(_opportunity_payload(None, None, extract, customers))
    by_ref = {}
    by_key = {}
    for row in rows:
        by_key[row["key"]] = row
        for ref in (row["id"], row["key"], row["excel_ref"], row["hubspot_ref"]):
            if ref and ref not in by_ref:
                by_ref[ref] = row
            elif ref and row["excel_ref"] == ref:
                by_ref[ref] = row
    return {"rows": rows, "by_ref": by_ref, "by_key": by_key}


def _opportunity_payload(link, snapshot, extract, customers: dict[str, str]) -> dict:
    hubspot_ref = snapshot.source_opportunity_id if snapshot else (link.hubspot_ref if link else "")
    excel_ref = extract.excel_opportunity_id if extract else (link.excel_ref if link else "")
    name = (snapshot.display_name if snapshot else "") or (extract.opportunity_name if extract else "") or hubspot_ref or excel_ref
    company = ""
    if snapshot:
        company = customers.get(snapshot.customer_ref, snapshot.customer_ref)
    elif extract:
        company = extract.company_name
    close_date = (snapshot.close_date if snapshot else "") or (extract.close_date if extract else "")
    match_state = link.match_state if link else "unmatched"
    key = f"{hubspot_ref or '-'}::{excel_ref or '-'}"
    return {
        "key": key,
        "id": f"{hubspot_ref or '-'}::{excel_ref or '-'}",
        "name": name,
        "company_name": company or "Unknown customer",
        "hubspot_ref": hubspot_ref,
        "excel_ref": excel_ref,
        "close_date": close_date,
        "match_state": match_state,
        "match_evidence": link.evidence if link else "",
        "link_ref": hubspot_ref or excel_ref,
    }


def _group_findings(findings: list[dict], opportunities: dict) -> dict[str, list[dict]]:
    grouped: dict[str, list[dict]] = {}
    for row in findings:
        opportunity = opportunities["by_ref"].get(row["opportunity_ref"])
        key = opportunity["key"] if opportunity else row["opportunity_ref"]
        grouped.setdefault(key, []).append(row)
    return grouped


def _fallback_opportunity(finding: dict, opportunities: dict) -> dict:
    existing = opportunities["by_ref"].get(finding["opportunity_ref"])
    if existing:
        return existing
    return {
        "key": finding["opportunity_ref"],
        "id": finding["opportunity_ref"],
        "name": finding["opportunity_name"] or finding["opportunity_ref"],
        "company_name": "Unknown customer",
        "hubspot_ref": finding["opportunity_ref"] if finding["opportunity_ref"].startswith("syn_dl_") else "",
        "excel_ref": finding["opportunity_ref"] if finding["opportunity_ref"].startswith("syn_xl_") else "",
        "close_date": "",
        "match_state": "unmatched",
        "match_evidence": "",
        "link_ref": finding["opportunity_ref"],
    }


def _working_units(opportunities: dict) -> list[dict]:
    used: set[str] = set()
    units = []
    rows = opportunities["rows"]
    for opportunity in rows:
        if opportunity["key"] in used:
            continue
        members = [opportunity]
        match = None
        if opportunity["match_state"] == "conflict" and opportunity["hubspot_ref"]:
            members = [
                row
                for row in rows
                if row["match_state"] == "conflict" and row["hubspot_ref"] == opportunity["hubspot_ref"]
            ]
            match = {"kind": "conflict", "findings": [], "opportunities": members}
        elif opportunity["match_state"] == "suggested":
            match = {"kind": "suggested", "findings": [], "opportunities": members}
        elif opportunity["match_state"] == "unmatched":
            partner = _unmatched_partner(opportunity, opportunities)
            if partner and partner["key"] not in used:
                members = [opportunity, partner]
                primary = opportunity if opportunity["hubspot_ref"] else partner
                opportunity = primary if primary["hubspot_ref"] else opportunity
                match = {"kind": "unmatched", "findings": [], "opportunities": members}
            else:
                match = {"kind": "unmatched", "findings": [], "opportunities": members}
        for member in members:
            used.add(member["key"])
        units.append({"opportunity": opportunity, "members": members, "match": match})
    return units


def _follow_up_findings(rows: list[dict]) -> list[dict]:
    overdue = [row for row in rows if row["kind"] in OVERDUE_KINDS]
    stale = [row for row in rows if row["kind"] in STALE_KINDS]
    if not overdue and not stale:
        return []
    related = [
        row
        for row in rows
        if row["kind"] in FOLLOW_UP_KINDS
        and (
            row["kind"] not in {"incomplete_task", "spreadsheet_not_engagement", "explicit_commitment", "implied_follow_up"}
            or overdue
            or stale
        )
    ]
    return related


def _match_findings_for(opportunity: dict, grouped: dict[str, list[dict]], opportunities: dict) -> dict | None:
    partners = [opportunity]
    if opportunity["match_state"] == "suggested":
        findings = [row for row in grouped.get(opportunity["key"], []) if _is_match_finding(row)]
        return {"kind": "suggested", "findings": findings, "opportunities": partners}
    if opportunity["match_state"] == "conflict":
        partners = [
            row
            for row in opportunities["rows"]
            if row["match_state"] == "conflict" and row["hubspot_ref"] and row["hubspot_ref"] == opportunity["hubspot_ref"]
        ] or [opportunity]
        findings = []
        for partner in partners:
            findings.extend(row for row in grouped.get(partner["key"], []) if _is_match_finding(row) or row["kind"] in MATCH_KINDS)
        return {"kind": "conflict", "findings": findings, "opportunities": partners}
    if opportunity["match_state"] in {"strong", "confirmed"}:
        return None
    partner = _unmatched_partner(opportunity, opportunities)
    if partner:
        partners = [opportunity, partner]
    findings = []
    for item in partners:
        findings.extend(
            row
            for row in grouped.get(item["key"], [])
            if row["kind"] in MATCH_KINDS or _discrepancy_field(row) in {"hubspot_only", "excel_only", "match_unconfirmed"}
        )
    if not findings and opportunity["match_state"] not in {"unmatched", "conflict", "suggested"}:
        return None
    if not findings and not partner and opportunity["match_state"] == "unmatched":
        findings = [row for row in grouped.get(opportunity["key"], []) if row["kind"] in MATCH_KINDS]
    if not findings and opportunity["match_state"] != "unmatched":
        return None
    if not findings and not partner:
        return None
    return {"kind": "unmatched", "findings": findings, "opportunities": partners}


def _unmatched_partner(opportunity: dict, opportunities: dict) -> dict | None:
    if opportunity["match_state"] != "unmatched":
        return None
    company = _norm(opportunity["company_name"])
    name = _norm(opportunity["name"])
    if not company or not name:
        return None
    candidates = []
    for row in opportunities["rows"]:
        if row["key"] == opportunity["key"] or row["match_state"] != "unmatched":
            continue
        if bool(row["hubspot_ref"]) == bool(opportunity["hubspot_ref"]):
            continue
        if _norm(row["company_name"]) != company:
            continue
        other = _norm(row["name"])
        if other == name or (other and name and (other in name or name in other)):
            candidates.append(row)
    if len(candidates) == 1:
        return candidates[0]
    return None


def _decision_findings(rows: list[dict]) -> list[dict]:
    selected = []
    for row in rows:
        if row["kind"] == "source_change_unreflected" and _material_change_text(row):
            selected.append(row)
            continue
        if row["kind"] != "source_discrepancy":
            continue
        field = _discrepancy_field(row)
        if field in MATERIAL_FIELDS:
            selected.append(row)
    return selected


def _follow_up_action(opportunity: dict, findings: list[dict], all_rows: list[dict]) -> dict:
    overdue = any(row["kind"] in OVERDUE_KINDS for row in findings)
    stale = any(row["kind"] in STALE_KINDS for row in findings)
    company = opportunity["company_name"]
    name = opportunity["name"]
    if overdue:
        what = f"Follow up {company} on {name}."
        group = "overdue"
        priority = 1
    else:
        what = f"Contact {company} about {name}."
        group = "do_today"
        priority = 3
    why_rows = [row for row in findings if row["kind"] in OVERDUE_KINDS or row["kind"] in STALE_KINDS]
    why = _join_unique(row["what_happened"] for row in (why_rows or findings) if row["kind"] != "spreadsheet_not_engagement")
    evidence_rows = findings + [row for row in all_rows if row["kind"] == "spreadsheet_not_engagement" and row not in findings]
    ordered = sorted(findings, key=lambda row: 0 if row["kind"] in OVERDUE_KINDS else 1)
    next_step = _first_action(ordered, "Contact the customer and complete or reschedule the outstanding follow-up.")
    if stale and not overdue:
        next_step = _first_action(ordered, "Contact the customer and confirm the next evidenced interaction.")
    return _action(
        opportunity,
        issue="follow_up",
        group=group,
        priority=priority,
        what_to_do=what,
        why_now=why,
        findings=evidence_rows,
        next_step=next_step,
        due_date=_earliest_due(findings),
    )


def _urgent_action(opportunity: dict, finding: dict, related: list[dict] | None = None) -> dict:
    company = opportunity["company_name"]
    name = opportunity["name"]
    titles = {
        "pricing_request": f"Prepare the requested commercial option for {company} on {name}.",
        "objection": f"Resolve the outstanding customer condition on {company} {name}.",
        "competitor": f"Confirm decision criteria with {company} on {name}.",
        "close_date_past": f"Clarify the close date for {company} {name}.",
        "unanswered_question": f"Answer the stored customer question from {company} on {name}.",
    }
    evidence = [finding, *(related or [])]
    why = finding["what_happened"]
    return _action(
        opportunity,
        issue=finding["kind"],
        group="do_today",
        priority=2,
        what_to_do=titles.get(finding["kind"], finding["action"]),
        why_now=why,
        findings=evidence,
        next_step=finding["action"],
        due_date=opportunity["close_date"],
    )


def _attention_action(opportunity: dict, findings: list[dict], match_rows: dict | None) -> dict:
    company = opportunity["company_name"]
    name = opportunity["name"]
    kinds = {row["kind"] for row in findings}
    if "no_customer_engagement" in kinds and "no_next_action" in kinds:
        what = f"Contact {company} about {name} and record the next action."
    elif "no_customer_engagement" in kinds:
        what = f"Contact {company} about {name}."
    elif "no_next_action" in kinds:
        what = f"Record the next action for {company} on {name}."
    else:
        what = f"Confirm the close date with {company} on {name}."
    if match_rows:
        what = f"{what[:-1]} and decide the match."
    why = _join_unique(row["what_happened"] for row in findings)
    if match_rows:
        why = f"{why} The HubSpot and Excel rows are not a confirmed match."
    next_step = _first_action(findings, "Record the next customer or internal action.")
    if match_rows:
        next_step = f"{next_step} Then confirm or reject the match. Do not match on the name alone."
    evidence = list(findings)
    if match_rows:
        evidence.extend(match_rows["findings"])
    return _action(
        opportunity,
        issue="attention",
        group="do_today",
        priority=3,
        what_to_do=what,
        why_now=why,
        findings=evidence,
        next_step=next_step,
        due_date=opportunity["close_date"],
    )


def _match_action(opportunity: dict, match_rows: dict) -> dict:
    company = opportunity["company_name"]
    name = opportunity["name"]
    kind = match_rows["kind"]
    if kind == "suggested":
        what = f"Decide whether the suggested match for {company} {name} is correct."
        why = "A similar name was suggested. Similar names are not a match until confirmed."
        next_step = "Confirm or reject the suggested match. Do not match on the name alone."
    elif kind == "conflict":
        what = f"Decide which Excel row belongs to {company} {name}."
        why = "The HubSpot deal id is duplicated or conflicting, so the rows stay unmatched."
        next_step = "Review the conflicting Excel rows. Do not invent a match from the name alone."
    elif opportunity["hubspot_ref"] and (opportunity["excel_ref"] or len(match_rows["opportunities"]) > 1):
        what = f"Decide whether HubSpot and Excel describe the same {company} opportunity, {name}."
        why = "The HubSpot deal and Excel row are not a confirmed match."
        next_step = "Review both records and confirm or reject a match. Do not match on similar names alone."
    elif opportunity["hubspot_ref"]:
        what = f"Decide whether an Excel row should exist for {company} {name}."
        why = f"{name} is present in synthetic HubSpot and has no matched Excel row."
        next_step = "Review whether an Excel row should exist. Do not invent a match from the name alone."
    else:
        what = f"Decide whether {company} {name} should be matched to a HubSpot deal."
        why = f"{name} is present in synthetic Excel and has no matched HubSpot deal."
        next_step = "Review the Excel row and HubSpot deal id. Do not match on similar names alone."
    findings = match_rows["findings"]
    if findings:
        why = _join_unique([why, *(_readable_finding_text(row["what_happened"]) for row in findings)])
    return _action(
        opportunity,
        issue="match",
        group="needs_decision",
        priority=4,
        what_to_do=what,
        why_now=why,
        findings=findings,
        next_step=next_step,
        due_date=opportunity["close_date"],
        extra_evidence=opportunity.get("match_evidence") or "",
    )


def _decision_action(opportunity: dict, findings: list[dict], match_rows: dict | None = None) -> dict:
    company = opportunity["company_name"]
    name = opportunity["name"]
    fields = sorted({_discrepancy_field(row) or "source value" for row in findings if row["kind"] == "source_discrepancy"})
    field_text = ", ".join(field.replace("_", " ") for field in fields) or "a material source value"
    what = f"Clarify the {field_text} difference for {company} on {name}."
    why = _join_unique(row["what_happened"] for row in findings)
    next_step = "Compare the HubSpot and Excel values and decide what needs updating. Neither source is marked correct."
    evidence = list(findings)
    if match_rows:
        if match_rows["kind"] == "suggested":
            what = f"Decide the suggested match and clarify the {field_text} difference for {company} on {name}."
            next_step = "Confirm or reject the suggested match, then compare the HubSpot and Excel values. Neither source is marked correct."
        elif match_rows["kind"] == "conflict":
            what = f"Decide which Excel row belongs to {company} {name} and clarify the {field_text} difference."
        else:
            what = f"Decide the match and clarify the {field_text} difference for {company} on {name}."
        why = _join_unique([why, "The HubSpot and Excel rows are not a confirmed match."])
        evidence.extend(match_rows.get("findings") or [])
    return _action(
        opportunity,
        issue="source_decision",
        group="needs_decision",
        priority=4,
        what_to_do=what,
        why_now=why,
        findings=evidence,
        next_step=next_step,
        due_date=opportunity["close_date"],
        extra_evidence=opportunity.get("match_evidence") or "",
    )


def _action(
    opportunity: dict,
    *,
    issue: str,
    group: str,
    priority: int,
    what_to_do: str,
    why_now: str,
    findings: list[dict],
    next_step: str,
    due_date: str,
    extra_evidence: str = "",
) -> dict:
    evidence = _join_sentences(
        part
        for value in [_readable_evidence(extra_evidence), *(_readable_evidence(row["evidence"]) for row in findings if row.get("evidence"))]
        for part in _split_evidence(value)
    )
    evidence_ids = ",".join(dict.fromkeys(part for row in findings for part in (row.get("evidence_ids") or "").split(",") if part))
    return {
        "id": f"{issue}:{opportunity['key']}",
        "issue": issue,
        "group": group,
        "group_label": GROUP_LABELS[group],
        "priority": priority,
        "what_to_do": what_to_do,
        "customer_name": opportunity["company_name"],
        "opportunity_name": opportunity["name"],
        "opportunity_ref": opportunity["link_ref"],
        "opportunity_id": opportunity["id"],
        "why_now": why_now,
        "facts": _join_sentences(
            part
            for row in findings
            for part in _split_evidence(row.get("facts") or row.get("what_happened") or "")
        )
        or why_now,
        "interpretation": _join_unique(row.get("possible_explanations") or "" for row in findings),
        "evidence": _join_sentences(_split_evidence(evidence)) or why_now,
        "evidence_ids": evidence_ids,
        "next_step": next_step,
        "finding_ids": [row["id"] for row in findings],
        "finding_kinds": sorted({row["kind"] for row in findings}),
        "due_date": due_date or "",
        "close_date": opportunity.get("close_date") or "",
        "control_note": CONTROL_NOTE,
        "data_origin": "synthetic",
    }


def _action_sort(row: dict) -> tuple:
    group_rank = GROUP_ORDER.index(row["group"]) if row["group"] in GROUP_ORDER else 9
    due = row["due_date"] or "9999-99-99"
    close = row["close_date"] or "9999-99-99"
    return (group_rank, row["priority"], due, close, row["customer_name"], row["opportunity_name"], row["id"])


def _is_match_finding(row: dict) -> bool:
    return row["kind"] in MATCH_KINDS or _discrepancy_field(row) == "match_unconfirmed"


def _discrepancy_field(row: dict) -> str:
    if row["kind"] != "source_discrepancy":
        identity = row.get("identity_key") or ""
        if "|" in identity:
            return identity.rsplit("|", 1)[-1]
        return ""
    text = row.get("what_happened") or ""
    marker = " differ on "
    if marker in text:
        return text.split(marker, 1)[1].split(" for ", 1)[0].strip()
    identity = row.get("identity_key") or ""
    if "|" in identity:
        return identity.rsplit("|", 1)[-1]
    return ""


def _material_change_text(row: dict) -> bool:
    text = " ".join([row.get("what_happened") or "", row.get("facts") or "", row.get("evidence") or ""]).lower()
    return any(token in text for token in ("deal_value", " value", "stage", "close_date", "close date"))


def _earliest_due(findings: list[dict]) -> str:
    dates = []
    for row in findings:
        if row["kind"] not in OVERDUE_KINDS and row["kind"] != "incomplete_task":
            continue
        dates.extend(re.findall(r"\d{4}-\d{2}-\d{2}", " ".join([row.get("facts") or "", row.get("what_happened") or ""])))
    valid = []
    for value in dates:
        try:
            valid.append(date.fromisoformat(value).isoformat())
        except ValueError:
            continue
    return min(valid) if valid else ""


def _first_action(findings: list[dict], fallback: str) -> str:
    for row in findings:
        if row.get("action"):
            return row["action"]
    return fallback


def _readable_evidence(value: str) -> str:
    text = (value or "").strip()
    if not text:
        return ""
    if text.startswith("{") and text.endswith("}"):
        try:
            payload = json.loads(text)
        except json.JSONDecodeError:
            return text
        parts = []
        if payload.get("reason"):
            parts.append(str(payload["reason"]))
        if payload.get("hubspot_deal_id"):
            parts.append(f"HubSpot deal id {payload['hubspot_deal_id']}")
        if payload.get("excel_hubspot_deal_id") == "":
            parts.append("Excel HubSpot deal id is blank")
        elif payload.get("excel_hubspot_deal_id"):
            parts.append(f"Excel HubSpot deal id {payload['excel_hubspot_deal_id']}")
        if payload.get("company_name"):
            parts.append(str(payload["company_name"]))
        if payload.get("opportunity_name"):
            parts.append(str(payload["opportunity_name"]))
        warnings = payload.get("warnings") or []
        if warnings:
            parts.append("Warnings: " + ", ".join(str(item).replace("_", " ") for item in warnings))
        return ". ".join(parts) or text
    return text


def _readable_finding_text(value: str) -> str:
    text = value or ""
    replacements = {
        "HubSpot and Excel differ on excel_only": "The Excel row has no matched HubSpot deal",
        "HubSpot and Excel differ on hubspot_only": "The HubSpot deal has no matched Excel row",
        "HubSpot and Excel differ on match_unconfirmed": "The suggested match is unconfirmed",
        "differ on excel_only": "is present in Excel and has no matched HubSpot deal",
        "differ on hubspot_only": "is present in HubSpot and has no matched Excel row",
        "differ on match_unconfirmed": "has an unconfirmed suggested match",
        "differ on deal_value": "differ on deal value",
        "differ on close_date": "differ on close date",
        "differ on closed_status": "differ on closed status",
    }
    for old, new in replacements.items():
        text = text.replace(old, new)
    return text


def _split_evidence(value: str) -> list[str]:
    text = (value or "").strip()
    if not text:
        return []
    parts = [part.strip(" .") for part in text.replace(";", ".").split(".")]
    return [part for part in parts if part]


def _join_unique(parts) -> str:
    seen = []
    for part in parts:
        text = (part or "").strip()
        if text and text not in seen:
            seen.append(text)
    return " ".join(seen)


def _join_sentences(parts) -> str:
    seen = []
    for part in parts:
        text = (part or "").strip().rstrip(".")
        if text and text not in seen:
            seen.append(text)
    return ". ".join(seen) + ("." if seen else "")


def _norm(value: str) -> str:
    return "".join(ch for ch in (value or "").lower() if ch.isalnum())
