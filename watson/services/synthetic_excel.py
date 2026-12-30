"""Local synthetic Excel workbook builder, parser, and validation.

The workbook is fictional test material. It is read from a local path. This
module does not upload to OneDrive, call Microsoft Graph, or rewrite the
source file. Malformed and ambiguous rows are reported. They are not
silently corrected. Matching and discrepancy recommendations are later work.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime, timezone
from pathlib import Path

from openpyxl import Workbook, load_workbook
from sqlalchemy import select
from sqlalchemy.orm import Session

from watson.config import ROOT
from watson.db.models import (
    ActivityContext,
    ContextSource,
    OpportunitySnapshot,
    SourceCheckpoint,
    SourceRef,
    SyncBatch,
    SyncRun,
    SyntheticExcelExtract,
)
from watson.seed.synthetic_excel import (
    COVER_NOTES,
    MAPPED_COLUMNS,
    NOTES_SHEET,
    OPPORTUNITY_SHEET,
    PACK_LABEL,
    TRAILING_NOTE,
    VERSIONS,
    WORKBOOK_COLUMNS,
    WORKBOOK_TITLE,
    rows_for_version,
    version_for_date,
)
from watson.seed.synthetic_hubspot import DEALS
from watson.services.audit import new_id
from watson.services.isolation import IsolationError, assert_synthetic_write
from watson.services.snapshots import upsert_opportunity_snapshot
from watson.services.synthetic import ensure_synthetic_environment, read_synthetic_timeline
from watson.tenant import SYNTHETIC_DATA_ORIGIN, SYNTHETIC_EXCEL_SOURCE, SYNTHETIC_ORG_ID

FIXTURE_DIR = ROOT / "watson" / "fixtures" / "synthetic" / "excel"
KNOWN_STAGES = {
    "qualification": "Qualification",
    "discovery": "Discovery",
    "proposal": "Proposal",
    "negotiation": "Negotiation",
    "commit": "Commit",
    "closed won": "Closed Won",
    "closedwon": "Closed Won",
    "closed lost": "Closed Lost",
    "closedlost": "Closed Lost",
}
KNOWN_CURRENCIES = frozenset({"GBP", "EUR", "USD"})
KNOWN_FORECASTS = frozenset({"Pipeline", "Best case", "Commit", "Closed"})
KNOWN_HUBSPOT_IDS = frozenset(deal["id"] for deal in DEALS)
ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
NUMBER = re.compile(r"^-?\d+(\.\d+)?$")


def fixture_path(version: str) -> Path:
    meta = VERSIONS.get(version)
    if meta is None:
        raise IsolationError(f"Unknown synthetic Excel version {version}.")
    return FIXTURE_DIR / meta["filename"]


def write_synthetic_workbook(path: Path, version: str) -> Path:
    """Create one fictional workbook version. Does not open a real workbook."""
    rows = rows_for_version(version)
    meta = VERSIONS[version]
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = OPPORTUNITY_SHEET
    sheet.append(list(WORKBOOK_COLUMNS))
    for row in rows:
        sheet.append([row.get(column, "") for column in WORKBOOK_COLUMNS])
    note_row = [""] * len(WORKBOOK_COLUMNS)
    note_row[WORKBOOK_COLUMNS.index("commercial_notes")] = TRAILING_NOTE
    sheet.append(note_row)
    notes = workbook.create_sheet(NOTES_SHEET)
    notes.append(["note"])
    notes.append([COVER_NOTES])
    notes.append([meta["label"]])
    workbook.properties.title = WORKBOOK_TITLE
    workbook.properties.subject = PACK_LABEL
    workbook.properties.creator = "Sales OS synthetic fixture"
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(path)
    workbook.close()
    return path


def write_fixture_workbooks(directory: Path | None = None) -> list[Path]:
    target = Path(directory) if directory is not None else FIXTURE_DIR
    written = []
    for version in VERSIONS:
        written.append(write_synthetic_workbook(target / VERSIONS[version]["filename"], version))
    return written


def parse_synthetic_workbook(path: Path, *, version: str = "") -> dict:
    """Read mapped fields from a local workbook. The source file is not rewritten."""
    path = Path(path)
    if not path.is_file():
        raise IsolationError(f"Synthetic Excel workbook is missing: {path}")
    before = _file_digest(path)
    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        sheet_names = list(workbook.sheetnames)
        warnings: list[dict] = []
        ignored_sheets = [name for name in sheet_names if name != OPPORTUNITY_SHEET]
        for name in ignored_sheets:
            warnings.append(
                {
                    "code": "ignored_sheet",
                    "row": "",
                    "excel_opportunity_id": "",
                    "message": f"Sheet {name} is not the opportunity sheet and was ignored.",
                }
            )
        if OPPORTUNITY_SHEET not in workbook.sheetnames:
            raise IsolationError("Synthetic Excel workbook has no Opportunities sheet.")
        sheet = workbook[OPPORTUNITY_SHEET]
        rows_iter = sheet.iter_rows(values_only=True)
        header = next(rows_iter, None)
        if header is None:
            raise IsolationError("Synthetic Excel opportunity sheet is empty.")
        headers = [_cell_text(value) for value in header]
        column_index = {name: index for index, name in enumerate(headers) if name}
        missing_columns = [name for name in MAPPED_COLUMNS if name not in column_index]
        for name in missing_columns:
            warnings.append(
                {
                    "code": "missing_column",
                    "row": "1",
                    "excel_opportunity_id": "",
                    "message": f"Mapped column {name} is missing.",
                }
            )
        ignored_columns = [name for name in headers if name and name not in MAPPED_COLUMNS]
        for name in ignored_columns:
            warnings.append(
                {
                    "code": "ignored_column",
                    "row": "1",
                    "excel_opportunity_id": "",
                    "message": f"Unmapped column {name} was ignored.",
                }
            )
        parsed_rows = []
        excel_row_number = 1
        for raw in rows_iter:
            excel_row_number += 1
            values = [_cell_text(value) for value in raw]
            if not any(values):
                continue
            mapped = {
                name: values[column_index[name]] if name in column_index and column_index[name] < len(values) else ""
                for name in MAPPED_COLUMNS
            }
            if _is_note_row(mapped, values):
                warnings.append(
                    {
                        "code": "note_row",
                        "row": str(excel_row_number),
                        "excel_opportunity_id": "",
                        "message": "Trailing note row is not an opportunity and was not loaded.",
                    }
                )
                continue
            parsed_rows.append(
                {
                    "mapped": mapped,
                    "source_row_ref": f"{OPPORTUNITY_SHEET}!{excel_row_number}",
                    "excel_row": excel_row_number,
                }
            )
    finally:
        workbook.close()
    after = _file_digest(path)
    if after != before:
        raise IsolationError("Synthetic Excel parser rewrote the source workbook.")
    validated = _validate_rows(parsed_rows)
    warnings.extend(validated["warnings"])
    return {
        "path": str(path),
        "version": version,
        "pack": PACK_LABEL,
        "file_hash": before,
        "sheet_names": sheet_names,
        "rows": validated["rows"],
        "warnings": warnings,
        "opportunity_count": len(validated["rows"]),
        "warning_count": len(warnings),
    }


def load_synthetic_excel(
    session: Session,
    organisation_id: str = SYNTHETIC_ORG_ID,
    *,
    version: str | None = None,
    workbook_path: Path | None = None,
) -> dict:
    """Load one workbook version into org_synthetic / synthetic_excel only."""
    if organisation_id != SYNTHETIC_ORG_ID:
        raise IsolationError("Synthetic Excel load writes only to org_synthetic.")
    assert_synthetic_write(organisation_id, SYNTHETIC_EXCEL_SOURCE, SYNTHETIC_DATA_ORIGIN)
    ensure_synthetic_environment(session)
    timeline = read_synthetic_timeline(session)
    chosen = version or version_for_date(timeline.current_date)
    if chosen not in VERSIONS:
        raise IsolationError(f"Unknown synthetic Excel version {chosen}.")
    path = Path(workbook_path) if workbook_path is not None else fixture_path(chosen)
    parsed = parse_synthetic_workbook(path, version=chosen)
    source = _source(session)
    checkpoint = _checkpoint(session)
    now = datetime.now(timezone.utc)
    run = SyncRun(
        id=new_id("run"),
        organisation_id=SYNTHETIC_ORG_ID,
        source_key=SYNTHETIC_EXCEL_SOURCE,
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
        source_key=SYNTHETIC_EXCEL_SOURCE,
        status="running",
        events_committed=0,
        checkpoint_after=checkpoint.cursor,
        started_at=now,
    )
    session.add(batch)
    session.flush()
    committed = 0
    version_stamp = f"{VERSIONS[chosen]['effective_date'].isoformat()}T00:00:00Z"
    try:
        for row in parsed["rows"]:
            if _store_row(session, row, chosen, version_stamp, parsed["file_hash"]):
                committed += 1
        warning_text = _warning_summary(parsed["warnings"])
        checkpoint.cursor = chosen
        checkpoint.watermark = parsed["file_hash"]
        checkpoint.last_batch_id = batch.id
        checkpoint.updated_at = datetime.now(timezone.utc)
        source.status = "loaded"
        source.last_error = warning_text
        source.last_success_at = checkpoint.updated_at
        source.records_processed = committed
        timeline.workbook_version = chosen
        batch.status = "committed"
        batch.events_committed = committed
        batch.checkpoint_after = chosen
        batch.message = warning_text
        batch.finished_at = checkpoint.updated_at
        run.status = "success"
        run.message = (
            f"Loaded synthetic Excel {chosen} with {parsed['opportunity_count']} opportunity rows "
            f"and {parsed['warning_count']} validation warnings. No OneDrive or Graph connection was used."
        )
        run.finished_at = checkpoint.updated_at
        session.flush()
        return {
            "ok": True,
            "stored": True,
            "records": committed,
            "version": chosen,
            "as_of": timeline.current_date.isoformat(),
            "source": SYNTHETIC_EXCEL_SOURCE,
            "organisation_id": SYNTHETIC_ORG_ID,
            "warnings": parsed["warnings"],
            "warning_count": parsed["warning_count"],
            "opportunity_count": parsed["opportunity_count"],
            "message": run.message,
        }
    except IsolationError:
        session.rollback()
        raise


def _store_row(session: Session, row: dict, version: str, version_stamp: str, file_hash: str) -> bool:
    mapped = row["mapped"]
    excel_id = mapped["excel_opportunity_id"]
    if not excel_id:
        return False
    payload = {
        "mapped": mapped,
        "source_row_ref": row["source_row_ref"],
        "validation_status": row["validation_status"],
        "warnings": row["warnings"],
        "workbook_version": version,
        "file_hash": file_hash,
    }
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()
    current = session.scalars(
        select(SyntheticExcelExtract).where(
            SyntheticExcelExtract.organisation_id == SYNTHETIC_ORG_ID,
            SyntheticExcelExtract.excel_opportunity_id == excel_id,
        )
    ).first()
    if current is not None and current.content_hash == digest:
        current.updated_at = datetime.now(timezone.utc)
        return False
    now = datetime.now(timezone.utc)
    fields = {
        "organisation_id": SYNTHETIC_ORG_ID,
        "source_system": SYNTHETIC_EXCEL_SOURCE,
        "excel_opportunity_id": excel_id,
        "hubspot_deal_id": mapped["hubspot_deal_id"],
        "company_name": mapped["company_name"],
        "opportunity_name": mapped["opportunity_name"],
        "deal_value": mapped["deal_value"],
        "currency": mapped["currency"],
        "owner": mapped["owner"],
        "stage": mapped["stage"],
        "probability": mapped["probability"],
        "close_date": mapped["close_date"],
        "forecast_category": mapped["forecast_category"],
        "last_contact_date": mapped["last_contact_date"],
        "next_step": mapped["next_step"],
        "follow_up_date": mapped["follow_up_date"],
        "commercial_notes": mapped["commercial_notes"],
        "source_row_ref": row["source_row_ref"],
        "validation_status": row["validation_status"],
        "validation_warnings": json.dumps(row["warnings"]),
        "workbook_version": version,
        "content_hash": digest,
        "updated_at": now,
    }
    if current is None:
        session.add(SyntheticExcelExtract(id=new_id("xle"), **fields))
    else:
        for key, value in fields.items():
            setattr(current, key, value)
    snapshot_fields = _snapshot_fields(mapped, row, version, version_stamp)
    upsert_opportunity_snapshot(
        session,
        organisation_id=SYNTHETIC_ORG_ID,
        source_system=SYNTHETIC_EXCEL_SOURCE,
        source_opportunity_id=excel_id,
        fields=snapshot_fields,
        trigger_event_id=f"synthetic-excel-{version}-{excel_id}",
    )
    _upsert_source_ref(session, excel_id, mapped["opportunity_name"] or excel_id, now)
    _store_record_update(session, excel_id, mapped, version, version_stamp, digest)
    session.flush()
    return True


def _snapshot_fields(mapped: dict, row: dict, version: str, version_stamp: str) -> dict:
    next_step = mapped["next_step"]
    summary = {
        "hubspot_deal_id": mapped["hubspot_deal_id"],
        "probability": mapped["probability"],
        "forecast_category": mapped["forecast_category"],
        "last_contact_date": mapped["last_contact_date"],
        "next_step": next_step,
        "follow_up_date": mapped["follow_up_date"],
        "commercial_notes": mapped["commercial_notes"],
        "validation_status": row["validation_status"],
        "warnings": row["warnings"],
        "workbook_version": version,
        "source_row_ref": row["source_row_ref"],
    }
    return {
        "display_name": mapped["opportunity_name"],
        "customer_ref": mapped["company_name"],
        "stage": mapped["stage"],
        "stage_label": mapped["stage"],
        "owner_name": mapped["owner"],
        "owner_status": "missing" if not mapped["owner"] else "named",
        "value": mapped["deal_value"],
        "currency": mapped["currency"],
        "close_date": mapped["close_date"],
        "last_customer_engagement_at": "",
        "last_record_update_at": version_stamp,
        "outstanding_action_status": "next action recorded" if next_step else "no next action recorded",
        "coverage": "complete" if row["validation_status"] == "valid" else "incomplete",
        "summary": json.dumps(summary, sort_keys=True),
    }


def _store_record_update(
    session: Session,
    excel_id: str,
    mapped: dict,
    version: str,
    version_stamp: str,
    digest: str,
) -> None:
    dedup_key = f"synthetic_excel:{excel_id}:{version}:{digest}"
    existing = session.scalars(
        select(ActivityContext).where(
            ActivityContext.organisation_id == SYNTHETIC_ORG_ID,
            ActivityContext.dedup_key == dedup_key,
        )
    ).first()
    if existing is not None:
        return
    session.add(
        ActivityContext(
            id=new_id("act"),
            organisation_id=SYNTHETIC_ORG_ID,
            source_system=SYNTHETIC_EXCEL_SOURCE,
            source_event_id=f"{excel_id}:{version}",
            occurred_at=version_stamp,
            event_type="excel_row",
            measure="record_update",
            customer_ref=mapped["company_name"],
            opportunity_ref=excel_id,
            summary=(
                f"Synthetic Excel row {excel_id} updated in workbook {version}. "
                "A spreadsheet last-contact date is not customer engagement."
            ),
            source_reference=f"synthetic_excel:opportunity:{excel_id}",
            processing_status="processed",
            dedup_key=dedup_key,
        )
    )


def _upsert_source_ref(session: Session, excel_id: str, label: str, now: datetime) -> None:
    current = session.scalars(
        select(SourceRef).where(
            SourceRef.organisation_id == SYNTHETIC_ORG_ID,
            SourceRef.source_system == SYNTHETIC_EXCEL_SOURCE,
            SourceRef.object_type == "opportunity",
            SourceRef.external_id == excel_id,
        )
    ).first()
    deep_link = f"/synthetic/sources/{SYNTHETIC_EXCEL_SOURCE}/opportunity/{excel_id}"
    if current is None:
        session.add(
            SourceRef(
                id=new_id("ref"),
                organisation_id=SYNTHETIC_ORG_ID,
                source_system=SYNTHETIC_EXCEL_SOURCE,
                object_type="opportunity",
                external_id=excel_id,
                label=label,
                deep_link=deep_link,
                last_seen_at=now,
            )
        )
        return
    current.label = label
    current.deep_link = deep_link
    current.last_seen_at = now


def _validate_rows(parsed_rows: list[dict]) -> dict:
    warnings: list[dict] = []
    excel_ids: dict[str, list[str]] = {}
    hubspot_ids: dict[str, list[str]] = {}
    prepared = []
    for item in parsed_rows:
        mapped = item["mapped"]
        excel_id = mapped["excel_opportunity_id"]
        row_warnings = _field_warnings(mapped, item["source_row_ref"], excel_id)
        if excel_id:
            excel_ids.setdefault(excel_id, []).append(item["source_row_ref"])
        hubspot_id = mapped["hubspot_deal_id"]
        if hubspot_id:
            hubspot_ids.setdefault(hubspot_id, []).append(excel_id or item["source_row_ref"])
        prepared.append({**item, "warnings": row_warnings})
    for excel_id, refs in excel_ids.items():
        if len(refs) > 1:
            for item in prepared:
                if item["mapped"]["excel_opportunity_id"] == excel_id:
                    item["warnings"].append(
                        _warning(
                            "duplicate_excel_id",
                            item["source_row_ref"],
                            excel_id,
                            f"Excel opportunity id {excel_id} is duplicated.",
                        )
                    )
    for hubspot_id, owners in hubspot_ids.items():
        if len(owners) > 1:
            for item in prepared:
                if item["mapped"]["hubspot_deal_id"] == hubspot_id:
                    item["warnings"].append(
                        _warning(
                            "duplicate_hubspot_id",
                            item["source_row_ref"],
                            item["mapped"]["excel_opportunity_id"],
                            f"HubSpot deal id {hubspot_id} is duplicated and was not resolved.",
                        )
                    )
    rows = []
    for item in prepared:
        status = "warning" if item["warnings"] else "valid"
        item["validation_status"] = status
        warnings.extend(item["warnings"])
        rows.append(item)
    return {"rows": rows, "warnings": warnings}


def _field_warnings(mapped: dict, row_ref: str, excel_id: str) -> list[dict]:
    warnings = []
    if not excel_id:
        warnings.append(_warning("excel_id_missing", row_ref, "", "Excel opportunity id is blank."))
    if not mapped["opportunity_name"]:
        warnings.append(_warning("opportunity_name_missing", row_ref, excel_id, "Opportunity name is blank."))
    if not mapped["company_name"]:
        warnings.append(_warning("company_name_missing", row_ref, excel_id, "Company name is blank."))
    if not mapped["owner"]:
        warnings.append(_warning("owner_missing", row_ref, excel_id, "Owner is missing."))
    value = mapped["deal_value"]
    if not value:
        warnings.append(_warning("value_missing", row_ref, excel_id, "Deal value is blank."))
    elif not NUMBER.match(value):
        warnings.append(
            _warning("value_malformed", row_ref, excel_id, f"Deal value {value} is not a number and was not converted.")
        )
    currency = mapped["currency"]
    if not currency:
        warnings.append(_warning("currency_missing", row_ref, excel_id, "Currency is blank."))
    elif currency not in KNOWN_CURRENCIES:
        warnings.append(_warning("currency_unknown", row_ref, excel_id, f"Currency {currency} is not recognised."))
    stage = mapped["stage"]
    if not stage:
        warnings.append(_warning("stage_missing", row_ref, excel_id, "Stage is blank."))
    elif stage.strip().lower() not in KNOWN_STAGES:
        warnings.append(_warning("stage_unknown", row_ref, excel_id, f"Stage {stage} is not a known pipeline stage."))
    probability = mapped["probability"]
    if not probability:
        warnings.append(_warning("probability_missing", row_ref, excel_id, "Probability is blank."))
    elif not NUMBER.match(probability) or not (0 <= float(probability) <= 100):
        warnings.append(
            _warning(
                "probability_malformed",
                row_ref,
                excel_id,
                f"Probability {probability} is not a number from 0 to 100 and was not converted.",
            )
        )
    close_date = mapped["close_date"]
    if not close_date:
        warnings.append(_warning("close_date_missing", row_ref, excel_id, "Close date is blank."))
    elif not _valid_iso_date(close_date):
        warnings.append(
            _warning(
                "close_date_malformed",
                row_ref,
                excel_id,
                f"Close date {close_date} is malformed and was not corrected.",
            )
        )
    forecast = mapped["forecast_category"]
    if forecast and forecast not in KNOWN_FORECASTS:
        warnings.append(
            _warning("forecast_unknown", row_ref, excel_id, f"Forecast category {forecast} is not recognised.")
        )
    for field, code in (
        ("last_contact_date", "last_contact_malformed"),
        ("follow_up_date", "follow_up_malformed"),
    ):
        stamp = mapped[field]
        if stamp and not _valid_iso_date(stamp):
            warnings.append(_warning(code, row_ref, excel_id, f"{field} {stamp} is malformed and was not corrected."))
    hubspot_id = mapped["hubspot_deal_id"]
    if not hubspot_id:
        warnings.append(
            _warning("hubspot_id_missing", row_ref, excel_id, "HubSpot deal id is blank. No match was created.")
        )
    elif hubspot_id not in KNOWN_HUBSPOT_IDS:
        warnings.append(
            _warning(
                "hubspot_id_invalid",
                row_ref,
                excel_id,
                f"HubSpot deal id {hubspot_id} is invalid and was not resolved.",
            )
        )
    return warnings


def _warning(code: str, row_ref: str, excel_id: str, message: str) -> dict:
    return {
        "code": code,
        "row": row_ref,
        "excel_opportunity_id": excel_id,
        "message": message,
    }


def _is_note_row(mapped: dict, values: list[str]) -> bool:
    identity_blank = not mapped["excel_opportunity_id"] and not mapped["opportunity_name"] and not mapped["company_name"]
    return identity_blank and any(values)


def _cell_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _valid_iso_date(value: str) -> bool:
    if not ISO_DATE.match(value):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def _file_digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _warning_summary(warnings: list[dict]) -> str:
    if not warnings:
        return ""
    codes = sorted({item["code"] for item in warnings})
    return f"{len(warnings)} validation warnings: {', '.join(codes)}"


def _source(session: Session) -> ContextSource:
    row = session.scalars(
        select(ContextSource).where(
            ContextSource.organisation_id == SYNTHETIC_ORG_ID,
            ContextSource.key == SYNTHETIC_EXCEL_SOURCE,
        )
    ).first()
    if row is None:
        raise IsolationError("Synthetic Excel source is not registered.")
    return row


def _checkpoint(session: Session) -> SourceCheckpoint:
    row = session.scalars(
        select(SourceCheckpoint).where(
            SourceCheckpoint.organisation_id == SYNTHETIC_ORG_ID,
            SourceCheckpoint.source_key == SYNTHETIC_EXCEL_SOURCE,
        )
    ).first()
    if row is None:
        raise IsolationError("Synthetic Excel checkpoint is missing.")
    return row
