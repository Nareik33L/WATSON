"""Turn a HubSpot CRM payload into local snapshot rows.

The previous snapshot for this workspace is replaced only after the read
succeeds. Demo rows are not in these tables.
"""

import hashlib
import re
from datetime import datetime

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from watson.db.models import (
    HubSpotAssociation,
    HubSpotCompany,
    HubSpotContact,
    HubSpotDeal,
    HubSpotOwner,
    HubSpotStage,
)
from watson.services.hubspot.client import HubSpotClient, HubSpotError

_ID = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
_FORECAST = {
    "OMIT": "Omit",
    "PIPELINE": "Pipeline",
    "BEST_CASE": "Best case",
    "COMMIT": "Commit",
    "CLOSED": "Closed",
}
_COMPANY_PROPS = "name,domain,industry,hubspot_owner_id"
_CONTACT_PROPS = "firstname,lastname,email,phone,jobtitle,company,hubspot_owner_id"
_DEAL_PROPS = "dealname,amount,dealstage,closedate,pipeline,hubspot_owner_id,hs_forecast_category,deal_currency_code,hs_deal_stage_probability"


def fetch(client: HubSpotClient) -> dict:
    owners, owners_cut = client.collect("/crm/v3/owners")
    pipelines = client.get_json("/crm/v3/pipelines/deals")
    companies, companies_cut = client.collect(
        "/crm/v3/objects/companies",
        {"properties": _COMPANY_PROPS, "associations": "contacts"},
    )
    contacts, contacts_cut = client.collect(
        "/crm/v3/objects/contacts",
        {"properties": _CONTACT_PROPS, "associations": "companies"},
    )
    deals, deals_cut = client.collect(
        "/crm/v3/objects/deals",
        {"properties": _DEAL_PROPS, "associations": "companies,contacts"},
    )
    return {
        "owners": owners,
        "pipelines": pipelines.get("results") if isinstance(pipelines.get("results"), list) else [],
        "companies": companies,
        "contacts": contacts,
        "deals": deals,
        "truncated": any((owners_cut, companies_cut, contacts_cut, deals_cut)),
    }


def replace_snapshot(session: Session, organisation_id: str, payload: dict) -> dict:
    owners = _owners(organisation_id, payload.get("owners") or [])
    owner_names = {row.external_id: row.name for row in owners}
    stages = _stages(organisation_id, payload.get("pipelines") or [])
    stage_names = {(row.pipeline_id, row.external_id): row.label for row in stages}
    pipeline_names = {row.pipeline_id: row.pipeline for row in stages}
    companies = _companies(organisation_id, payload.get("companies") or [], owner_names)
    contacts = _contacts(organisation_id, payload.get("contacts") or [], owner_names)
    deals = _deals(organisation_id, payload.get("deals") or [], owner_names, stage_names, pipeline_names)
    links = _links(organisation_id, payload.get("companies") or [], payload.get("contacts") or [], payload.get("deals") or [])
    for model in (HubSpotAssociation, HubSpotDeal, HubSpotContact, HubSpotCompany, HubSpotStage, HubSpotOwner):
        session.execute(delete(model).where(model.organisation_id == organisation_id))
    session.add_all([*owners, *stages, *companies, *contacts, *deals, *links])
    session.flush()
    return {
        "owners": len(owners),
        "stages": len(stages),
        "companies": len(companies),
        "contacts": len(contacts),
        "deals": len(deals),
        "associations": len(links),
        "truncated": bool(payload.get("truncated")),
    }


def counts(session: Session, organisation_id: str) -> dict:
    return {
        "owners": _count(session, HubSpotOwner, organisation_id),
        "stages": _count(session, HubSpotStage, organisation_id),
        "companies": _count(session, HubSpotCompany, organisation_id),
        "contacts": _count(session, HubSpotContact, organisation_id),
        "deals": _count(session, HubSpotDeal, organisation_id),
        "associations": _count(session, HubSpotAssociation, organisation_id),
    }


def pull(session: Session, organisation_id: str, token: str, base_url: str) -> dict:
    try:
        client = HubSpotClient(token, base_url)
        payload = fetch(client)
    except HubSpotError:
        raise
    return replace_snapshot(session, organisation_id, payload)


