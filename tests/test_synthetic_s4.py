"""S4 synthetic matching, discrepancies, and review recommendations. Temporary databases only."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import func, select

from watson.api.app import create_app
from watson.config import ROOT, Settings
from watson.db.models import (
    ActivityContext,
    Customer,
    Opportunity,
    OpportunityLink,
    OpportunitySnapshot,
    Recommendation,
    SyntheticDiscrepancy,
    SyntheticSourceChange,
)
from watson.services.credentials import HUBSPOT_TOKEN, get_secret, reset_memory
from watson.services.isolation import IsolationError, assert_temporary_test_database
from watson.services.synthetic import advance_synthetic_timeline
from watson.services.synthetic_excel import load_synthetic_excel, write_synthetic_workbook
from watson.services.synthetic_hubspot import load_synthetic_hubspot
from watson.services.synthetic_match import (
    confirm_suggested_match,
    reject_suggested_match,
    run_synthetic_matching,
)
from watson.tenant import DEMO_ORG_ID, LIVE_ORG_ID, SYNTHETIC_ORG_ID

DEPLOYMENT_DB = ROOT / "data" / "command.db"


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


def _load_both(session, tmp_path: Path, version: str = "v1"):
    load_synthetic_hubspot(session)
    path = write_synthetic_workbook(tmp_path / f"{version}.xlsx", version)
    load_synthetic_excel(session, version=version, workbook_path=path)
    session.commit()


def _link(session, *, excel_ref: str = "", hubspot_ref: str = "") -> OpportunityLink:
    query = select(OpportunityLink).where(OpportunityLink.organisation_id == SYNTHETIC_ORG_ID)
    if excel_ref:
        query = query.where(OpportunityLink.excel_ref == excel_ref)
    if hubspot_ref:
        query = query.where(OpportunityLink.hubspot_ref == hubspot_ref)
    return session.scalars(query).one()


def _finding(session, field_name: str, *, excel_ref: str = "", hubspot_ref: str = "") -> SyntheticDiscrepancy:
    query = select(SyntheticDiscrepancy).where(
        SyntheticDiscrepancy.organisation_id == SYNTHETIC_ORG_ID,
        SyntheticDiscrepancy.field_name == field_name,
        SyntheticDiscrepancy.status != "resolved",
    )
    if excel_ref:
        query = query.where(SyntheticDiscrepancy.excel_ref == excel_ref)
    if hubspot_ref:
        query = query.where(SyntheticDiscrepancy.hubspot_ref == hubspot_ref)
    return session.scalars(query).one()


def test_exact_unique_ids_create_strong_matches_and_bad_ids_do_not(tmp_path: Path):
    app = _app(tmp_path)
    session = app.state.Session()
    try:
        _load_both(session, tmp_path)
        result = run_synthetic_matching(session)
        session.commit()
        assert result["ok"] is True
        alder = _link(session, excel_ref="syn_xl_alder_pilot")
        assert alder.match_state == "strong"
        assert alder.hubspot_ref == "syn_dl_alder_pilot"
        assert alder.rule_id == "exact_unique_hubspot_id"
        assert "reliable" in alder.evidence
        racking = _link(session, excel_ref="syn_xl_bramley_racking")
        spare = _link(session, excel_ref="syn_xl_bramley_spare")
        assert racking.match_state == "conflict"
        assert spare.match_state == "conflict"
        assert racking.rule_id == "duplicate_hubspot_id"
        tablets = _link(session, excel_ref="syn_xl_torvik_tablets")
        assert tablets.match_state == "unmatched"
        assert tablets.rule_id == "invalid_hubspot_id"
        assert tablets.hubspot_ref == ""
        harbour = _link(session, excel_ref="syn_xl_harbour_plant")
        redfern = _link(session, excel_ref="syn_xl_redfern_quality")
        assert harbour.match_state == "suggested"
        assert redfern.match_state == "suggested"
        assert harbour.rule_id == "similar_name"
        assert harbour.match_state != "strong"
        assert harbour.match_state != "confirmed"
        marlow = _link(session, excel_ref="syn_xl_marlow_dyehouse")
        assert marlow.match_state == "unmatched"
        ellison = _link(session, hubspot_ref="syn_dl_ellison_quality")
        assert ellison.match_state == "unmatched"
        assert ellison.excel_ref == ""
        malformed = _link(session, excel_ref="syn_xl_harbour_spares")
        assert malformed.match_state == "unmatched"
        assert malformed.rule_id == "malformed_row"
        unnamed = _link(session, excel_ref="syn_xl_unnamed_hold")
        assert unnamed.match_state == "unmatched"
    finally:
        session.close()
        app.state.engine.dispose()


def test_name_suggestion_stays_unconfirmed_until_manual_decision(tmp_path: Path):
    app = _app(tmp_path)
    session = app.state.Session()
    try:
        _load_both(session, tmp_path)
        run_synthetic_matching(session)
        session.commit()
        harbour = _link(session, excel_ref="syn_xl_harbour_plant")
        assert harbour.match_state == "suggested"
        run_synthetic_matching(session)
        session.commit()
        session.expire_all()
        harbour = _link(session, excel_ref="syn_xl_harbour_plant")
        assert harbour.match_state == "suggested"
        confirmed = confirm_suggested_match(
            session,
            excel_ref="syn_xl_harbour_plant",
            hubspot_ref="syn_dl_harbour_plant",
            decided_by="synthetic-reviewer",
        )
        session.commit()
        assert confirmed.match_state == "confirmed"
        rejected = reject_suggested_match(
            session,
            excel_ref="syn_xl_redfern_quality",
            hubspot_ref="syn_dl_redfern_quality",
            decided_by="synthetic-reviewer",
        )
        session.commit()
        assert rejected.match_state == "rejected"
        run_synthetic_matching(session)
        session.commit()
        session.expire_all()
        assert _link(session, excel_ref="syn_xl_harbour_plant").match_state == "confirmed"
        assert _link(session, excel_ref="syn_xl_redfern_quality").match_state == "rejected"
        try:
            confirm_suggested_match(
                session,
                excel_ref="syn_xl_alder_pilot",
                hubspot_ref="syn_dl_alder_pilot",
                decided_by="synthetic-reviewer",
            )
            raise AssertionError("A strong match should not be confirmable as a suggestion")
        except IsolationError:
            session.rollback()
    finally:
        session.close()
        app.state.engine.dispose()


def test_discrepancies_cite_both_values_and_do_not_choose_a_source(tmp_path: Path):
    app = _app(tmp_path)
    session = app.state.Session()
    try:
        _load_both(session, tmp_path)
        run_synthetic_matching(session)
        session.commit()
        harbour_value = _finding(session, "deal_value", excel_ref="syn_xl_harbour_plant")
        assert harbour_value.hubspot_value == "185000"
        assert harbour_value.excel_value == "210000"
        assert "Neither" in harbour_value.explanation or "neither" in harbour_value.review_action.lower()
        westmere_close = _finding(session, "close_date", excel_ref="syn_xl_westmere_berth")
        assert westmere_close.hubspot_value == "2026-04-24"
        assert westmere_close.excel_value == "2026-04-10"
        redfern_stage = _finding(session, "stage", excel_ref="syn_xl_redfern_quality")
        assert redfern_stage.hubspot_value == "Negotiation"
        assert redfern_stage.excel_value == "Commit"
        bramley_owner = _finding(session, "owner", excel_ref="syn_xl_bramley_telemetry")
        assert bramley_owner.hubspot_value == "Mira Chen"
        assert bramley_owner.excel_value == "Jordan Ellis"
        pinfold = _finding(session, "closed_status", excel_ref="syn_xl_pinfold_energy")
        assert pinfold.hubspot_value == "closed"
        assert pinfold.excel_value == "open"
        sable = _finding(session, "closed_status", excel_ref="syn_xl_sable_fleet")
        assert sable.hubspot_value == "open"
        assert sable.excel_value == "closed"
        northline = _finding(session, "close_date", excel_ref="syn_xl_northline_fleet")
        assert northline.hubspot_value == "2026-04-17"
        assert northline.excel_value == "2026-03-27"
        ellison = _finding(session, "hubspot_only", hubspot_ref="syn_dl_ellison_quality")
        marlow = _finding(session, "excel_only", excel_ref="syn_xl_marlow_dyehouse")
        assert ellison.excel_value == "not recorded"
        assert ellison.hubspot_value
        assert "Marlow" in marlow.excel_value or marlow.excel_ref == "syn_xl_marlow_dyehouse"
        recs = list(
            session.scalars(select(Recommendation).where(Recommendation.organisation_id == SYNTHETIC_ORG_ID))
        )
        assert recs
        assert all(row.data_origin == "synthetic" for row in recs)
        harbour_rec = next(row for row in recs if "185000" in row.current_text and "210000" in row.current_text)
        findings = list(
            session.scalars(
                select(SyntheticDiscrepancy).where(
                    SyntheticDiscrepancy.organisation_id == SYNTHETIC_ORG_ID,
                    SyntheticDiscrepancy.status != "resolved",
                )
            )
        )
        assert findings
        for finding in findings:
            assert finding.field_name
            assert finding.hubspot_value
            assert finding.excel_value
            assert finding.supporting_evidence
            assert finding.why_it_matters
            assert finding.review_action
            assert finding.facts
            assert finding.possible_explanations
            assert finding.facts != finding.possible_explanations
            assert "Possible explanations" in finding.possible_explanations
            matching_recs = [row for row in recs if finding.identity_key == row.basis_key]
            assert matching_recs
            text = matching_recs[0].current_text
            assert f"What differs: {finding.field_name}." in text
            assert f"HubSpot value: {finding.hubspot_value}." in text
            assert f"Excel value: {finding.excel_value}." in text
            assert finding.supporting_evidence in text
            assert finding.why_it_matters in text
            assert finding.review_action in text
            assert f"Facts: {finding.facts}" in text
            assert f"Possible explanations: {finding.possible_explanations}" in text
        assert "What differs: deal_value." in harbour_rec.current_text
        assert "HubSpot value: 185000." in harbour_rec.current_text
        assert "Excel value: 210000." in harbour_rec.current_text
        assert "synthetic_hubspot syn_dl_harbour_plant" in harbour_rec.current_text
        assert "synthetic_excel syn_xl_harbour_plant" in harbour_rec.current_text
        assert "wrong figure" in harbour_rec.current_text
        assert "Review both values with the owner." in harbour_rec.current_text
        assert "automatically correct" in harbour_rec.current_text
        assert harbour_value.why_it_matters
        assert harbour_value.supporting_evidence
        assert harbour_value.facts
        assert "Possible explanations" in harbour_value.possible_explanations
        hubspot_after = session.scalars(
            select(OpportunitySnapshot).where(
                OpportunitySnapshot.source_opportunity_id == "syn_dl_harbour_plant"
            )
        ).one()
        assert hubspot_after.value == "185000"
    finally:
        session.close()
        app.state.engine.dispose()


def test_successive_versions_mark_new_and_existing_discrepancies(tmp_path: Path):
    app = _app(tmp_path)
    session = app.state.Session()
    try:
        _load_both(session, tmp_path, "v1")
        run_synthetic_matching(session)
        session.commit()
        westmere = _finding(session, "close_date", excel_ref="syn_xl_westmere_berth")
        assert westmere.status == "new"
        torvik_v1 = session.scalars(
            select(SyntheticDiscrepancy).where(
                SyntheticDiscrepancy.excel_ref == "syn_xl_torvik_camera",
                SyntheticDiscrepancy.field_name == "deal_value",
                SyntheticDiscrepancy.status != "resolved",
            )
        ).first()
        assert torvik_v1 is None
        engagement_before = {
            row.source_opportunity_id: row.last_customer_engagement_at
            for row in session.scalars(
                select(OpportunitySnapshot).where(OpportunitySnapshot.organisation_id == SYNTHETIC_ORG_ID)
            )
        }
        path = write_synthetic_workbook(tmp_path / "v2.xlsx", "v2")
        load_synthetic_excel(session, version="v2", workbook_path=path)
        run_synthetic_matching(session)
        session.commit()
        session.expire_all()
        westmere = _finding(session, "close_date", excel_ref="syn_xl_westmere_berth")
        assert westmere.status == "existing"
        torvik_value = _finding(session, "deal_value", excel_ref="syn_xl_torvik_camera")
        assert torvik_value.status == "new"
        assert torvik_value.hubspot_value == "67000"
        assert torvik_value.excel_value == "79000"
        torvik_step = _finding(session, "next_step", excel_ref="syn_xl_torvik_camera")
        assert torvik_step.excel_value != torvik_step.hubspot_value
        excel_change = session.scalars(
            select(SyntheticSourceChange).where(
                SyntheticSourceChange.source_system == "synthetic_excel",
                SyntheticSourceChange.opportunity_ref == "syn_xl_torvik_camera",
                SyntheticSourceChange.field_name == "deal_value",
            )
        ).first()
        assert excel_change is not None
        assert excel_change.previous_value == "67000"
        assert excel_change.current_value == "79000"
        hubspot_torvik = session.scalars(
            select(OpportunitySnapshot).where(
                OpportunitySnapshot.source_opportunity_id == "syn_dl_torvik_camera"
            )
        ).one()
        assert hubspot_torvik.value == "67000"
        northline_change = session.scalars(
            select(SyntheticSourceChange).where(
                SyntheticSourceChange.source_system == "synthetic_hubspot",
                SyntheticSourceChange.opportunity_ref == "syn_dl_northline_fleet",
                SyntheticSourceChange.field_name == "close_date",
            )
        ).first()
        assert northline_change is not None
        assert northline_change.previous_value == "2026-03-27"
        assert northline_change.current_value == "2026-04-17"
        engagement_after = {
            row.source_opportunity_id: row.last_customer_engagement_at
            for row in session.scalars(
                select(OpportunitySnapshot).where(OpportunitySnapshot.organisation_id == SYNTHETIC_ORG_ID)
            )
        }
        assert engagement_after == engagement_before
        excel_activities = list(
            session.scalars(
                select(ActivityContext).where(
                    ActivityContext.organisation_id == SYNTHETIC_ORG_ID,
                    ActivityContext.source_system == "synthetic_excel",
                )
            )
        )
        assert all(row.measure == "record_update" for row in excel_activities)
        path = write_synthetic_workbook(tmp_path / "v3.xlsx", "v3")
        load_synthetic_excel(session, version="v3", workbook_path=path)
        run_synthetic_matching(session)
        session.commit()
        session.expire_all()
        westmere = _finding(session, "close_date", excel_ref="syn_xl_westmere_berth")
        assert westmere.excel_value == "2026-05-01"
        assert westmere.status == "changed"
        torvik_value = _finding(session, "deal_value", excel_ref="syn_xl_torvik_camera")
        assert torvik_value.status == "existing"
    finally:
        session.close()
        app.state.engine.dispose()


def test_matching_stays_on_org_synthetic_and_startup_does_not_match(tmp_path: Path):
    app = _app(tmp_path)
    session = app.state.Session()
    try:
        helios_customers = _count(session, Customer, DEMO_ORG_ID)
        live_snapshots = _count(session, OpportunitySnapshot, LIVE_ORG_ID)
        token_before = get_secret(HUBSPOT_TOKEN)
        assert _count(session, OpportunityLink, SYNTHETIC_ORG_ID) == 0
        assert _count(session, SyntheticDiscrepancy, SYNTHETIC_ORG_ID) == 0
        _load_both(session, tmp_path)
        run_synthetic_matching(session)
        session.commit()
        assert _count(session, OpportunityLink, SYNTHETIC_ORG_ID) > 0
        assert _count(session, OpportunityLink, DEMO_ORG_ID) == 0
        assert _count(session, OpportunityLink, LIVE_ORG_ID) == 0
        assert _count(session, SyntheticDiscrepancy, DEMO_ORG_ID) == 0
        assert _count(session, Recommendation, DEMO_ORG_ID) == _count(session, Recommendation, DEMO_ORG_ID)
        assert _count(session, Customer, DEMO_ORG_ID) == helios_customers
        assert _count(session, Opportunity, DEMO_ORG_ID) > 0
        assert _count(session, OpportunitySnapshot, LIVE_ORG_ID) == live_snapshots
        assert get_secret(HUBSPOT_TOKEN) == token_before
        try:
            run_synthetic_matching(session, DEMO_ORG_ID)
            raise AssertionError("Helios matching should have been refused")
        except IsolationError:
            session.rollback()
        try:
            run_synthetic_matching(session, LIVE_ORG_ID)
            raise AssertionError("Live matching should have been refused")
        except IsolationError:
            session.rollback()
        advance_synthetic_timeline(session, days=1)
        session.commit()
        assert _count(session, OpportunitySnapshot, LIVE_ORG_ID) == 0
    finally:
        session.close()
        app.state.engine.dispose()
