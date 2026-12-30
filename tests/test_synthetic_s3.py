"""S3 synthetic Excel workbook, parser, and validation. Temporary databases only."""

from __future__ import annotations

import inspect
from pathlib import Path

from sqlalchemy import func, select

from watson.api.app import create_app
from watson.config import ROOT, Settings
from watson.db.models import (
    ActivityContext,
    ContextSource,
    Customer,
    Opportunity,
    OpportunityLink,
    OpportunitySnapshot,
    OpportunitySnapshotHistory,
    SourceCheckpoint,
    SourceRef,
    SyntheticExcelExtract,
)
from watson.seed.synthetic_excel import MAPPED_COLUMNS, VERSIONS, rows_for_version
from watson.seed.synthetic_hubspot import DEALS
from watson.services.credentials import HUBSPOT_TOKEN, get_secret, reset_memory
from watson.services.isolation import IsolationError, assert_temporary_test_database
from watson.services.synthetic import SYNTHETIC_START_DATE, advance_synthetic_timeline
from watson.services.synthetic_excel import (
    fixture_path,
    load_synthetic_excel,
    parse_synthetic_workbook,
    write_fixture_workbooks,
    write_synthetic_workbook,
)
from watson.services.synthetic_hubspot import load_synthetic_hubspot
from watson.tenant import (
    DEMO_ORG_ID,
    LIVE_ORG_ID,
    SYNTHETIC_EXCEL_SOURCE,
    SYNTHETIC_HUBSPOT_SOURCE,
    SYNTHETIC_ORG_ID,
)

DEPLOYMENT_DB = ROOT / "data" / "command.db"
HELIOS_NAMES = {
    "Helios Industrial",
    "Northwind Fabrication",
    "Plant retrofit",
}


def _settings(tmp_path: Path) -> Settings:
    database_path = tmp_path / "command.db"
    assert_temporary_test_database(database_path, DEPLOYMENT_DB)
    return Settings(
        host="127.0.0.1",
        port=8741,
        open_browser=False,
        database_path=database_path,
        log_level="WARNING",
        root=ROOT,
        frontend_dist=tmp_path / "dist",
        config_files=[],
        ollama_url="http://127.0.0.1:9",
        ollama_model="",
    )


def _app(tmp_path: Path):
    reset_memory()
    return create_app(_settings(tmp_path))


def _count(session, model, organisation_id: str | None = None) -> int:
    query = select(func.count()).select_from(model)
    if organisation_id is not None and hasattr(model, "organisation_id"):
        query = query.where(model.organisation_id == organisation_id)
    return int(session.scalar(query) or 0)


def _helios_fingerprint(session) -> dict:
    return {
        "customers": sorted(
            row.id for row in session.scalars(select(Customer).where(Customer.organisation_id == DEMO_ORG_ID))
        ),
        "opportunities": sorted(
            row.id
            for row in session.scalars(select(Opportunity).where(Opportunity.organisation_id == DEMO_ORG_ID))
        ),
        "snapshots": _count(session, OpportunitySnapshot, DEMO_ORG_ID),
    }


def _live_fingerprint(session) -> dict:
    return {
        "snapshots": _count(session, OpportunitySnapshot, LIVE_ORG_ID),
        "extracts": 0,
        "checkpoints": [
            (row.source_key, row.cursor, row.watermark)
            for row in session.scalars(
                select(SourceCheckpoint)
                .where(SourceCheckpoint.organisation_id == LIVE_ORG_ID)
                .order_by(SourceCheckpoint.source_key)
            )
        ],
    }


def _codes(parsed: dict) -> set[str]:
    return {item["code"] for item in parsed["warnings"]}


def _row(parsed: dict, excel_id: str) -> dict:
    for item in parsed["rows"]:
        if item["mapped"]["excel_opportunity_id"] == excel_id:
            return item
    raise AssertionError(f"missing row {excel_id}")


