"""Synthetic organisation registration, timeline storage, and reset.

Startup still registers the empty synthetic environment. S2 loads the
fictional HubSpot pack through a separate adapter. S3 loads the fictional
Excel workbook through a separate adapter. S4 matches those sources and
records review findings. S5 adds a demonstration timeline that releases
scheduled events. The labelled cockpit stays later.
The synthetic timeline stores a date on org_synthetic and never changes
the real system clock.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from watson.db.models import (
    ActivityContext,
    AuditRecord,
    ContextSource,
    CustomerContext,
    CustomerContextHistory,
    HubSpotActivityCoverage,
    MonitorFinding,
    OpportunityLink,
    OpportunitySnapshot,
    OpportunitySnapshotHistory,
    Organisation,
    Recommendation,
    RecommendationDecision,
    SourceCheckpoint,
    SourceRef,
    SyncBatch,
    SyncRun,
    SyntheticDiscrepancy,
    SyntheticExcelExtract,
    SyntheticSourceChange,
    SyntheticTimeline,
)
from watson.services.audit import new_id
from watson.services.isolation import (
    IsolationError,
    assert_synthetic_write,
    assert_timeline_write,
)
from watson.tenant import (
    SYNTHETIC_DATA_ORIGIN,
    SYNTHETIC_EXCEL_SOURCE,
    SYNTHETIC_HUBSPOT_SOURCE,
    SYNTHETIC_ORG_ID,
)

SYNTHETIC_ORG_NAME = "Synthetic sales environment"
SYNTHETIC_START_DATE = date(2026, 3, 2)
SYNTHETIC_SOURCES = (
    (SYNTHETIC_HUBSPOT_SOURCE, "Synthetic HubSpot"),
    (SYNTHETIC_EXCEL_SOURCE, "Synthetic Excel"),
)
SYNTHETIC_WIPE_ORDER = (
    RecommendationDecision,
    Recommendation,
    MonitorFinding,
    SyntheticDiscrepancy,
    SyntheticSourceChange,
    OpportunityLink,
    SyntheticExcelExtract,
    ActivityContext,
    OpportunitySnapshotHistory,
    OpportunitySnapshot,
    CustomerContextHistory,
    CustomerContext,
    SourceRef,
    HubSpotActivityCoverage,
    SyncBatch,
    SyncRun,
    SourceCheckpoint,
    ContextSource,
    SyntheticTimeline,
    AuditRecord,
)


def ensure_synthetic_environment(session: Session) -> Organisation:
    org = session.get(Organisation, SYNTHETIC_ORG_ID)
    if org is None:
        org = Organisation(
            id=SYNTHETIC_ORG_ID,
            name=SYNTHETIC_ORG_NAME,
            data_origin=SYNTHETIC_DATA_ORIGIN,
            created_at=datetime.now(timezone.utc),
        )
        session.add(org)
        session.flush()
    elif org.data_origin != SYNTHETIC_DATA_ORIGIN:
        raise IsolationError("org_synthetic must keep data_origin=synthetic.")
    _register_sources(session)
    _ensure_timeline(session)
    session.flush()
    return org


def reset_synthetic(session: Session) -> None:
    org = session.get(Organisation, SYNTHETIC_ORG_ID)
    if org is not None and org.data_origin != SYNTHETIC_DATA_ORIGIN:
        raise IsolationError("Refusing to reset an organisation that is not synthetic.")
    for model in SYNTHETIC_WIPE_ORDER:
        session.execute(delete(model).where(model.organisation_id == SYNTHETIC_ORG_ID))
    if org is not None:
        session.execute(delete(Organisation).where(Organisation.id == SYNTHETIC_ORG_ID))
    session.flush()
    ensure_synthetic_environment(session)


def read_synthetic_timeline(session: Session) -> SyntheticTimeline:
    ensure_synthetic_environment(session)
    row = _timeline(session)
    assert_timeline_write(row.organisation_id, row.data_origin)
    return row


def advance_synthetic_timeline(session: Session, *, days: int = 0, weeks: int = 0) -> SyntheticTimeline:
    if days and weeks:
        raise IsolationError("Advance the synthetic timeline by days or by weeks, not both.")
    if days < 0 or weeks < 0:
        raise IsolationError("The synthetic timeline advances forward only.")
    if days == 0 and weeks == 0:
        raise IsolationError("Choose a positive number of days or weeks.")
    amount = weeks if weeks else days
    unit = "weeks" if weeks else "days"
    delta = timedelta(weeks=weeks) if weeks else timedelta(days=days)
    row = read_synthetic_timeline(session)
    assert_timeline_write(row.organisation_id, row.data_origin)
    row.current_date = row.current_date + delta
    row.last_advance_amount = amount
    row.last_advance_unit = unit
    row.updated_at = datetime.now(timezone.utc)
    session.flush()
    return row


def reset_synthetic_timeline(session: Session) -> SyntheticTimeline:
    row = read_synthetic_timeline(session)
    assert_timeline_write(row.organisation_id, row.data_origin)
    row.current_date = row.start_date
    row.last_advance_amount = 0
    row.last_advance_unit = ""
    row.workbook_version = ""
    row.released_event_ids = []
    row.updated_at = datetime.now(timezone.utc)
    session.flush()
    return row


def write_synthetic_snapshot(
    session: Session,
    *,
    source_system: str,
    source_opportunity_id: str,
    display_name: str,
) -> OpportunitySnapshot:
    """Write one isolation probe snapshot. This is not a portfolio load."""
    from watson.services.snapshots import upsert_opportunity_snapshot

    assert_synthetic_write(SYNTHETIC_ORG_ID, source_system, SYNTHETIC_DATA_ORIGIN)
    snapshot, _changed = upsert_opportunity_snapshot(
        session,
        organisation_id=SYNTHETIC_ORG_ID,
        source_system=source_system,
        source_opportunity_id=source_opportunity_id,
        fields={
            "display_name": display_name,
            "customer_ref": "syn_probe_company",
            "stage": "probe",
            "value": "0",
            "currency": "GBP",
            "close_date": "",
            "coverage": "incomplete",
            "summary": "S1 isolation probe. Not a synthetic portfolio.",
        },
        trigger_event_id="s1-isolation-probe",
    )
    return snapshot


def _register_sources(session: Session) -> None:
    for key, name in SYNTHETIC_SOURCES:
        assert_synthetic_write(SYNTHETIC_ORG_ID, key, SYNTHETIC_DATA_ORIGIN)
        source = session.scalars(
            select(ContextSource).where(
                ContextSource.organisation_id == SYNTHETIC_ORG_ID,
                ContextSource.key == key,
            )
        ).first()
        if source is None:
            session.add(
                ContextSource(
                    id=new_id("src"),
                    organisation_id=SYNTHETIC_ORG_ID,
                    key=key,
                    name=name,
                    status="not_loaded",
                    last_error="",
                    records_processed=0,
                )
            )
        checkpoint = session.scalars(
            select(SourceCheckpoint).where(
                SourceCheckpoint.organisation_id == SYNTHETIC_ORG_ID,
                SourceCheckpoint.source_key == key,
            )
        ).first()
        if checkpoint is None:
            session.add(
                SourceCheckpoint(
                    id=new_id("chk"),
                    organisation_id=SYNTHETIC_ORG_ID,
                    source_key=key,
                    cursor="",
                    watermark="",
                    last_batch_id="",
                )
            )


def _ensure_timeline(session: Session) -> SyntheticTimeline:
    assert_timeline_write(SYNTHETIC_ORG_ID, SYNTHETIC_DATA_ORIGIN)
    row = session.scalars(
        select(SyntheticTimeline).where(SyntheticTimeline.organisation_id == SYNTHETIC_ORG_ID)
    ).first()
    if row is None:
        now = datetime.now(timezone.utc)
        row = SyntheticTimeline(
            id=new_id("stl"),
            organisation_id=SYNTHETIC_ORG_ID,
            data_origin=SYNTHETIC_DATA_ORIGIN,
            start_date=SYNTHETIC_START_DATE,
            current_date=SYNTHETIC_START_DATE,
            last_advance_amount=0,
            last_advance_unit="",
            workbook_version="",
            released_event_ids=[],
            updated_at=now,
        )
        session.add(row)
        session.flush()
    elif row.data_origin != SYNTHETIC_DATA_ORIGIN:
        raise IsolationError("The synthetic timeline must keep data_origin=synthetic.")
    return row


def _timeline(session: Session) -> SyntheticTimeline:
    row = session.scalars(
        select(SyntheticTimeline).where(SyntheticTimeline.organisation_id == SYNTHETIC_ORG_ID)
    ).first()
    if row is None:
        raise IsolationError("The synthetic timeline is not registered.")
    return row
