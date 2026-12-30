"""Synthetic timeline demonstration control.

Advances a synthetic date on org_synthetic, releases scheduled HubSpot
events and the workbook version that belongs to that date, then re-runs
matching. It does not change the real system clock, Helios, live data, or
automated test stores. The labelled cockpit remains later work.
"""

from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from watson.db.models import (
    ActivityContext,
    ContextSource,
    OpportunitySnapshot,
    Recommendation,
    SyntheticDiscrepancy,
    SyntheticExcelExtract,
)
from watson.seed.synthetic_excel import VERSIONS, version_for_date
from watson.seed.synthetic_hubspot import ACTIVITIES, DEALS
from watson.services.isolation import IsolationError, assert_timeline_write
from watson.services.synthetic import (
    advance_synthetic_timeline,
    ensure_synthetic_environment,
    read_synthetic_timeline,
    reset_synthetic,
)
from watson.services.synthetic_excel import load_synthetic_excel
from watson.services.synthetic_hubspot import load_synthetic_hubspot
from watson.services.synthetic_match import run_synthetic_matching
from watson.services.synthetic_monitor import run_synthetic_monitoring
from watson.tenant import (
    SYNTHETIC_DATA_ORIGIN,
    SYNTHETIC_EXCEL_SOURCE,
    SYNTHETIC_HUBSPOT_SOURCE,
    SYNTHETIC_ORG_ID,
)

STALE_ENGAGEMENT_DAYS = 14
WESTMERE_MEETING = date(2026, 2, 27)
QUILL_TASK_DUE = date(2026, 3, 6)
HARBOUR_PRICING_EMAIL = "syn_em_harbour_pricing"
WESTMERE_LATER_NOTE = "syn_nt_westmere_later"


def read_synthetic_demonstration(session: Session) -> dict:
    """Return the current synthetic demonstration state without loading sources."""
    ensure_synthetic_environment(session)
    return _state(session)


def start_synthetic_demonstration(session: Session) -> dict:
    """Load the start demonstration onto org_synthetic. Startup itself stays empty."""
    ensure_synthetic_environment(session)
    timeline = read_synthetic_timeline(session)
    assert_timeline_write(timeline.organisation_id, timeline.data_origin)
    _release_due_sources(session)
    return _state(session)


def advance_synthetic_demonstration(session: Session, *, days: int = 0, weeks: int = 0) -> dict:
    """Advance the synthetic date and release every event that is now due."""
    if not _demonstration_loaded(session):
        start_synthetic_demonstration(session)
    advance_synthetic_timeline(session, days=days, weeks=weeks)
    _release_due_sources(session)
    return _state(session)


def reset_synthetic_demonstration(session: Session) -> dict:
    """Return org_synthetic to the start demonstration. Other environments stay unchanged."""
    reset_synthetic(session)
    return start_synthetic_demonstration(session)


def _release_due_sources(session: Session) -> None:
    timeline = read_synthetic_timeline(session)
    assert_timeline_write(timeline.organisation_id, timeline.data_origin)
    previously = list(timeline.released_event_ids or [])
    load_synthetic_hubspot(session)
    load_synthetic_excel(session)
    run_synthetic_matching(session)
    run_synthetic_monitoring(session)
    due = _due_event_ids(timeline.current_date)
    released = list(dict.fromkeys([*previously, *due]))
    timeline.released_event_ids = released
    timeline.workbook_version = version_for_date(timeline.current_date)
    session.flush()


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


def _due_event_ids(as_of: date) -> list[str]:
    due = []
    for activity in ACTIVITIES:
        if _on_or_before(activity["occurred"], as_of):
            due.append(activity["id"])
    for deal in DEALS:
        for version in deal["versions"]:
            if _on_or_before(version["modified"], as_of):
                due.append(f"{deal['id']}:{version['modified']}")
    for version, meta in VERSIONS.items():
        if as_of >= meta["effective_date"]:
            due.append(f"excel:{version}")
    return due


def _state(session: Session) -> dict:
    timeline = read_synthetic_timeline(session)
    loaded = _demonstration_loaded(session)
    version = timeline.workbook_version or (version_for_date(timeline.current_date) if loaded else "")
    version_meta = VERSIONS.get(version) or {}
    released_ids = list(timeline.released_event_ids or [])
    events = _event_catalog()
    released = [item for item in events if item["id"] in released_ids or _event_due(item, timeline.current_date, loaded)]
    upcoming = [item for item in events if item not in released]
    return {
        "organisation_id": SYNTHETIC_ORG_ID,
        "data_origin": SYNTHETIC_DATA_ORIGIN,
        "label": "Synthetic sales environment",
        "start_date": timeline.start_date.isoformat(),
        "current_date": timeline.current_date.isoformat(),
        "workbook_version": version,
        "workbook_label": str(version_meta.get("label") or ""),
        "workbook_effective_date": version_meta["effective_date"].isoformat() if version_meta else "",
        "last_advance_amount": timeline.last_advance_amount,
        "last_advance_unit": timeline.last_advance_unit,
        "loaded": loaded,
        "real_clock_unchanged": True,
        "real_clock_note": "The synthetic date is independent of the real system clock.",
        "released_event_ids": released_ids,
        "released_events": released,
        "upcoming_events": upcoming,
        "scenarios": _scenarios(session, timeline.current_date, loaded),
        "attention": _attention(session, timeline.current_date, loaded),
        "discrepancies": _discrepancy_counts(session),
        "recommendations": _count(session, Recommendation),
        "activities": _count(session, ActivityContext),
        "cockpit_note": "This timeline writes only to the synthetic organisation. Helios and live views stay separate.",
    }