def test_workbook_builder_writes_local_versions_with_stable_ids(tmp_path: Path):
    written = write_fixture_workbooks(tmp_path)
    assert [path.name for path in written] == [
        "opportunities_v1.xlsx",
        "opportunities_v2.xlsx",
        "opportunities_v3.xlsx",
    ]
    ids_by_version = {}
    for version, path in zip(("v1", "v2", "v3"), written, strict=True):
        parsed = parse_synthetic_workbook(path, version=version)
        ids = [item["mapped"]["excel_opportunity_id"] for item in parsed["rows"]]
        ids_by_version[version] = ids
        assert 15 <= parsed["opportunity_count"] <= 25
        assert parsed["opportunity_count"] == 21
        assert "Marlow Textiles" in {item["mapped"]["company_name"] for item in parsed["rows"]}
        assert "Ellison Tools" not in {item["mapped"]["company_name"] for item in parsed["rows"]}
        companies = {item["mapped"]["company_name"] for item in parsed["rows"]}
        assert companies.isdisjoint(HELIOS_NAMES)
        for column in MAPPED_COLUMNS:
            assert column in parsed["rows"][0]["mapped"]
    assert ids_by_version["v1"] == ids_by_version["v2"] == ids_by_version["v3"]
    assert ids_by_version["v1"] == [row["excel_opportunity_id"] for row in rows_for_version("v1")]


def test_parser_reports_malformed_and_ambiguous_rows_without_correcting(tmp_path: Path):
    path = write_synthetic_workbook(tmp_path / "opportunities_v1.xlsx", "v1")
    before = path.read_bytes()
    parsed = parse_synthetic_workbook(path, version="v1")
    assert path.read_bytes() == before
    codes = _codes(parsed)
    assert {
        "close_date_missing",
        "value_malformed",
        "probability_malformed",
        "stage_unknown",
        "owner_missing",
        "close_date_malformed",
        "opportunity_name_missing",
        "note_row",
        "ignored_sheet",
        "ignored_column",
        "hubspot_id_missing",
        "hubspot_id_invalid",
        "duplicate_hubspot_id",
    } <= codes
    harbour = _row(parsed, "syn_xl_harbour_plant")
    assert harbour["mapped"]["deal_value"] == "210000"
    assert harbour["mapped"]["hubspot_deal_id"] == ""
    assert harbour["mapped"]["opportunity_name"] == "PlantOS two site rollout"
    spares = _row(parsed, "syn_xl_harbour_spares")
    assert spares["mapped"]["deal_value"] == "TBC"
    assert spares["validation_status"] == "warning"
    quill = _row(parsed, "syn_xl_quill_energy")
    assert quill["mapped"]["probability"] == "high"
    renewal = _row(parsed, "syn_xl_northline_renewal")
    assert renewal["mapped"]["close_date"] == "31/02/2027"
    unnamed = _row(parsed, "syn_xl_unnamed_hold")
    assert unnamed["mapped"]["opportunity_name"] == ""
    assert unnamed["mapped"]["stage"] == "Verbal yes"
    tablets = _row(parsed, "syn_xl_torvik_tablets")
    assert tablets["mapped"]["hubspot_deal_id"] == "HS-NOT-A-DEAL"
    assert tablets["mapped"]["currency"] == "EUR"
    racking_ids = [
        item["mapped"]["hubspot_deal_id"]
        for item in parsed["rows"]
        if item["mapped"]["excel_opportunity_id"] in {"syn_xl_bramley_racking", "syn_xl_bramley_spare"}
    ]
    assert racking_ids == ["syn_dl_bramley_racking", "syn_dl_bramley_racking"]
    valid_unique = _row(parsed, "syn_xl_alder_pilot")
    assert valid_unique["mapped"]["hubspot_deal_id"] == "syn_dl_alder_pilot"
    assert valid_unique["validation_status"] == "valid"
    assert "internal_code" not in valid_unique["mapped"]
    hubspot_ids = {deal["id"] for deal in DEALS}
    assert "syn_dl_ellison_quality" in hubspot_ids
    assert all(item["mapped"]["hubspot_deal_id"] != "syn_dl_ellison_quality" for item in parsed["rows"])


