"""HTTP routes. They stay thin: read models for pages, services for decisions."""

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from watson.api.deps import filter_params, get_db
from watson.api.schemas import (
    CommitmentIn,
    CommitmentPatch,
    DecisionIn,
    SettingsPatch,
    SyntheticMatchDecisionIn,
    SyntheticTimelineAdvanceIn,
    SyntheticTodayDecisionIn,
)
from watson.dal.filters import PortfolioFilter
from watson.db.models import Approval, Commitment
from watson.errors import AppError
from watson.readmodels import (
    activity,
    approval_dict,
    approvals,
    briefing,
    commitment_dict,
    commitments,
    customer_detail,
    customers,
    deal_detail,
    deals,
    files,
    filters,
    forecast,
    health,
    integration_payload,
    integrations,
    job_payload,
    meta,
    overview,
    settings_payload,
)
from watson.seed.demo import reset_demo
from watson.services.actor import current_actor
from watson.services.ai import assess_deal, portfolio_note, status_for
from watson.services.ai.pipeline import save_model, selected_model
from watson.services.approval import RESULT_NOTE, decide
from watson.services.audit import record
from watson.services.commitments import create_commitment, update_commitment
from watson.services.integration import save_poll_interval
from watson.services.credentials import (
    HUBSPOT_TOKEN,
    CredentialStoreError,
    delete_secret,
    save_secret,
)
from watson.services.file_protection import protect_data_files
from watson.services.hubspot.ingest import refresh_hubspot, storage_gate
from watson.services.isolation import IsolationError
from watson.services.live_context import live_activity, live_customers, live_opportunities, live_recommendations
from watson.services.real_feed import real_feed_status
from watson.services.status import system_status
from watson.services.synthetic_dashboard import (
    synthetic_activity,
    synthetic_crm_updates,
    synthetic_customer_detail,
    synthetic_customers,
    synthetic_insights,
    synthetic_monitoring,
    synthetic_opportunities,
    synthetic_opportunity_detail,
    synthetic_shell,
    synthetic_status,
    synthetic_today,
)
from watson.services.synthetic_match import confirm_suggested_match, reject_suggested_match, run_synthetic_matching
from watson.services.synthetic_monitor import run_synthetic_monitoring
from watson.services.synthetic_timeline import (
    advance_synthetic_demonstration,
    read_synthetic_demonstration,
    reset_synthetic_demonstration,
    start_synthetic_demonstration,
)
from watson.services.sync import manual_refresh
from watson.tenant import LIVE_ORG_ID, current_organisation_id
from watson.dal import queries

router = APIRouter()


@router.get("/health")
def get_health(db: Session = Depends(get_db)) -> dict:
    return health(db)


@router.get("/synthetic/timeline")
def get_synthetic_timeline(db: Session = Depends(get_db)) -> dict:
    return read_synthetic_demonstration(db)


@router.post("/synthetic/timeline/start")
def post_synthetic_timeline_start(db: Session = Depends(get_db)) -> dict:
    return _synthetic_timeline_action(db, start_synthetic_demonstration)


@router.post("/synthetic/timeline/advance")
def post_synthetic_timeline_advance(body: SyntheticTimelineAdvanceIn, db: Session = Depends(get_db)) -> dict:
    def _advance(session: Session) -> dict:
        return advance_synthetic_demonstration(session, days=body.days, weeks=body.weeks)

    return _synthetic_timeline_action(db, _advance)


@router.post("/synthetic/timeline/reset")
def post_synthetic_timeline_reset(db: Session = Depends(get_db)) -> dict:
    return _synthetic_timeline_action(db, reset_synthetic_demonstration)


def _synthetic_timeline_action(db: Session, action) -> dict:
    try:
        return action(db)
    except IsolationError as exc:
        db.rollback()
        raise AppError(400, exc.message) from exc


def _synthetic_read(db: Session, action):
    try:
        return action(db)
    except IsolationError as exc:
        raise AppError(404, exc.message) from exc


@router.get("/synthetic/meta")
def get_synthetic_meta(db: Session = Depends(get_db)) -> dict:
    return synthetic_shell(db)


@router.get("/synthetic/today")
def get_synthetic_today(request: Request, db: Session = Depends(get_db)) -> dict:
    return synthetic_today(db, request.app.state.settings)


@router.post("/synthetic/today/retry")
def post_synthetic_today_retry(request: Request, db: Session = Depends(get_db)) -> dict:
    from watson.services.synthetic_today_ai import retry_today_inference

    return retry_today_inference(db, request.app.state.settings)