def _count(session: Session, model, organisation_id: str) -> int:
    rows = session.scalars(select(model).where(model.organisation_id == organisation_id)).all()
    return len(rows)


def _external(value) -> str:
    text = "" if value is None else str(value).strip()
    if not _ID.match(text):
        return ""
    return text


def _text(properties: dict, key: str) -> str:
    value = properties.get(key)
    if value is None:
        return ""
    return " ".join(str(value).split())


def _owners(organisation_id: str, rows: list) -> list[HubSpotOwner]:
    saved = []
    seen = set()
    for row in rows:
        if not isinstance(row, dict):
            continue
        external = _external(row.get("id"))
        if not external or external in seen:
            continue
        seen.add(external)
        first = str(row.get("firstName") or "").strip()
        last = str(row.get("lastName") or "").strip()
        name = " ".join(part for part in (first, last) if part) or str(row.get("email") or "").strip() or f"Owner {external}"
        saved.append(
            HubSpotOwner(
                id=_local("hso", external),
                organisation_id=organisation_id,
                external_id=external,
                name=name[:200],
                email=str(row.get("email") or "")[:200],
                data_origin="hubspot",
            )
        )
    return saved


def _stages(organisation_id: str, pipelines: list) -> list[HubSpotStage]:
    saved = []
    seen = set()
    for pipeline in pipelines:
        if not isinstance(pipeline, dict):
            continue
        pipeline_id = _external(pipeline.get("id")) or "default"
        pipeline_label = str(pipeline.get("label") or pipeline_id)[:200]
        for stage in pipeline.get("stages") or []:
            if not isinstance(stage, dict):
                continue
            external = _external(stage.get("id"))
            if not external or (pipeline_id, external) in seen:
                continue
            seen.add((pipeline_id, external))
            meta = stage.get("metadata") if isinstance(stage.get("metadata"), dict) else {}
            saved.append(
                HubSpotStage(
                    id=_local("hss", f"{pipeline_id}_{external}"),
                    organisation_id=organisation_id,
                    pipeline_id=pipeline_id,
                    pipeline=pipeline_label,
                    external_id=external,
                    label=str(stage.get("label") or external)[:200],
                    display_order=_int(stage.get("displayOrder")),
                    probability=_percent(str(meta.get("probability") or "")),
                    data_origin="hubspot",
                )
            )
    return saved


def _companies(organisation_id: str, rows: list, owner_names: dict[str, str]) -> list[HubSpotCompany]:
    saved = []
    seen = set()
    for row in rows:
        props = _props(row)
        external = _external((row or {}).get("id") if isinstance(row, dict) else "")
        if not external or external in seen or props is None:
            continue
        seen.add(external)
        owner = _external(props.get("hubspot_owner_id"))
        saved.append(
            HubSpotCompany(
                id=_local("hsc", external),
                organisation_id=organisation_id,
                external_id=external,
                name=(_text(props, "name") or "Unnamed company")[:200],
                domain=_text(props, "domain")[:200],
                industry=_text(props, "industry")[:120],
                owner_external_id=owner,
                owner_name=owner_names.get(owner, "")[:200],
                data_origin="hubspot",
            )
        )
    return saved


def _contacts(organisation_id: str, rows: list, owner_names: dict[str, str]) -> list[HubSpotContact]:
    saved = []
    seen = set()
    for row in rows:
        props = _props(row)
        external = _external((row or {}).get("id") if isinstance(row, dict) else "")
        if not external or external in seen or props is None:
            continue
        seen.add(external)
        name = " ".join(part for part in (_text(props, "firstname"), _text(props, "lastname")) if part)
        name = name or _text(props, "email") or "Unnamed contact"
        owner = _external(props.get("hubspot_owner_id"))
        saved.append(
            HubSpotContact(
                id=_local("hsp", external),
                organisation_id=organisation_id,
                external_id=external,
                name=name[:200],
                email=_text(props, "email")[:200],
                phone=_text(props, "phone")[:64],
                title=_text(props, "jobtitle")[:200],
                company_name=_text(props, "company")[:200],
                owner_external_id=owner,
                owner_name=owner_names.get(owner, "")[:200],
                data_origin="hubspot",
            )
        )
    return saved