def test_successive_versions_change_excel_only_fields_and_keep_ids(tmp_path: Path):
    v1 = parse_synthetic_workbook(write_synthetic_workbook(tmp_path / "v1.xlsx", "v1"), version="v1")
    v2 = parse_synthetic_workbook(write_synthetic_workbook(tmp_path / "v2.xlsx", "v2"), version="v2")
    v3 = parse_synthetic_workbook(write_synthetic_workbook(tmp_path / "v3.xlsx", "v3"), version="v3")
    torvik_v1 = _row(v1, "syn_xl_torvik_camera")["mapped"]
    torvik_v2 = _row(v2, "syn_xl_torvik_camera")["mapped"]
    assert torvik_v1["deal_value"] == "67000"
    assert torvik_v2["deal_value"] == "79000"
    assert torvik_v1["next_step"] != torvik_v2["next_step"]
    assert torvik_v1["excel_opportunity_id"] == torvik_v2["excel_opportunity_id"]
    westmere_v2 = _row(v2, "syn_xl_westmere_berth")["mapped"]
    westmere_v3 = _row(v3, "syn_xl_westmere_berth")["mapped"]
    assert westmere_v2["close_date"] == "2026-04-10"
    assert westmere_v3["close_date"] == "2026-05-01"
    assert westmere_v2["commercial_notes"] != westmere_v3["commercial_notes"]
    northline_v1 = _row(v1, "syn_xl_northline_fleet")["mapped"]
    northline_v3 = _row(v3, "syn_xl_northline_fleet")["mapped"]
    assert northline_v1["close_date"] == northline_v3["close_date"] == "2026-03-27"
    assert VERSIONS["v2"]["effective_date"].isoformat() == "2026-03-16"
    assert VERSIONS["v3"]["effective_date"].isoformat() == "2026-03-23"


def test_excel_load_writes_only_synthetic_excel_and_keeps_raw_bad_values(tmp_path: Path):
    app = _app(tmp_path)
    session = app.state.Session()
    try:
        helios_before = _helios_fingerprint(session)
        live_before = _live_fingerprint(session)
        token_before = get_secret(HUBSPOT_TOKEN)
        path = write_synthetic_workbook(tmp_path / "opportunities_v1.xlsx", "v1")
        result = load_synthetic_excel(session, version="v1", workbook_path=path)
        session.commit()
        assert result["ok"] is True
        assert result["organisation_id"] == SYNTHETIC_ORG_ID
        assert result["source"] == SYNTHETIC_EXCEL_SOURCE
        extracts = list(
            session.scalars(
                select(SyntheticExcelExtract).where(SyntheticExcelExtract.organisation_id == SYNTHETIC_ORG_ID)
            )
        )
        snapshots = list(
            session.scalars(
                select(OpportunitySnapshot).where(
                    OpportunitySnapshot.organisation_id == SYNTHETIC_ORG_ID,
                    OpportunitySnapshot.source_system == SYNTHETIC_EXCEL_SOURCE,
                )
            )
        )
        assert len(extracts) == 21
        assert len(snapshots) == 21
        assert all(row.source_system == SYNTHETIC_EXCEL_SOURCE for row in extracts)
        assert all(row.source_opportunity_id.startswith("syn_xl_") for row in snapshots)
        spares = next(row for row in extracts if row.excel_opportunity_id == "syn_xl_harbour_spares")
        assert spares.deal_value == "TBC"
        snapshot = next(row for row in snapshots if row.source_opportunity_id == "syn_xl_harbour_spares")
        assert snapshot.value == "TBC"
        assert snapshot.value != "0"
        unnamed = next(row for row in snapshots if row.source_opportunity_id == "syn_xl_unnamed_hold")
        assert unnamed.display_name == ""
        assert unnamed.coverage == "incomplete"
        activities = list(
            session.scalars(
                select(ActivityContext).where(
                    ActivityContext.organisation_id == SYNTHETIC_ORG_ID,
                    ActivityContext.source_system == SYNTHETIC_EXCEL_SOURCE,
                )
            )
        )
        assert activities
        assert all(row.measure == "record_update" for row in activities)
        assert all(row.last_customer_engagement_at == "" for row in snapshots)
        assert _count(session, OpportunityLink, SYNTHETIC_ORG_ID) == 0
        assert _count(session, OpportunitySnapshot, DEMO_ORG_ID) == helios_before["snapshots"]
        assert _helios_fingerprint(session) == helios_before
        assert _live_fingerprint(session) == live_before
        assert get_secret(HUBSPOT_TOKEN) == token_before
        excel_source = session.scalars(
            select(ContextSource).where(
                ContextSource.organisation_id == SYNTHETIC_ORG_ID,
                ContextSource.key == SYNTHETIC_EXCEL_SOURCE,
            )
        ).one()
        assert excel_source.status == "loaded"
        assert "validation warnings" in excel_source.last_error
        hubspot_source = session.scalars(
            select(ContextSource).where(
                ContextSource.organisation_id == SYNTHETIC_ORG_ID,
                ContextSource.key == SYNTHETIC_HUBSPOT_SOURCE,
            )
        ).one()
        assert hubspot_source.status == "not_loaded"
        refs = list(
            session.scalars(
                select(SourceRef).where(
                    SourceRef.organisation_id == SYNTHETIC_ORG_ID,
                    SourceRef.source_system == SYNTHETIC_EXCEL_SOURCE,
                )
            )
        )
        assert refs
        assert all("onedrive" not in (row.deep_link or "").lower() for row in refs)
        assert all("graph.microsoft" not in (row.deep_link or "").lower() for row in refs)
    finally:
        session.close()
        app.state.engine.dispose()


