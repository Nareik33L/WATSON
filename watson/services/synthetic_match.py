"""Synthetic opportunity matching, discrepancies, and review recommendations.

Strong matches come only from an exact, valid, unique HubSpot deal id.
Missing, invalid, and duplicated ids never create a strong match. Similar
names may create a suggestion that stays unconfirmed until a person decides.
This module does not change HubSpot or Excel values and does not send
communications.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from watson.db.models import (
    CustomerContext,
    OpportunityLink,
    OpportunitySnapshot,
    OpportunitySnapshotHistory,
    Recommendation,
    SyntheticDiscrepancy,
    SyntheticExcelExtract,
    SyntheticSourceChange,
)
from watson.seed.synthetic_hubspot import COMPANIES, DEALS
from watson.services.audit import new_id
from watson.services.isolation import IsolationError, assert_synthetic_write
from watson.services.recommendations import record_recommendation
from watson.services.synthetic import ensure_synthetic_environment, read_synthetic_timeline
from watson.tenant import (
    SYNTHETIC_DATA_ORIGIN,
    SYNTHETIC_EXCEL_SOURCE,
    SYNTHETIC_HUBSPOT_SOURCE,
    SYNTHETIC_ORG_ID,
)

CLOSED_STAGES = frozenset({"closed won", "closedwon", "closed lost", "closedlost"})
MALFORMED_CODES = frozenset(
    {
        "excel_id_missing",
        "opportunity_name_missing",
        "company_name_missing",
        "owner_missing",
        "value_missing",
        "value_malformed",
        "currency_missing",
        "currency_unknown",
        "stage_missing",
        "stage_unknown",
        "probability_missing",
        "probability_malformed",
        "close_date_missing",
        "close_date_malformed",
        "forecast_unknown",
        "last_contact_malformed",
        "follow_up_malformed",
    }
)
COMPARE_FIELDS = (
    "deal_value",
    "currency",
    "close_date",
    "stage",
    "owner",
    "forecast_category",
    "probability",
    "last_contact_date",
    "next_step",
    "follow_up_date",
    "closed_status",
)
NAME_ALIASES = (
    ("plantos", "plant os"),
    ("qs ", "quality suite "),
    ("cleanroom", "clean room"),
    ("cleanrooms", "clean rooms"),
)


def run_synthetic_matching(session: Session, organisation_id: str = SYNTHETIC_ORG_ID) -> dict:
    """Match loaded synthetic sources and record review findings."""
    if organisation_id != SYNTHETIC_ORG_ID:
        raise IsolationError("Synthetic matching writes only to org_synthetic.")
    assert_synthetic_write(organisation_id, SYNTHETIC_HUBSPOT_SOURCE, SYNTHETIC_DATA_ORIGIN)
    assert_synthetic_write(organisation_id, SYNTHETIC_EXCEL_SOURCE, SYNTHETIC_DATA_ORIGIN)
    ensure_synthetic_environment(session)
    timeline = read_synthetic_timeline(session)
    hubspot_rows = _hubspot_rows(session, timeline.current_date)
    excel_rows = _excel_rows(session)
    if not hubspot_rows or not excel_rows:
        raise IsolationError("Load synthetic HubSpot and Excel before matching.")
    _record_source_changes(session, hubspot_rows, excel_rows)
    links = _match_rows(session, hubspot_rows, excel_rows)
    findings = _record_discrepancies(session, hubspot_rows, excel_rows, links, timeline.workbook_version)
    recommendations = _record_review_recommendations(session, findings)
    session.flush()
    return {
        "ok": True,
        "organisation_id": SYNTHETIC_ORG_ID,
        "matches": [_link_payload(row) for row in links],
        "discrepancies": [_discrepancy_payload(row) for row in findings],
        "recommendations": len(recommendations),
        "strong": sum(1 for row in links if row.match_state == "strong"),
        "suggested": sum(1 for row in links if row.match_state == "suggested"),
        "conflict": sum(1 for row in links if row.match_state == "conflict"),
        "unmatched": sum(1 for row in links if row.match_state == "unmatched"),
    }


def confirm_suggested_match(
    session: Session,
    *,
    excel_ref: str,
    hubspot_ref: str,
    decided_by: str,
    organisation_id: str = SYNTHETIC_ORG_ID,
) -> OpportunityLink:
    """Confirm one suggested match. Suggestions are never confirmed automatically."""
    return _decide_suggestion(
        session,
        excel_ref=excel_ref,
        hubspot_ref=hubspot_ref,
        decided_by=decided_by,
        organisation_id=organisation_id,
        match_state="confirmed",
    )


def reject_suggested_match(
    session: Session,
    *,
    excel_ref: str,
    hubspot_ref: str,
    decided_by: str,
    organisation_id: str = SYNTHETIC_ORG_ID,
) -> OpportunityLink:
    return _decide_suggestion(
        session,
        excel_ref=excel_ref,
        hubspot_ref=hubspot_ref,
        decided_by=decided_by,
        organisation_id=organisation_id,
        match_state="rejected",
    )


def _decide_suggestion(
    session: Session,
    *,
    excel_ref: str,
    hubspot_ref: str,
    decided_by: str,
    organisation_id: str,
    match_state: str,
) -> OpportunityLink:
    if organisation_id != SYNTHETIC_ORG_ID:
        raise IsolationError("Synthetic match decisions stay on org_synthetic.")
    assert_synthetic_write(organisation_id, SYNTHETIC_EXCEL_SOURCE, SYNTHETIC_DATA_ORIGIN)
    link = session.scalars(
        select(OpportunityLink).where(
            OpportunityLink.organisation_id == SYNTHETIC_ORG_ID,
            OpportunityLink.excel_ref == excel_ref,
            OpportunityLink.hubspot_ref == hubspot_ref,
        )
    ).first()
    if link is None or link.match_state != "suggested":
        raise IsolationError("Only a suggested match can be confirmed or rejected.")
    link.match_state = match_state
    link.decided_by = decided_by
    link.decided_at = datetime.now(timezone.utc)
    session.flush()
    return link


def _hubspot_rows(session: Session, as_of) -> dict[str, dict]:
    companies = {row["id"]: row["name"] for row in COMPANIES}
    snapshots = list(
        session.scalars(
            select(OpportunitySnapshot).where(
                OpportunitySnapshot.organisation_id == SYNTHETIC_ORG_ID,
                OpportunitySnapshot.source_system == SYNTHETIC_HUBSPOT_SOURCE,
            )
        )
    )
    customers = {
        row.source_customer_id: row.display_name
        for row in session.scalars(
            select(CustomerContext).where(
                CustomerContext.organisation_id == SYNTHETIC_ORG_ID,
                CustomerContext.source_system == SYNTHETIC_HUBSPOT_SOURCE,
            )
        )
    }
    rows = {}
    for snapshot in snapshots:
        deal = next((item for item in DEALS if item["id"] == snapshot.source_opportunity_id), None)
        version = _current_deal_version(deal, as_of) if deal else {}
        company_name = customers.get(snapshot.customer_ref) or companies.get(snapshot.customer_ref, snapshot.customer_ref)
        rows[snapshot.source_opportunity_id] = {
            "id": snapshot.source_opportunity_id,
            "company_name": company_name,
            "opportunity_name": snapshot.display_name,
            "deal_value": snapshot.value,
            "currency": snapshot.currency,
            "owner": snapshot.owner_name,
            "stage": snapshot.stage_label or snapshot.stage,
            "probability": "",
            "close_date": snapshot.close_date,
            "forecast_category": "",
            "last_contact_date": (snapshot.last_customer_engagement_at or "")[:10],
            "next_step": str(version.get("next_step") or ""),
            "follow_up_date": "",
            "closed_status": _closed_status(snapshot.stage_label or snapshot.stage),
            "snapshot_id": snapshot.id,
            "last_record_update_at": snapshot.last_record_update_at,
        }
    return rows


def _excel_rows(session: Session) -> dict[str, dict]:
    rows = {}
    for extract in session.scalars(
        select(SyntheticExcelExtract).where(SyntheticExcelExtract.organisation_id == SYNTHETIC_ORG_ID)
    ):
        warnings = json.loads(extract.validation_warnings or "[]")
        codes = {item.get("code") for item in warnings}
        rows[extract.excel_opportunity_id] = {
            "id": extract.excel_opportunity_id,
            "hubspot_deal_id": extract.hubspot_deal_id,
            "company_name": extract.company_name,
            "opportunity_name": extract.opportunity_name,
            "deal_value": extract.deal_value,
            "currency": extract.currency,
            "owner": extract.owner,
            "stage": extract.stage,
            "probability": extract.probability,
            "close_date": extract.close_date,
            "forecast_category": extract.forecast_category,
            "last_contact_date": extract.last_contact_date,
            "next_step": extract.next_step,
            "follow_up_date": extract.follow_up_date,
            "closed_status": _closed_status(extract.stage),
            "workbook_version": extract.workbook_version,
            "validation_status": extract.validation_status,
            "warning_codes": codes,
            "malformed": bool(codes & MALFORMED_CODES),
            "extract_id": extract.id,
        }
    return rows


def _match_rows(session: Session, hubspot_rows: dict[str, dict], excel_rows: dict[str, dict]) -> list[OpportunityLink]:
    id_counts: dict[str, int] = {}
    for row in excel_rows.values():
        deal_id = row["hubspot_deal_id"]
        if deal_id:
            id_counts[deal_id] = id_counts.get(deal_id, 0) + 1
    claimed_hubspot: set[str] = set()
    claimed_excel: set[str] = set()
    links: list[OpportunityLink] = []
    for excel in excel_rows.values():
        deal_id = excel["hubspot_deal_id"]
        if excel["malformed"]:
            links.append(
                _upsert_link(
                    session,
                    hubspot_ref="",
                    excel_ref=excel["id"],
                    match_state="unmatched",
                    rule_id="malformed_row",
                    evidence={
                        "reason": "A malformed Excel row does not create a match.",
                        "warnings": sorted(excel["warning_codes"]),
                        "reliable": False,
                    },
                )
            )
            claimed_excel.add(excel["id"])
            continue
        if not deal_id:
            suggestion = _name_suggestion(excel, hubspot_rows, claimed_hubspot)
            if suggestion is None:
                links.append(
                    _upsert_link(
                        session,
                        hubspot_ref="",
                        excel_ref=excel["id"],
                        match_state="unmatched",
                        rule_id="missing_hubspot_id",
                        evidence={
                            "reason": "HubSpot deal id is blank. Names alone do not create a match.",
                            "reliable": False,
                        },
                    )
                )
            else:
                links.append(
                    _upsert_link(
                        session,
                        hubspot_ref=suggestion["id"],
                        excel_ref=excel["id"],
                        match_state="suggested",
                        rule_id="similar_name",
                        evidence={
                            "reason": (
                                "Company names agree and opportunity names are similar, "
                                "but the Excel row has no HubSpot deal id. Confirmation is required."
                            ),
                            "hubspot_name": suggestion["opportunity_name"],
                            "excel_name": excel["opportunity_name"],
                            "company_name": excel["company_name"],
                            "reliable": False,
                        },
                    )
                )
            claimed_excel.add(excel["id"])
            continue
        if deal_id not in hubspot_rows:
            links.append(
                _upsert_link(
                    session,
                    hubspot_ref="",
                    excel_ref=excel["id"],
                    match_state="unmatched",
                    rule_id="invalid_hubspot_id",
                    evidence={
                        "reason": f"HubSpot deal id {deal_id} is invalid. Similar names were not used to resolve it.",
                        "hubspot_deal_id": deal_id,
                        "reliable": False,
                    },
                )
            )
            claimed_excel.add(excel["id"])
            continue
        if id_counts.get(deal_id, 0) > 1:
            links.append(
                _upsert_link(
                    session,
                    hubspot_ref=deal_id,
                    excel_ref=excel["id"],
                    match_state="conflict",
                    rule_id="duplicate_hubspot_id",
                    evidence={
                        "reason": (
                            f"HubSpot deal id {deal_id} is duplicated on more than one Excel row. "
                            "The duplicate was not resolved by name."
                        ),
                        "hubspot_deal_id": deal_id,
                        "reliable": False,
                    },
                )
            )
            claimed_excel.add(excel["id"])
            continue
        links.append(
            _upsert_link(
                session,
                hubspot_ref=deal_id,
                excel_ref=excel["id"],
                match_state="strong",
                rule_id="exact_unique_hubspot_id",
                evidence={
                    "reason": "Exact, valid, and unique HubSpot deal id.",
                    "hubspot_deal_id": deal_id,
                    "reliable": True,
                },
            )
        )
        claimed_hubspot.add(deal_id)
        claimed_excel.add(excel["id"])
    for hubspot in hubspot_rows.values():
        if hubspot["id"] in claimed_hubspot:
            continue
        existing = [
            link
            for link in links
            if link.hubspot_ref == hubspot["id"] and link.match_state in {"suggested", "confirmed", "conflict"}
        ]
        if existing:
            continue
        links.append(
            _upsert_link(
                session,
                hubspot_ref=hubspot["id"],
                excel_ref="",
                match_state="unmatched",
                rule_id="hubspot_only",
                evidence={
                    "reason": "This HubSpot opportunity has no strong Excel match.",
                    "reliable": False,
                },
            )
        )
    return links


def _name_suggestion(excel: dict, hubspot_rows: dict[str, dict], claimed_hubspot: set[str]) -> dict | None:
    excel_company = _normalize_name(excel["company_name"])
    excel_name = _normalize_name(excel["opportunity_name"])
    if not excel_company or not excel_name:
        return None
    candidates = []
    for hubspot in hubspot_rows.values():
        if hubspot["id"] in claimed_hubspot:
            continue
        if _normalize_name(hubspot["company_name"]) != excel_company:
            continue
        if _names_similar(excel_name, _normalize_name(hubspot["opportunity_name"])):
            candidates.append(hubspot)
    if len(candidates) == 1:
        return candidates[0]
    return None


def _record_discrepancies(
    session: Session,
    hubspot_rows: dict[str, dict],
    excel_rows: dict[str, dict],
    links: list[OpportunityLink],
    workbook_version: str,
) -> list[SyntheticDiscrepancy]:
    now = datetime.now(timezone.utc)
    seen_keys: set[str] = set()
    findings: list[SyntheticDiscrepancy] = []
    compared_hubspot: set[str] = set()
    compared_excel: set[str] = set()
    for link in links:
        if link.match_state in {"strong", "confirmed"} and link.hubspot_ref and link.excel_ref:
            hubspot = hubspot_rows[link.hubspot_ref]
            excel = excel_rows[link.excel_ref]
            compared_hubspot.add(hubspot["id"])
            compared_excel.add(excel["id"])
            for field in COMPARE_FIELDS:
                hubspot_value = _display(hubspot.get(field))
                excel_value = _display(excel.get(field))
                if _values_agree(field, hubspot_value, excel_value):
                    continue
                findings.append(
                    _upsert_discrepancy(
                        session,
                        hubspot_ref=hubspot["id"],
                        excel_ref=excel["id"],
                        field_name=field,
                        hubspot_value=hubspot_value,
                        excel_value=excel_value,
                        workbook_version=workbook_version or excel["workbook_version"],
                        now=now,
                    )
                )
                seen_keys.add(findings[-1].identity_key)
        elif link.match_state == "suggested" and link.hubspot_ref and link.excel_ref:
            hubspot = hubspot_rows[link.hubspot_ref]
            excel = excel_rows[link.excel_ref]
            findings.append(
                _upsert_discrepancy(
                    session,
                    hubspot_ref=link.hubspot_ref,
                    excel_ref=link.excel_ref,
                    field_name="match_unconfirmed",
                    hubspot_value=hubspot.get("opportunity_name", ""),
                    excel_value=excel.get("opportunity_name", ""),
                    workbook_version=workbook_version,
                    now=now,
                    explanation=(
                        "A similar name was suggested, but the match is unconfirmed. "
                        "Names alone did not create a match."
                    ),
                )
            )
            seen_keys.add(findings[-1].identity_key)
            for field in COMPARE_FIELDS:
                hubspot_value = _display(hubspot.get(field))
                excel_value = _display(excel.get(field))
                if _values_agree(field, hubspot_value, excel_value):
                    continue
                findings.append(
                    _upsert_discrepancy(
                        session,
                        hubspot_ref=hubspot["id"],
                        excel_ref=excel["id"],
                        field_name=field,
                        hubspot_value=hubspot_value,
                        excel_value=excel_value,
                        workbook_version=workbook_version or excel["workbook_version"],
                        now=now,
                        explanation=(
                            f"{field} differs on a suggested name match that is still unconfirmed. "
                            "Neither value is chosen as correct."
                        ),
                    )
                )
                seen_keys.add(findings[-1].identity_key)
    for hubspot in hubspot_rows.values():
        if hubspot["id"] in compared_hubspot:
            continue
        if any(link.hubspot_ref == hubspot["id"] and link.match_state == "suggested" for link in links):
            continue
        findings.append(
            _upsert_discrepancy(
                session,
                hubspot_ref=hubspot["id"],
                excel_ref="",
                field_name="hubspot_only",
                hubspot_value=hubspot["opportunity_name"],
                excel_value="not recorded",
                workbook_version=workbook_version,
                now=now,
            )
        )
        seen_keys.add(findings[-1].identity_key)
    for excel in excel_rows.values():
        if excel["id"] in compared_excel:
            continue
        if any(link.excel_ref == excel["id"] and link.match_state == "suggested" for link in links):
            continue
        findings.append(
            _upsert_discrepancy(
                session,
                hubspot_ref="",
                excel_ref=excel["id"],
                field_name="excel_only",
                hubspot_value="not recorded",
                excel_value=excel["opportunity_name"] or excel["id"],
                workbook_version=workbook_version or excel["workbook_version"],
                now=now,
            )
        )
        seen_keys.add(findings[-1].identity_key)
    for change in session.scalars(
        select(SyntheticSourceChange).where(SyntheticSourceChange.organisation_id == SYNTHETIC_ORG_ID)
    ):
        other_source_changed = _other_source_changed(session, change)
        if other_source_changed:
            continue
        field_name = f"{change.source_system}_only_change"
        findings.append(
            _upsert_discrepancy(
                session,
                hubspot_ref=change.opportunity_ref if change.source_system == SYNTHETIC_HUBSPOT_SOURCE else "",
                excel_ref=change.opportunity_ref if change.source_system == SYNTHETIC_EXCEL_SOURCE else "",
                field_name=field_name,
                hubspot_value=change.current_value if change.source_system == SYNTHETIC_HUBSPOT_SOURCE else change.previous_value,
                excel_value=change.current_value if change.source_system == SYNTHETIC_EXCEL_SOURCE else change.previous_value,
                workbook_version=workbook_version or change.workbook_version,
                now=now,
                explanation=(
                    f"{change.source_system} changed {change.field_name} from "
                    f"{change.previous_value or 'blank'} to {change.current_value or 'blank'} "
                    f"at {change.changed_at}. The other source did not record that change."
                ),
            )
        )
        seen_keys.add(findings[-1].identity_key)
    current = list(
        session.scalars(
            select(SyntheticDiscrepancy).where(SyntheticDiscrepancy.organisation_id == SYNTHETIC_ORG_ID)
        )
    )
    for row in current:
        if row.identity_key not in seen_keys and row.status != "resolved":
            row.status = "resolved"
            row.updated_at = now
    session.flush()
    return [
        row
        for row in session.scalars(
            select(SyntheticDiscrepancy).where(
                SyntheticDiscrepancy.organisation_id == SYNTHETIC_ORG_ID,
                SyntheticDiscrepancy.status != "resolved",
            )
        )
    ]


def _record_source_changes(session: Session, hubspot_rows: dict[str, dict], excel_rows: dict[str, dict]) -> None:
    now = datetime.now(timezone.utc)
    history = list(
        session.scalars(
            select(OpportunitySnapshotHistory).where(
                OpportunitySnapshotHistory.organisation_id == SYNTHETIC_ORG_ID
            )
        )
    )
    snapshots = {
        (row.source_system, row.source_opportunity_id): row
        for row in session.scalars(
            select(OpportunitySnapshot).where(OpportunitySnapshot.organisation_id == SYNTHETIC_ORG_ID)
        )
    }
    for item in history:
        current = snapshots.get((item.source_system, item.source_opportunity_id))
        if current is None:
            continue
        for field, previous, latest in (
            ("deal_value", item.value, current.value),
            ("close_date", item.close_date, current.close_date),
            ("stage", item.stage_label or item.stage, current.stage_label or current.stage),
            ("owner", item.owner_name, current.owner_name),
        ):
            if (previous or "") == (latest or ""):
                continue
            _upsert_change(
                session,
                source_system=item.source_system,
                opportunity_ref=item.source_opportunity_id,
                field_name=field,
                previous_value=previous or "",
                current_value=latest or "",
                changed_at=current.last_record_update_at or item.recorded_at.isoformat(),
                workbook_version="",
                evidence=f"snapshot_history:{item.id}",
                now=now,
            )
    extracts = list(
        session.scalars(
            select(SyntheticExcelExtract).where(SyntheticExcelExtract.organisation_id == SYNTHETIC_ORG_ID)
        )
    )
    for extract in extracts:
        previous_rows = [
            item
            for item in history
            if item.source_system == SYNTHETIC_EXCEL_SOURCE
            and item.source_opportunity_id == extract.excel_opportunity_id
        ]
        if not previous_rows:
            continue
        previous = previous_rows[-1]
        previous_summary = _parse_summary(previous.summary)
        current_summary = {
            "next_step": extract.next_step,
            "forecast_category": extract.forecast_category,
            "last_contact_date": extract.last_contact_date,
            "follow_up_date": extract.follow_up_date,
        }
        for field, latest in (
            ("next_step", extract.next_step),
            ("forecast_category", extract.forecast_category),
            ("last_contact_date", extract.last_contact_date),
            ("follow_up_date", extract.follow_up_date),
        ):
            earlier = str(previous_summary.get(field) or "")
            if earlier == (latest or ""):
                continue
            _upsert_change(
                session,
                source_system=SYNTHETIC_EXCEL_SOURCE,
                opportunity_ref=extract.excel_opportunity_id,
                field_name=field,
                previous_value=earlier,
                current_value=latest or "",
                changed_at=extract.workbook_version,
                workbook_version=extract.workbook_version,
                evidence=f"excel_extract:{extract.id}",
                now=now,
            )
        _ = current_summary
    _ = hubspot_rows
    _ = excel_rows


def _record_review_recommendations(session: Session, findings: list[SyntheticDiscrepancy]) -> list[Recommendation]:
    rows = []
    for finding in findings:
        text = (
            f"What differs: {finding.field_name}. "
            f"HubSpot value: {finding.hubspot_value or 'blank'}. "
            f"Excel value: {finding.excel_value or 'blank'}. "
            f"Supporting source and evidence: {finding.supporting_evidence}. "
            f"Why it matters: {finding.why_it_matters} "
            f"Review next: {finding.review_action} "
            f"Facts: {finding.facts} "
            f"Possible explanations: {finding.possible_explanations} "
            "Neither source is treated as automatically correct."
        )
        rows.append(
            record_recommendation(
                session,
                organisation_id=SYNTHETIC_ORG_ID,
                opportunity_ref=finding.hubspot_ref or finding.excel_ref,
                customer_ref="",
                action_key="review_discrepancy",
                basis_key=finding.identity_key,
                evidence_ids=[item for item in finding.evidence_ids.split(",") if item],
                circumstances={
                    "field": finding.field_name,
                    "hubspot": finding.hubspot_value,
                    "excel": finding.excel_value,
                    "why_it_matters": finding.why_it_matters,
                    "review_action": finding.review_action,
                    "status": finding.status,
                },
                text=text,
                kind="review",
                data_origin=SYNTHETIC_DATA_ORIGIN,
            )
        )
    return rows


def _upsert_link(
    session: Session,
    *,
    hubspot_ref: str,
    excel_ref: str,
    match_state: str,
    rule_id: str,
    evidence: dict,
) -> OpportunityLink:
    query = select(OpportunityLink).where(OpportunityLink.organisation_id == SYNTHETIC_ORG_ID)
    if excel_ref:
        query = query.where(OpportunityLink.excel_ref == excel_ref)
    else:
        query = query.where(
            OpportunityLink.hubspot_ref == hubspot_ref,
            OpportunityLink.excel_ref == "",
        )
    current = session.scalars(query).first()
    payload = json.dumps(evidence, sort_keys=True)
    if current is None:
        current = OpportunityLink(
            id=new_id("lnk"),
            organisation_id=SYNTHETIC_ORG_ID,
            hubspot_ref=hubspot_ref,
            excel_ref=excel_ref,
            match_state=match_state,
            rule_id=rule_id,
            evidence=payload,
        )
        session.add(current)
        session.flush()
        return current
    if current.match_state in {"confirmed", "rejected"}:
        return current
    current.match_state = match_state
    current.rule_id = rule_id
    current.evidence = payload
    session.flush()
    return current


def _upsert_discrepancy(
    session: Session,
    *,
    hubspot_ref: str,
    excel_ref: str,
    field_name: str,
    hubspot_value: str,
    excel_value: str,
    workbook_version: str,
    now: datetime,
    explanation: str = "",
) -> SyntheticDiscrepancy:
    identity = "|".join([hubspot_ref, excel_ref, field_name])
    current = session.scalars(
        select(SyntheticDiscrepancy).where(
            SyntheticDiscrepancy.organisation_id == SYNTHETIC_ORG_ID,
            SyntheticDiscrepancy.identity_key == identity,
        )
    ).first()
    facts = (
        f"HubSpot {field_name} is {hubspot_value or 'blank'}. "
        f"Excel {field_name} is {excel_value or 'blank'}."
    )
    possible = _possible_explanations(field_name)
    why = _why_it_matters(field_name)
    review = _review_action(field_name)
    text = explanation or (
        f"{field_name} differs between the synthetic HubSpot source and the Excel workbook. "
        "The difference is recorded for review. Neither value is chosen as correct."
    )
    evidence = ",".join(item for item in [hubspot_ref, excel_ref] if item)
    supporting = _supporting_evidence(hubspot_ref, excel_ref)
    if current is None:
        current = SyntheticDiscrepancy(
            id=new_id("dsc"),
            organisation_id=SYNTHETIC_ORG_ID,
            identity_key=identity,
            hubspot_ref=hubspot_ref,
            excel_ref=excel_ref,
            field_name=field_name,
            hubspot_value=hubspot_value,
            excel_value=excel_value,
            explanation=text,
            why_it_matters=why,
            review_action=review,
            evidence_ids=evidence,
            supporting_evidence=supporting,
            facts=facts,
            possible_explanations=possible,
            status="new",
            first_seen_version=workbook_version,
            last_seen_version=workbook_version,
            created_at=now,
            updated_at=now,
        )
        session.add(current)
        session.flush()
        return current
    changed = current.hubspot_value != hubspot_value or current.excel_value != excel_value
    current.hubspot_value = hubspot_value
    current.excel_value = excel_value
    current.explanation = text
    current.why_it_matters = why
    current.review_action = review
    current.evidence_ids = evidence
    current.supporting_evidence = supporting
    current.facts = facts
    current.possible_explanations = possible
    current.last_seen_version = workbook_version
    current.status = "changed" if changed else "existing"
    current.updated_at = now
    session.flush()
    return current


def _upsert_change(
    session: Session,
    *,
    source_system: str,
    opportunity_ref: str,
    field_name: str,
    previous_value: str,
    current_value: str,
    changed_at: str,
    workbook_version: str,
    evidence: str,
    now: datetime,
) -> None:
    existing = session.scalars(
        select(SyntheticSourceChange).where(
            SyntheticSourceChange.organisation_id == SYNTHETIC_ORG_ID,
            SyntheticSourceChange.source_system == source_system,
            SyntheticSourceChange.opportunity_ref == opportunity_ref,
            SyntheticSourceChange.field_name == field_name,
            SyntheticSourceChange.changed_at == changed_at,
            SyntheticSourceChange.current_value == current_value,
        )
    ).first()
    if existing is not None:
        return
    session.add(
        SyntheticSourceChange(
            id=new_id("sch"),
            organisation_id=SYNTHETIC_ORG_ID,
            source_system=source_system,
            opportunity_ref=opportunity_ref,
            field_name=field_name,
            previous_value=previous_value,
            current_value=current_value,
            changed_at=changed_at,
            workbook_version=workbook_version,
            evidence=evidence,
            created_at=now,
        )
    )
    session.flush()


def _other_source_changed(session: Session, change: SyntheticSourceChange) -> bool:
    other = SYNTHETIC_EXCEL_SOURCE if change.source_system == SYNTHETIC_HUBSPOT_SOURCE else SYNTHETIC_HUBSPOT_SOURCE
    counterpart = _counterpart_ref(session, change)
    if not counterpart:
        return False
    rows = session.scalars(
        select(SyntheticSourceChange).where(
            SyntheticSourceChange.organisation_id == SYNTHETIC_ORG_ID,
            SyntheticSourceChange.source_system == other,
            SyntheticSourceChange.opportunity_ref == counterpart,
            SyntheticSourceChange.field_name == change.field_name,
        )
    ).first()
    return rows is not None


def _counterpart_ref(session: Session, change: SyntheticSourceChange) -> str:
    if change.source_system == SYNTHETIC_HUBSPOT_SOURCE:
        link = session.scalars(
            select(OpportunityLink).where(
                OpportunityLink.organisation_id == SYNTHETIC_ORG_ID,
                OpportunityLink.hubspot_ref == change.opportunity_ref,
                OpportunityLink.match_state.in_(("strong", "confirmed")),
            )
        ).first()
        return link.excel_ref if link else ""
    link = session.scalars(
        select(OpportunityLink).where(
            OpportunityLink.organisation_id == SYNTHETIC_ORG_ID,
            OpportunityLink.excel_ref == change.opportunity_ref,
            OpportunityLink.match_state.in_(("strong", "confirmed")),
        )
    ).first()
    return link.hubspot_ref if link else ""


def _current_deal_version(deal: dict | None, as_of) -> dict:
    if not deal:
        return {}
    chosen = {}
    for version in deal["versions"]:
        day = str(version.get("modified") or "")[:10]
        if day and day <= as_of.isoformat():
            chosen = version
    return chosen


def _closed_status(stage: str) -> str:
    return "closed" if (stage or "").strip().lower() in CLOSED_STAGES else "open"


def _display(value) -> str:
    text = "" if value is None else str(value).strip()
    return text if text else "not recorded"


def _values_agree(field: str, hubspot_value: str, excel_value: str) -> bool:
    if field == "stage":
        return hubspot_value.strip().lower() == excel_value.strip().lower()
    if field in {"deal_value", "probability"}:
        return hubspot_value == excel_value
    return hubspot_value == excel_value


def _normalize_name(value: str) -> str:
    text = (value or "").strip().lower()
    for source, target in NAME_ALIASES:
        text = text.replace(source, target)
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return " ".join(text.split())


def _names_similar(left: str, right: str) -> bool:
    if not left or not right:
        return False
    if left == right or left in right or right in left:
        return True
    left_tokens = set(left.split())
    right_tokens = set(right.split())
    if not left_tokens or not right_tokens:
        return False
    overlap = left_tokens & right_tokens
    return len(overlap) >= 2 and (len(overlap) / len(left_tokens | right_tokens)) >= 0.4


def _supporting_evidence(hubspot_ref: str, excel_ref: str) -> str:
    parts = []
    if hubspot_ref:
        parts.append(f"synthetic_hubspot {hubspot_ref}")
    if excel_ref:
        parts.append(f"synthetic_excel {excel_ref}")
    return "; ".join(parts) if parts else "no source ref recorded"


def _why_it_matters(field_name: str) -> str:
    reasons = {
        "deal_value": "The two sources disagree on commercial value, so a forecast or proposal can use the wrong figure.",
        "currency": "A deal value cannot be compared or reported safely while the currencies differ.",
        "close_date": "The forecast close month can be wrong if HubSpot and Excel keep different close dates.",
        "stage": "Pipeline reporting can treat the deal as further along, or less far, than the other source.",
        "owner": "Follow-up can go to the wrong person if the sources name different owners.",
        "forecast_category": "The Excel forecast can disagree with the HubSpot stage and change the reported pipeline.",
        "probability": "An Excel probability cannot be checked against HubSpot when the sources do not record the same figure.",
        "last_contact_date": "A spreadsheet last-contact date can be mistaken for customer engagement if the dates are not reviewed.",
        "next_step": "The next commercial action can be unclear if HubSpot and Excel record different next steps.",
        "follow_up_date": "A missed or stale follow-up can stay hidden if only one source records a follow-up date.",
        "closed_status": "One source can treat the deal as closed while the other still works it as open.",
        "hubspot_only": "A HubSpot opportunity missing from Excel can drop out of the workbook review.",
        "excel_only": "An Excel opportunity missing from HubSpot can drop out of the CRM review.",
        "match_unconfirmed": "Field differences cannot be treated as a confirmed discrepancy until the suggested match is confirmed or rejected.",
        "synthetic_hubspot_only_change": "HubSpot changed while Excel did not, so the discrepancy may be new or widening.",
        "synthetic_excel_only_change": "Excel changed while HubSpot did not, so the discrepancy may be new or widening.",
    }
    return reasons.get(
        field_name,
        "The sources disagree, so a later review can use the wrong commercial picture if the difference is ignored.",
    )


def _possible_explanations(field_name: str) -> str:
    return (
        f"Possible explanations include a later edit in one source, a delayed update, "
        f"or incomplete information in {field_name}. These are possibilities, not verified facts."
    )


def _review_action(field_name: str) -> str:
    actions = {
        "deal_value": "Review both values with the owner. Do not pick one value as correct.",
        "currency": "Review the currency on both records before using either figure.",
        "close_date": "Review both close dates and confirm the current customer date.",
        "stage": "Review both stages against the latest customer evidence.",
        "owner": "Review which owner currently holds the opportunity.",
        "forecast_category": "Review the Excel forecast against the HubSpot stage.",
        "probability": "Review the Excel probability. HubSpot does not record a probability in this pack.",
        "last_contact_date": "Review both last-contact dates. A spreadsheet date is not customer engagement.",
        "next_step": "Review both next steps. An empty value in one source is not proof about the other.",
        "follow_up_date": "Review the Excel follow-up date. HubSpot does not record this field in this pack.",
        "closed_status": "Review whether the opportunity is open or closed in each source.",
        "hubspot_only": "Review why this HubSpot opportunity is missing from Excel.",
        "excel_only": "Review why this Excel opportunity is missing from HubSpot.",
        "match_unconfirmed": "Confirm or reject the suggested match. Do not treat names as a match.",
        "synthetic_hubspot_only_change": "Review the HubSpot change. Excel has not recorded the same change.",
        "synthetic_excel_only_change": "Review the Excel change. HubSpot has not recorded the same change.",
    }
    return actions.get(field_name, "Review both source values. Do not change either source automatically.")


def _parse_summary(summary: str) -> dict:
    try:
        payload = json.loads(summary or "{}")
    except json.JSONDecodeError:
        return {}
    return payload if isinstance(payload, dict) else {}


def _link_payload(row: OpportunityLink) -> dict:
    return {
        "hubspot_ref": row.hubspot_ref,
        "excel_ref": row.excel_ref,
        "match_state": row.match_state,
        "rule_id": row.rule_id,
        "evidence": row.evidence,
    }


def _discrepancy_payload(row: SyntheticDiscrepancy) -> dict:
    return {
        "hubspot_ref": row.hubspot_ref,
        "excel_ref": row.excel_ref,
        "field_name": row.field_name,
        "hubspot_value": row.hubspot_value,
        "excel_value": row.excel_value,
        "status": row.status,
        "explanation": row.explanation,
        "why_it_matters": row.why_it_matters,
        "review_action": row.review_action,
        "supporting_evidence": row.supporting_evidence,
        "facts": row.facts,
        "possible_explanations": row.possible_explanations,
    }
