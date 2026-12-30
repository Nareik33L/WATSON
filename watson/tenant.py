"""Phase 1 workspace.

There is one demo organisation. Later phases can resolve the organisation from
the signed-in user without reshaping the tables, which all carry organisation_id.
"""

DEMO_ORG_ID = "org_helios"
LIVE_ORG_ID = "org_live"
SYNTHETIC_ORG_ID = "org_synthetic"
DEMO_USER_ID = "usr_alex"

DEMO_DATA_ORIGIN = "demo"
LIVE_DATA_ORIGIN = "live"
SYNTHETIC_DATA_ORIGIN = "synthetic"

SYNTHETIC_HUBSPOT_SOURCE = "synthetic_hubspot"
SYNTHETIC_EXCEL_SOURCE = "synthetic_excel"
LIVE_HUBSPOT_SOURCE = "hubspot"
LIVE_EXCEL_SOURCE = "excel_graph"


def current_organisation_id() -> str:
    return DEMO_ORG_ID


def live_organisation_id() -> str:
    return LIVE_ORG_ID


def synthetic_organisation_id() -> str:
    return SYNTHETIC_ORG_ID