def test_later_excel_version_updates_excel_history_and_leaves_hubspot_unchanged(tmp_path: Path):
    app = _app(tmp_path)
    session = app.state.Session()
    try:
        load_synthetic_hubspot(session)
        v1_path = write_synthetic_workbook(tmp_path / "v1.xlsx", "v1")
        load_synthetic_excel(session, version="v1", workbook_path=v1_path)
        session.commit()
        hubspot_torvik = session.scalars(
            select(OpportunitySnapshot).where(
                OpportunitySnapshot.organisation_id == SYNTHETIC_ORG_ID,
                OpportunitySnapshot.source_system == SYNTHETIC_HUBSPOT_SOURCE,
                OpportunitySnapshot.source_opportunity_id == "syn_dl_torvik_camera",
            )
        ).one()
        hubspot_value = hubspot_torvik.value
        hubspot_history = _count(session, OpportunitySnapshotHistory, SYNTHETIC_ORG_ID)
        excel_history_before = session.scalar(
            select(func.count()).select_from(OpportunitySnapshotHistory).where(
                OpportunitySnapshotHistory.organisation_id == SYNTHETIC_ORG_ID,
                OpportunitySnapshotHistory.source_system == SYNTHETIC_EXCEL_SOURCE,
            )
        )
        v2_path = write_synthetic_workbook(tmp_path / "v2.xlsx", "v2")
        load_synthetic_excel(session, version="v2", workbook_path=v2_path)
        session.commit()
        session.expire_all()
        excel_torvik = session.scalars(
            select(SyntheticExcelExtract).where(
                SyntheticExcelExtract.excel_opportunity_id == "syn_xl_torvik_camera"
            )
        ).one()
        assert excel_torvik.deal_value == "79000"
        assert excel_torvik.workbook_version == "v2"
        assert excel_torvik.excel_opportunity_id == "syn_xl_torvik_camera"
        hubspot_after = session.scalars(
            select(OpportunitySnapshot).where(
                OpportunitySnapshot.organisation_id == SYNTHETIC_ORG_ID,
                OpportunitySnapshot.source_system == SYNTHETIC_HUBSPOT_SOURCE,
                OpportunitySnapshot.source_opportunity_id == "syn_dl_torvik_camera",
            )
        ).one()
        assert hubspot_after.value == hubspot_value == "67000"
        excel_history_after = session.scalar(
            select(func.count()).select_from(OpportunitySnapshotHistory).where(
                OpportunitySnapshotHistory.organisation_id == SYNTHETIC_ORG_ID,
                OpportunitySnapshotHistory.source_system == SYNTHETIC_EXCEL_SOURCE,
            )
        )
        assert excel_history_after > excel_history_before
        hubspot_history_after = session.scalar(
            select(func.count()).select_from(OpportunitySnapshotHistory).where(
                OpportunitySnapshotHistory.organisation_id == SYNTHETIC_ORG_ID,
                OpportunitySnapshotHistory.source_system == SYNTHETIC_HUBSPOT_SOURCE,
            )
        )
        assert hubspot_history_after <= hubspot_history
        excel_checkpoint = session.scalars(
            select(SourceCheckpoint).where(
                SourceCheckpoint.organisation_id == SYNTHETIC_ORG_ID,
                SourceCheckpoint.source_key == SYNTHETIC_EXCEL_SOURCE,
            )
        ).one()
        hubspot_checkpoint = session.scalars(
            select(SourceCheckpoint).where(
                SourceCheckpoint.organisation_id == SYNTHETIC_ORG_ID,
                SourceCheckpoint.source_key == SYNTHETIC_HUBSPOT_SOURCE,
            )
        ).one()
        assert excel_checkpoint.cursor == "v2"
        assert hubspot_checkpoint.cursor
        assert hubspot_checkpoint.cursor != "v2"
        unchanged = load_synthetic_excel(session, version="v2", workbook_path=v2_path)
        session.commit()
        assert unchanged["records"] == 0
        assert _count(session, OpportunityLink, SYNTHETIC_ORG_ID) == 0
    finally:
        session.close()
        app.state.engine.dispose()


