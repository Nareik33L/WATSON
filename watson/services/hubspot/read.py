"""Read the local HubSpot snapshot. This does not call HubSpot or a model."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from watson.db.models import (
    HubSpotAssociation,
    HubSpotCompany,
    HubSpotContact,
    HubSpotDeal,
    HubSpotOwner,
    HubSpotStage,
)
from watson.services.hubspot.importing import counts
from watson.services.hubspot.token import get_token


def connection(session: Session, organisation_id: str) -> dict:
    saved = bool(get_token(session, organisation_id))
    tally = counts(session, organisation_id)
    loaded = tally["deals"] + tally["companies"] + tally["contacts"]
    if not saved:
        message = "HubSpot is not connected."
    elif loaded == 0:
        message = (
            "A HubSpot token is saved on this machine. Refresh to fetch live records. "
            "Nothing is written back."
        )
    else:
        message = (
            "HubSpot records are on this machine and kept separate from the demo portfolio. "
            "Nothing is written back."
        )
    return {"connected": saved, "message": message, "counts": tally, "data_origin": "hubspot" if loaded else "none"}


def portfolio(session: Session, organisation_id: str) -> dict:
    current = connection(session, organisation_id)
    companies = {
        row.external_id: row
        for row in session.scalars(
            select(HubSpotCompany).where(HubSpotCompany.organisation_id == organisation_id).order_by(HubSpotCompany.name)
        )
    }
    contacts = {
        row.external_id: row
        for row in session.scalars(
            select(HubSpotContact).where(HubSpotContact.organisation_id == organisation_id).order_by(HubSpotContact.name)
        )
    }
    links = list(
        session.scalars(select(HubSpotAssociation).where(HubSpotAssociation.organisation_id == organisation_id))
    )
    deal_companies: dict[str, list[str]] = {}
    deal_contacts: dict[str, list[str]] = {}
    contact_companies: dict[str, list[str]] = {}
    for link in links:
        if link.from_kind == "deal" and link.to_kind == "company":
            name = companies[link.to_external_id].name if link.to_external_id in companies else link.to_external_id
            deal_companies.setdefault(link.from_external_id, []).append(name)
        elif link.from_kind == "deal" and link.to_kind == "contact":
            name = contacts[link.to_external_id].name if link.to_external_id in contacts else link.to_external_id
            deal_contacts.setdefault(link.from_external_id, []).append(name)
        elif link.from_kind == "contact" and link.to_kind == "company":
            name = companies[link.to_external_id].name if link.to_external_id in companies else link.to_external_id
            contact_companies.setdefault(link.from_external_id, []).append(name)
        elif link.from_kind == "company" and link.to_kind == "contact":
            company = companies.get(link.from_external_id)
            if company is not None:
                contact_companies.setdefault(link.to_external_id, []).append(company.name)
    deals = session.scalars(
        select(HubSpotDeal).where(HubSpotDeal.organisation_id == organisation_id).order_by(HubSpotDeal.name)
    ).all()
    stages = session.scalars(
        select(HubSpotStage)
        .where(HubSpotStage.organisation_id == organisation_id)
        .order_by(HubSpotStage.pipeline, HubSpotStage.display_order, HubSpotStage.label)
    ).all()
    owners = session.scalars(
        select(HubSpotOwner).where(HubSpotOwner.organisation_id == organisation_id).order_by(HubSpotOwner.name)
    ).all()
    current.update(
        {
            "demo": False,
            "separate_from_demo": True,
            "companies": [
                {
                    "id": row.id,
                    "name": row.name,
                    "domain": row.domain,
                    "industry": row.industry,
                    "owner_name": row.owner_name,
                    "data_origin": "hubspot",
                }
                for row in companies.values()
            ],
            "contacts": [
                {
                    "id": row.id,
                    "name": row.name,
                    "email": row.email,
                    "phone": row.phone,
                    "title": row.title,
                    "company_name": row.company_name,
                    "companies": sorted(set(contact_companies.get(row.external_id, []))),
                    "owner_name": row.owner_name,
                    "data_origin": "hubspot",
                }
                for row in contacts.values()
            ],
            "deals": [
                {
                    "id": row.id,
                    "name": row.name,
                    "stage": row.stage,
                    "pipeline": row.pipeline,
                    "amount": row.amount,
                    "currency": row.currency,
                    "close_date": row.close_date,
                    "forecast_category": row.forecast_category,
                    "owner_name": row.owner_name,
                    "probability": row.probability,
                    "companies": sorted(set(deal_companies.get(row.external_id, []))),
                    "contacts": sorted(set(deal_contacts.get(row.external_id, []))),
                    "data_origin": "hubspot",
                }
                for row in deals
            ],
            "stages": [
                {
                    "id": row.id,
                    "pipeline": row.pipeline,
                    "label": row.label,
                    "probability": row.probability,
                    "data_origin": "hubspot",
                }
                for row in stages
            ],
            "owners": [
                {"id": row.id, "name": row.name, "email": row.email, "data_origin": "hubspot"}
                for row in owners
            ],
        }
    )
    current["companies"].sort(key=lambda item: item["name"].lower())
    current["contacts"].sort(key=lambda item: item["name"].lower())
    return current