@router.post("/synthetic/today/actions/{recommendation_id}/decision")
def post_synthetic_today_decision(recommendation_id: str, body: SyntheticTodayDecisionIn, db: Session = Depends(get_db)) -> dict:
    from watson.services.synthetic_today_ai import decide_today_action

    return decide_today_action(
        db,
        recommendation_id=recommendation_id,
        decision=body.decision,
        reason=body.reason,
        edited_text=body.edited_text,
        defer_days=body.defer_days,
        decided_by=body.decided_by,
    )


@router.get("/synthetic/activity")
def get_synthetic_activity(measure: str = "", source: str = "", db: Session = Depends(get_db)) -> dict:
    return synthetic_activity(db, measure=measure, source=source)


@router.get("/synthetic/opportunities")
def get_synthetic_opportunities(
    q: str = "",
    stage: str = "",
    owner: str = "",
    match_state: str = "",
    source: str = "",
    scope: str = "open",
    db: Session = Depends(get_db),
) -> dict:
    if scope not in {"open", "all"}:
        raise AppError(422, "Scope must be open or all.")
    return synthetic_opportunities(
        db,
        q=q,
        stage=stage,
        owner=owner,
        match_state=match_state,
        source=source,
        scope=scope,
    )


@router.get("/synthetic/opportunities/{opportunity_id}")
def get_synthetic_opportunity(opportunity_id: str, db: Session = Depends(get_db)) -> dict:
    return _synthetic_read(db, lambda session: synthetic_opportunity_detail(session, opportunity_id))


@router.get("/synthetic/customers")
def get_synthetic_customers(q: str = "", db: Session = Depends(get_db)) -> dict:
    return synthetic_customers(db, q=q)


@router.get("/synthetic/customers/{customer_id:path}")
def get_synthetic_customer(customer_id: str, db: Session = Depends(get_db)) -> dict:
    return _synthetic_read(db, lambda session: synthetic_customer_detail(session, customer_id))


@router.get("/synthetic/insights")
def get_synthetic_insights(db: Session = Depends(get_db)) -> dict:
    return synthetic_insights(db)


@router.get("/synthetic/monitoring")
def get_synthetic_monitoring(include_resolved: bool = False, db: Session = Depends(get_db)) -> dict:
    return synthetic_monitoring(db, include_resolved=include_resolved)


@router.get("/synthetic/crm-updates")
def get_synthetic_crm_updates(db: Session = Depends(get_db)) -> dict:
    return synthetic_crm_updates(db)


@router.get("/synthetic/status")
def get_synthetic_status(db: Session = Depends(get_db)) -> dict:
    return synthetic_status(db)


@router.post("/synthetic/matches/confirm")
def post_synthetic_match_confirm(body: SyntheticMatchDecisionIn, db: Session = Depends(get_db)) -> dict:
    return _synthetic_match_decision(db, body, confirm_suggested_match)


@router.post("/synthetic/matches/reject")
def post_synthetic_match_reject(body: SyntheticMatchDecisionIn, db: Session = Depends(get_db)) -> dict:
    return _synthetic_match_decision(db, body, reject_suggested_match)


def _synthetic_match_decision(db: Session, body: SyntheticMatchDecisionIn, action) -> dict:
    try:
        link = action(
            db,
            excel_ref=body.excel_ref,
            hubspot_ref=body.hubspot_ref,
            decided_by=body.decided_by,
        )
        run_synthetic_matching(db)
        run_synthetic_monitoring(db)
        return {
            "ok": True,
            "organisation_id": link.organisation_id,
            "excel_ref": link.excel_ref,
            "hubspot_ref": link.hubspot_ref,
            "match_state": link.match_state,
        }
    except IsolationError as exc:
        db.rollback()
        raise AppError(400, exc.message) from exc


@router.get("/meta")
def get_meta(request: Request, db: Session = Depends(get_db)) -> dict:
    payload = meta(db, current_organisation_id())
    return _with_local_model(payload, status_for(db, request.app.state.settings))


@router.get("/filters")
def get_filters(db: Session = Depends(get_db)) -> dict:
    return filters(db, current_organisation_id())


@router.get("/overview")
def get_overview(
    request: Request,
    portfolio: PortfolioFilter = Depends(filter_params),
    db: Session = Depends(get_db),
) -> dict:
    payload = overview(db, current_organisation_id(), portfolio)
    return _with_local_model(payload, status_for(db, request.app.state.settings))