def _event_catalog() -> list[dict]:
    events = [
        {
            "id": HARBOUR_PRICING_EMAIL,
            "date": "2026-03-06",
            "kind": "customer_email",
            "label": "Harbour inbound pricing email",
        },
        {
            "id": "syn_dl_harbour_plant:2026-03-09T11:00:00Z",
            "date": "2026-03-09",
            "kind": "hubspot_field",
            "label": "Harbour HubSpot next action recorded",
        },
        {
            "id": "threshold:quill_overdue",
            "date": "2026-03-07",
            "kind": "threshold",
            "label": "Quill security-pack task becomes overdue",
        },
        {
            "id": "threshold:westmere_stale",
            "date": (WESTMERE_MEETING + timedelta(days=STALE_ENGAGEMENT_DAYS)).isoformat(),
            "kind": "threshold",
            "label": "Westmere crosses the stale-engagement threshold",
        },
        {
            "id": "excel:v2",
            "date": VERSIONS["v2"]["effective_date"].isoformat(),
            "kind": "workbook",
            "label": "Excel version 2: Torvik value and next step change",
        },
        {
            "id": "syn_dl_northline_fleet:2026-03-18T11:00:00Z",
            "date": "2026-03-18",
            "kind": "hubspot_field",
            "label": "Northline HubSpot value changes while Excel stays unchanged",
        },
        {
            "id": WESTMERE_LATER_NOTE,
            "date": "2026-03-20",
            "kind": "internal_note",
            "label": "Westmere voicemail note, no customer reply",
        },
        {
            "id": "excel:v3",
            "date": VERSIONS["v3"]["effective_date"].isoformat(),
            "kind": "workbook",
            "label": "Excel version 3: Westmere close date changes",
        },
    ]
    return events


def _event_due(item: dict, as_of: date, loaded: bool) -> bool:
    if not loaded:
        return False
    return as_of >= date.fromisoformat(item["date"])


def _scenarios(session: Session, as_of: date, loaded: bool) -> list[dict]:
    harbour_email = _activity(session, HARBOUR_PRICING_EMAIL) if loaded else None
    westmere = _snapshot(session, SYNTHETIC_HUBSPOT_SOURCE, "syn_dl_westmere_berth") if loaded else None
    harbour = _snapshot(session, SYNTHETIC_HUBSPOT_SOURCE, "syn_dl_harbour_plant") if loaded else None
    torvik_excel = _excel(session, "syn_xl_torvik_camera") if loaded else None
    northline = _snapshot(session, SYNTHETIC_HUBSPOT_SOURCE, "syn_dl_northline_fleet") if loaded else None
    northline_excel = _excel(session, "syn_xl_northline_fleet") if loaded else None
    westmere_days = _engagement_age(westmere, as_of)
    torvik_finding = _finding(session, "syn_xl_torvik_camera", "deal_value") if loaded else None
    westmere_finding = _finding(session, "syn_xl_westmere_berth", "close_date") if loaded else None
    return [
        {
            "id": "new_customer_interaction",
            "label": "A new customer interaction",
            "ready": harbour_email is not None,
            "detail": (
                "Harbour inbound pricing email is stored as customer engagement."
                if harbour_email is not None
                else "Harbour pricing email stays unreleased until 6 March 2026."
            ),
        },
        {
            "id": "stale_or_attention",
            "label": "A deal becoming stale or needing attention",
            "ready": bool(westmere_days is not None and westmere_days >= STALE_ENGAGEMENT_DAYS),
            "detail": (
                f"Westmere last customer meeting is {westmere_days} days before the synthetic date."
                if westmere_days is not None
                else "Westmere engagement age is available after the demonstration starts."
            ),
        },
        {
            "id": "excel_change_hubspot_unchanged",
            "label": "An Excel opportunity change that HubSpot has not reflected",
            "ready": bool(torvik_excel and torvik_excel.deal_value == "79000"),
            "detail": (
                "Torvik Excel value is 79000. HubSpot Torvik stays at 67000."
                if torvik_excel and torvik_excel.deal_value == "79000"
                else "Torvik Excel value stays 67000 until workbook version 2."
            ),
        },
        {
            "id": "hubspot_change_excel_unchanged",
            "label": "A HubSpot opportunity change that Excel has not reflected",
            "ready": bool(northline and northline.value == "186000" and northline_excel and northline_excel.deal_value == "198000"),
            "detail": (
                "Northline HubSpot value is 186000. Excel still shows 198000."
                if northline and northline.value == "186000"
                else "Northline HubSpot value stays 198000 until 18 March 2026."
            ),
        },
        {
            "id": "discrepancy_emerges_or_changes",
            "label": "A material discrepancy emerging or changing over time",
            "ready": bool(
                (torvik_finding and torvik_finding.status in {"new", "existing", "changed"})
                or (westmere_finding and westmere_finding.status == "changed")
            ),
            "detail": (
                f"Torvik value discrepancy is {torvik_finding.status}."
                if torvik_finding
                else (
                    f"Westmere close-date discrepancy is {westmere_finding.status}."
                    if westmere_finding
                    else "Discrepancy history appears after matching runs."
                )
            ),
        },
        {
            "id": "missing_next_action_recorded",
            "label": "A previously missing next action becoming recorded",
            "ready": bool(harbour and harbour.outstanding_action_status == "recorded"),
            "detail": (
                "Harbour HubSpot now records a next action."
                if harbour and harbour.outstanding_action_status == "recorded"
                else "Harbour HubSpot still has no next action recorded."
            ),
        },
    ]