def _deals(organisation_id, rows, owner_names, stage_names, pipeline_names) -> list[HubSpotDeal]:
    saved = []
    seen = set()
    for row in rows:
        props = _props(row)
        external = _external((row or {}).get("id") if isinstance(row, dict) else "")
        if not external or external in seen or props is None:
            continue
        seen.add(external)
        pipeline_id = _external(props.get("pipeline")) or "default"
        stage_id = _external(props.get("dealstage"))
        owner = _external(props.get("hubspot_owner_id"))
        raw_forecast = _text(props, "hs_forecast_category")
        saved.append(
            HubSpotDeal(
                id=_local("hsd", external),
                organisation_id=organisation_id,
                external_id=external,
                name=(_text(props, "dealname") or "Unnamed deal")[:240],
                stage_id=stage_id,
                stage=stage_names.get((pipeline_id, stage_id), stage_id)[:200],
                pipeline_id=pipeline_id,
                pipeline=pipeline_names.get(pipeline_id, pipeline_id)[:200],
                amount=_text(props, "amount")[:40],
                currency=_text(props, "deal_currency_code")[:8],
                close_date=_date(_text(props, "closedate")),
                forecast_category=(_FORECAST.get(raw_forecast, raw_forecast) or "")[:64],
                owner_external_id=owner,
                owner_name=owner_names.get(owner, "")[:200],
                probability=_percent(_text(props, "hs_deal_stage_probability")),
                data_origin="hubspot",
            )
        )
    return saved


def _links(organisation_id: str, companies: list, contacts: list, deals: list) -> list[HubSpotAssociation]:
    found = set()
    for row in companies:
        _take(found, "company", row, {"contacts": "contact"})
    for row in contacts:
        _take(found, "contact", row, {"companies": "company"})
    for row in deals:
        _take(found, "deal", row, {"companies": "company", "contacts": "contact"})
    saved = []
    for from_kind, from_id, to_kind, to_id in sorted(found):
        saved.append(
            HubSpotAssociation(
                id=_link_id(organisation_id, from_kind, from_id, to_kind, to_id),
                organisation_id=organisation_id,
                from_kind=from_kind,
                from_external_id=from_id,
                to_kind=to_kind,
                to_external_id=to_id,
                data_origin="hubspot",
            )
        )
    return saved


def _take(found: set, kind: str, row, mapping: dict[str, str]) -> None:
    if not isinstance(row, dict):
        return
    external = _external(row.get("id"))
    associations = row.get("associations")
    if not external or not isinstance(associations, dict):
        return
    for key, target_kind in mapping.items():
        bucket = associations.get(key) or {}
        results = bucket.get("results") if isinstance(bucket, dict) else None
        if not isinstance(results, list):
            continue
        for item in results:
            if not isinstance(item, dict):
                continue
            target = _external(item.get("id"))
            if target:
                found.add((kind, external, target_kind, target))


def _props(row) -> dict | None:
    if not isinstance(row, dict):
        return None
    props = row.get("properties")
    return props if isinstance(props, dict) else {}


def _local(prefix: str, external: str) -> str:
    return f"{prefix}_{external}"[:64]


def _link_id(organisation_id: str, from_kind: str, from_id: str, to_kind: str, to_id: str) -> str:
    raw = f"{organisation_id}|{from_kind}|{from_id}|{to_kind}|{to_id}"
    return "hsla_" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:20]


def _int(value) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _percent(value: str) -> str:
    text = value.strip()
    if not text:
        return ""
    try:
        number = float(text)
    except ValueError:
        return text[:16]
    if 0 <= number <= 1:
        return str(round(number * 100))
    return str(round(number))[:16]


def _date(value: str) -> str:
    text = value.strip()
    if not text:
        return ""
    if "T" in text:
        text = text.split("T", 1)[0]
    try:
        return datetime.strptime(text[:10], "%Y-%m-%d").date().isoformat()
    except ValueError:
        return ""