@router.get("/briefing")
def get_briefing(
    portfolio: PortfolioFilter = Depends(filter_params),
    db: Session = Depends(get_db),
) -> dict:
    return briefing(db, current_organisation_id(), portfolio)


@router.get("/deals")
def get_deals(
    request: Request,
    scope: str = "open",
    portfolio: PortfolioFilter = Depends(filter_params),
    db: Session = Depends(get_db),
) -> dict:
    if scope not in {"open", "all"}:
        raise AppError(422, "Scope must be open or all.")
    payload = deals(db, current_organisation_id(), portfolio, scope)
    payload["live"] = live_opportunities(db, request.app.state.settings.database_path, LIVE_ORG_ID)
    return payload


@router.get("/deals/{deal_id}")
def get_deal(deal_id: str, request: Request, db: Session = Depends(get_db)) -> dict:
    payload = deal_detail(db, current_organisation_id(), deal_id)
    if payload is None:
        raise AppError(404, "That opportunity is not in the demo portfolio.")
    return _with_local_model(payload, assess_deal(db, request.app.state.settings, payload["deal"]))


@router.get("/customers")
def get_customers(
    request: Request,
    portfolio: PortfolioFilter = Depends(filter_params),
    db: Session = Depends(get_db),
) -> dict:
    payload = customers(db, current_organisation_id(), portfolio)
    payload["live"] = live_customers(db, request.app.state.settings.database_path, LIVE_ORG_ID)
    return payload


@router.get("/customers/{customer_id}")
def get_customer(customer_id: str, db: Session = Depends(get_db)) -> dict:
    payload = customer_detail(db, current_organisation_id(), customer_id)
    if payload is None:
        raise AppError(404, "That customer is not in the demo portfolio.")
    return payload


@router.get("/commitments")
def get_commitments(
    status: str | None = None,
    portfolio: PortfolioFilter = Depends(filter_params),
    db: Session = Depends(get_db),
) -> dict:
    return commitments(db, current_organisation_id(), portfolio, status)


@router.post("/commitments", status_code=201)
def post_commitment(body: CommitmentIn, db: Session = Depends(get_db)) -> dict:
    actor_id, actor = current_actor(db)
    created = create_commitment(
        db,
        organisation_id=current_organisation_id(),
        customer_id=body.customer_id,
        opportunity_id=body.opportunity_id or None,
        owner_name=body.owner_name,
        owner_side=body.owner_side,
        description=body.description,
        importance=body.importance,
        due_date=body.due_date,
        status=body.status,
        actor=actor,
        actor_user_id=actor_id,
    )
    return _present_commitment(db, created)


@router.patch("/commitments/{commitment_id}")
def patch_commitment(commitment_id: str, body: CommitmentPatch, db: Session = Depends(get_db)) -> dict:
    commitment = _commitment(db, commitment_id)
    actor_id, actor = current_actor(db)
    update_commitment(
        db,
        commitment,
        description=body.description,
        owner_name=body.owner_name,
        owner_side=body.owner_side,
        importance=body.importance,
        due_date=body.due_date,
        status=body.status,
        note=body.note,
        actor=actor,
        actor_user_id=actor_id,
    )
    return _present_commitment(db, commitment)


@router.get("/approvals")
def get_approvals(
    status: str | None = None,
    portfolio: PortfolioFilter = Depends(filter_params),
    db: Session = Depends(get_db),
) -> dict:
    return approvals(db, current_organisation_id(), portfolio, status)


@router.post("/approvals/{approval_id}/decision")
def post_decision(approval_id: str, body: DecisionIn, db: Session = Depends(get_db)) -> dict:
    approval = _approval(db, approval_id)
    actor_id, actor = current_actor(db)
    decide(
        db,
        approval,
        action=body.action,
        note=body.note,
        proposed_value=body.proposed_value,
        actor=actor,
        actor_user_id=actor_id,
    )
    payload = _present_approval(db, approval)
    payload["result_note"] = RESULT_NOTE
    return payload


@router.get("/forecast")
def get_forecast(
    request: Request,
    portfolio: PortfolioFilter = Depends(filter_params),
    db: Session = Depends(get_db),
) -> dict:
    payload = forecast(db, current_organisation_id(), portfolio)
    settings = request.app.state.settings
    current = status_for(db, settings)
    if current["state"] == "ready":
        current = portfolio_note(db, settings, payload.get("discrepancies") or [])
    return _with_local_model(payload, current)