def _attention(session: Session, as_of: date, loaded: bool) -> list[dict]:
    if not loaded:
        return []
    items = []
    westmere = _snapshot(session, SYNTHETIC_HUBSPOT_SOURCE, "syn_dl_westmere_berth")
    westmere_days = _engagement_age(westmere, as_of)
    if westmere_days is not None and westmere_days >= STALE_ENGAGEMENT_DAYS:
        items.append(
            {
                "id": "westmere_stale",
                "label": "Westmere Ports needs attention",
                "detail": f"Last evidenced customer meeting is {westmere_days} days old on the synthetic date.",
            }
        )
    if as_of > QUILL_TASK_DUE:
        items.append(
            {
                "id": "quill_overdue",
                "label": "Quill security-pack task is overdue",
                "detail": "The task due on 6 March 2026 is still open on the synthetic date.",
            }
        )
    harbour = _snapshot(session, SYNTHETIC_HUBSPOT_SOURCE, "syn_dl_harbour_plant")
    if harbour and harbour.outstanding_action_status == "no next action recorded":
        items.append(
            {
                "id": "harbour_missing_next",
                "label": "Harbour has no HubSpot next action recorded",
                "detail": "Task coverage is present, and the HubSpot next step is empty.",
            }
        )
    return items


def _discrepancy_counts(session: Session) -> dict:
    rows = list(
        session.scalars(
            select(SyntheticDiscrepancy).where(SyntheticDiscrepancy.organisation_id == SYNTHETIC_ORG_ID)
        )
    )
    counts = {"new": 0, "existing": 0, "changed": 0, "resolved": 0, "open": 0}
    for row in rows:
        if row.status in counts:
            counts[row.status] += 1
        if row.status != "resolved":
            counts["open"] += 1
    return counts


def _activity(session: Session, event_id: str) -> ActivityContext | None:
    return session.scalars(
        select(ActivityContext).where(
            ActivityContext.organisation_id == SYNTHETIC_ORG_ID,
            ActivityContext.source_event_id == event_id,
        )
    ).first()


def _snapshot(session: Session, source_system: str, opportunity_id: str) -> OpportunitySnapshot | None:
    return session.scalars(
        select(OpportunitySnapshot).where(
            OpportunitySnapshot.organisation_id == SYNTHETIC_ORG_ID,
            OpportunitySnapshot.source_system == source_system,
            OpportunitySnapshot.source_opportunity_id == opportunity_id,
        )
    ).first()


def _excel(session: Session, excel_id: str) -> SyntheticExcelExtract | None:
    return session.scalars(
        select(SyntheticExcelExtract).where(
            SyntheticExcelExtract.organisation_id == SYNTHETIC_ORG_ID,
            SyntheticExcelExtract.excel_opportunity_id == excel_id,
        )
    ).first()


def _finding(session: Session, excel_ref: str, field_name: str) -> SyntheticDiscrepancy | None:
    return session.scalars(
        select(SyntheticDiscrepancy).where(
            SyntheticDiscrepancy.organisation_id == SYNTHETIC_ORG_ID,
            SyntheticDiscrepancy.excel_ref == excel_ref,
            SyntheticDiscrepancy.field_name == field_name,
            SyntheticDiscrepancy.status != "resolved",
        )
    ).first()


def _engagement_age(snapshot: OpportunitySnapshot | None, as_of: date) -> int | None:
    if snapshot is None or not snapshot.last_customer_engagement_at:
        return None
    day = _as_date(snapshot.last_customer_engagement_at)
    if day is None:
        return None
    return (as_of - day).days


def _count(session: Session, model) -> int:
    return int(
        session.scalar(
            select(func.count()).select_from(model).where(model.organisation_id == SYNTHETIC_ORG_ID)
        )
        or 0
    )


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
