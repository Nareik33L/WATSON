"""Phase 1 workspace.

There is one demo organisation. Later phases can resolve the organisation from
the signed-in user without reshaping the tables, which all carry organisation_id.
"""

DEMO_ORG_ID = "org_helios"
LIVE_ORG_ID = "org_live"
DEMO_USER_ID = "usr_alex"


def current_organisation_id() -> str:
    return DEMO_ORG_ID


def live_organisation_id() -> str:
    return LIVE_ORG_ID
