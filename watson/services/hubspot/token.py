"""The private app token stays in the local settings table."""

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from watson.dal.queries import get_setting
from watson.db.models import Setting
from watson.services.audit import new_id

TOKEN_KEY = "hubspot_private_app_token"
_TOKEN = re.compile(r"^[A-Za-z0-9_-]{20,220}$")


def get_token(session: Session, organisation_id: str) -> str:
    return get_setting(session, organisation_id, TOKEN_KEY, "").strip()


def save_token(session: Session, organisation_id: str, token: str) -> bool:
    cleaned = token.strip()
    if cleaned and not _TOKEN.match(cleaned):
        from watson.errors import AppError

        raise AppError(422, "Enter the private app token from HubSpot. It stays on this machine.")
    row = session.scalars(
        select(Setting).where(Setting.organisation_id == organisation_id, Setting.key == TOKEN_KEY)
    ).first()
    if not cleaned:
        if row is not None:
            session.delete(row)
        return False
    if row is None:
        session.add(
            Setting(
                id=new_id("set"),
                organisation_id=organisation_id,
                key=TOKEN_KEY,
                value=cleaned,
            )
        )
    else:
        row.value = cleaned
    session.flush()
    return True