@router.get("/files")
def get_files(db: Session = Depends(get_db)) -> dict:
    return files(db, current_organisation_id())


@router.get("/activity")
def get_activity(
    request: Request,
    kind: str | None = None,
    source: str | None = None,
    live_limit: int = 100,
    live_offset: int = 0,
    db: Session = Depends(get_db),
) -> dict:
    if live_limit < 1 or live_limit > 200:
        raise AppError(422, "Live activity page size must be between 1 and 200.")
    if live_offset < 0:
        raise AppError(422, "Live activity offset cannot be negative.")
    payload = activity(db, current_organisation_id(), kind, source)
    payload["live"] = live_activity(
        db,
        request.app.state.settings.database_path,
        LIVE_ORG_ID,
        limit=live_limit,
        offset=live_offset,
    )
    return payload


@router.get("/integrations")
def get_integrations(db: Session = Depends(get_db)) -> dict:
    return integrations(db, current_organisation_id())


@router.get("/system-status")
def get_system_status(request: Request, db: Session = Depends(get_db)) -> dict:
    return system_status(db, current_organisation_id(), request.app.state.settings.database_path)


@router.get("/real-feed")
def get_real_feed(request: Request) -> dict:
    return real_feed_status(request.app.state.settings.database_path)


@router.get("/live/recommendations")
def get_live_recommendations(request: Request, db: Session = Depends(get_db)) -> dict:
    return live_recommendations(db, request.app.state.settings.database_path, LIVE_ORG_ID)


@router.post("/hubspot/refresh")
def post_hubspot_refresh(request: Request, db: Session = Depends(get_db)) -> dict:
    return refresh_hubspot(db, request.app.state.settings.database_path, LIVE_ORG_ID)


@router.post("/integrations/{key}/refresh")
def post_refresh(key: str, db: Session = Depends(get_db)) -> dict:
    org_id = current_organisation_id()
    integration = queries.get_integration(db, org_id, key)
    if integration is None:
        raise AppError(404, "Unknown integration.")
    actor_id, actor = current_actor(db)
    job = manual_refresh(db, integration, actor=actor, actor_user_id=actor_id)
    return {
        "demo": True,
        "integration": integration_payload(integration, db, org_id),
        "job": job_payload(job, integration),
    }


@router.get("/settings")
def get_settings(request: Request, db: Session = Depends(get_db)) -> dict:
    return _settings(request, db)


@router.get("/ai/status")
def get_ai_status(request: Request, db: Session = Depends(get_db)) -> dict:
    return status_for(db, request.app.state.settings)


@router.patch("/settings")
def patch_settings(body: SettingsPatch, request: Request, db: Session = Depends(get_db)) -> dict:
    org_id = current_organisation_id()
    actor_id, actor = current_actor(db)
    settings = request.app.state.settings
    if body.poll_interval_minutes is not None:
        save_poll_interval(db, org_id, body.poll_interval_minutes)
        record(
            db,
            organisation_id=org_id,
            actor=actor,
            actor_user_id=actor_id,
            action="update",
            entity_type="setting",
            entity_id="poll_interval_minutes",
            detail=(
                f"Poll interval stored as {body.poll_interval_minutes} minutes. "
                "Polling is not running."
            ),
        )
    if body.model is not None:
        chosen = save_model(db, org_id, settings, body.model)
        record(
            db,
            organisation_id=org_id,
            actor=actor,
            actor_user_id=actor_id,
            action="update",
            entity_type="setting",
            entity_id="ai_model",
            detail=f"Local model set to {chosen or 'none'}. No model was downloaded.",
        )
    if body.hubspot_token is not None:
        token = body.hubspot_token.strip()
        if token:
            protect_data_files(settings.database_path)
            gate = storage_gate(db, settings.database_path)
            if not gate["token_save_allowed"]:
                raise AppError(409, " ".join(gate["reasons"]) or "The HubSpot token was not saved.")
            try:
                save_secret(HUBSPOT_TOKEN, token)
            except CredentialStoreError as exc:
                raise AppError(409, exc.message) from exc
            detail = f"HubSpot token stored in the {gate['credential_backend']} credential store."
        else:
            delete_secret(HUBSPOT_TOKEN)
            detail = f"HubSpot token removed from the {storage_gate(db, settings.database_path)['credential_backend']} credential store."
        record(
            db,
            organisation_id=org_id,
            actor=actor,
            actor_user_id=actor_id,
            action="update",
            entity_type="credential",
            entity_id="hubspot_private_app_token",
            detail=detail,
        )
    return _settings(request, db)