def test_excel_load_refuses_helios_and_live_and_startup_stays_empty(tmp_path: Path):
    app = _app(tmp_path)
    session = app.state.Session()
    try:
        path = write_synthetic_workbook(tmp_path / "v1.xlsx", "v1")
        try:
            load_synthetic_excel(session, DEMO_ORG_ID, version="v1", workbook_path=path)
            raise AssertionError("Helios load should have been refused")
        except IsolationError:
            session.rollback()
        try:
            load_synthetic_excel(session, LIVE_ORG_ID, version="v1", workbook_path=path)
            raise AssertionError("Live load should have been refused")
        except IsolationError:
            session.rollback()
        excel = session.scalars(
            select(ContextSource).where(
                ContextSource.organisation_id == SYNTHETIC_ORG_ID,
                ContextSource.key == SYNTHETIC_EXCEL_SOURCE,
            )
        ).one()
        assert excel.status == "not_loaded"
        assert _count(session, SyntheticExcelExtract, SYNTHETIC_ORG_ID) == 0
        assert _count(session, OpportunitySnapshot, SYNTHETIC_ORG_ID) == 0
        source = inspect.getsource(load_synthetic_excel)
        parser_source = inspect.getsource(parse_synthetic_workbook)
        combined = source + parser_source
        assert "graph.microsoft.com" not in combined
        assert "login.microsoftonline.com" not in combined
        assert "msal" not in combined.lower()
    finally:
        session.close()
        app.state.engine.dispose()


def test_timeline_date_selects_workbook_version_without_loading_on_startup(tmp_path: Path):
    app = _app(tmp_path)
    session = app.state.Session()
    try:
        excel = session.scalars(
            select(ContextSource).where(
                ContextSource.organisation_id == SYNTHETIC_ORG_ID,
                ContextSource.key == SYNTHETIC_EXCEL_SOURCE,
            )
        ).one()
        assert excel.status == "not_loaded"
        assert fixture_path("v1").is_file()
        first = load_synthetic_excel(session)
        session.commit()
        assert first["version"] == "v1"
        assert first["as_of"] == SYNTHETIC_START_DATE.isoformat()
        advance_synthetic_timeline(session, days=14)
        second = load_synthetic_excel(session)
        session.commit()
        assert second["version"] == "v2"
        torvik = session.scalars(
            select(SyntheticExcelExtract).where(
                SyntheticExcelExtract.excel_opportunity_id == "syn_xl_torvik_camera"
            )
        ).one()
        assert torvik.deal_value == "79000"
        advance_synthetic_timeline(session, days=7)
        third = load_synthetic_excel(session)
        session.commit()
        assert third["version"] == "v3"
        westmere = session.scalars(
            select(SyntheticExcelExtract).where(
                SyntheticExcelExtract.excel_opportunity_id == "syn_xl_westmere_berth"
            )
        ).one()
        assert westmere.close_date == "2026-05-01"
        assert westmere.excel_opportunity_id == "syn_xl_westmere_berth"
    finally:
        session.close()
        app.state.engine.dispose()