@router.post("/demo/reset")
def post_reset(db: Session = Depends(get_db)) -> dict:
    org_id = current_organisation_id()
    actor_id, actor = current_actor(db)
    reset_demo(db)
    record(
        db,
        organisation_id=org_id,
        actor=actor,
        actor_user_id=actor_id,
        action="reset",
        entity_type="organisation",
        entity_id=org_id,
        detail="Fictional demo portfolio reset. No live data was touched.",
    )
    return {"demo": True, "reset": True}


def _present_commitment(db: Session, commitment: Commitment) -> dict:
    customer = queries.get_customer(db, commitment.organisation_id, commitment.customer_id)
    opportunity = None
    if commitment.opportunity_id:
        from watson.db.models import Opportunity

        opportunity = db.get(Opportunity, commitment.opportunity_id)
    if customer is None:
        raise AppError(404, "Commitment not found.")
    return commitment_dict(commitment, customer, opportunity)


def _present_approval(db: Session, approval: Approval) -> dict:
    customer = None
    opportunity = None
    if approval.customer_id:
        customer = queries.get_customer(db, approval.organisation_id, approval.customer_id)
    if approval.opportunity_id:
        from watson.db.models import Opportunity

        opportunity = db.get(Opportunity, approval.opportunity_id)
    return approval_dict(approval, customer, opportunity)


def _commitment(db: Session, commitment_id: str) -> Commitment:
    commitment = db.get(Commitment, commitment_id)
    if commitment is None or commitment.organisation_id != current_organisation_id():
        raise AppError(404, "Commitment not found.")
    return commitment


def _approval(db: Session, approval_id: str) -> Approval:
    approval = db.get(Approval, approval_id)
    if approval is None or approval.organisation_id != current_organisation_id():
        raise AppError(404, "Approval not found.")
    return approval


def _settings(request: Request, db: Session) -> dict:
    org_id = current_organisation_id()
    payload = settings_payload(db, org_id, _database_name(db))
    settings = request.app.state.settings
    chosen = selected_model(db, settings)
    payload["ollama_model"] = chosen
    payload["ai_model"] = chosen
    payload["ai_provider"] = settings.ai_provider
    payload["ai_deployment"] = settings.ai_deployment
    status = system_status(db, org_id, request.app.state.settings.database_path)
    payload["hubspot_token_stored"] = status["hubspot_token_stored"]
    payload["hubspot_connected"] = status["hubspot_connected"]
    payload["encryption_result"] = status["encryption"]["result"]
    payload["encryption"] = status["encryption"]["message"]
    payload["credential_backend"] = status["credential_backend"]
    payload["live_integrations"] = status["live_integrations"]
    payload["token_save_allowed"] = status["live_gate"]["token_save_allowed"]
    payload["token_save_reasons"] = status["live_gate"]["reasons"]
    payload["file_protection"] = status["file_protection"]
    payload["cloud_sync"] = status["cloud_sync"]
    payload["live_context_visible"] = status["live_context_visible"]
    return _with_local_model(payload, status_for(db, settings))


def _with_local_model(payload: dict, status: dict) -> dict:
    payload["local_model"] = status
    note = _local_note(status)
    if note and "disclaimer" in payload and note not in payload["disclaimer"]:
        text = payload["disclaimer"]
        if status["state"] != "not_running" and "No AI model is running." in text:
            text = text.replace("No AI model is running.", note)
        else:
            text = f"{text} {note}"
        payload["disclaimer"] = text.strip()
    return payload


def _local_note(status: dict) -> str:
    state = status.get("state")
    if state == "not_running":
        return "No local model is running. The dashboard still works, and no model was downloaded."
    if state == "choose":
        return "Choose an installed local model in Settings. Nothing will be downloaded."
    if state in {"ready", "result"} and status.get("model"):
        return f"Using the local model {status['model']}. Nothing left this machine."
    if state in {"model_missing", "refused", "error", "timeout", "busy", "invalid"}:
        return str(status.get("message") or "")
    return ""


def _database_name(db: Session) -> str:
    bind = db.get_bind()
    name = bind.url.database or "command.db"
    return name.rsplit("/", 1)[-1]
