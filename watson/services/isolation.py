"""Write isolation between Helios, synthetic, live, and test stores.

A row may be written only to the organisation, data origin, and source that
belong to its environment. Synthetic writes stay on org_synthetic. Live HubSpot
writes stay on org_live. Helios writes stay on org_helios. Automated tests use
temporary databases and must not open the deployment store.
"""

from __future__ import annotations

from pathlib import Path

from watson.tenant import (
    DEMO_DATA_ORIGIN,
    DEMO_ORG_ID,
    LIVE_DATA_ORIGIN,
    LIVE_EXCEL_SOURCE,
    LIVE_HUBSPOT_SOURCE,
    LIVE_ORG_ID,
    SYNTHETIC_DATA_ORIGIN,
    SYNTHETIC_EXCEL_SOURCE,
    SYNTHETIC_HUBSPOT_SOURCE,
    SYNTHETIC_ORG_ID,
)

HELIOS_SOURCES = frozenset({"hubspot", "excel_graph", "outlook", "gong", "excel", "calendly", "manual"})
LIVE_SOURCES = frozenset({LIVE_HUBSPOT_SOURCE, LIVE_EXCEL_SOURCE})
SYNTHETIC_SOURCES = frozenset({SYNTHETIC_HUBSPOT_SOURCE, SYNTHETIC_EXCEL_SOURCE})
KNOWN_ORGS = frozenset({DEMO_ORG_ID, LIVE_ORG_ID, SYNTHETIC_ORG_ID})
ORIGIN_BY_ORG = {
    DEMO_ORG_ID: DEMO_DATA_ORIGIN,
    LIVE_ORG_ID: LIVE_DATA_ORIGIN,
    SYNTHETIC_ORG_ID: SYNTHETIC_DATA_ORIGIN,
}
SOURCES_BY_ORG = {
    DEMO_ORG_ID: HELIOS_SOURCES,
    LIVE_ORG_ID: LIVE_SOURCES,
    SYNTHETIC_ORG_ID: SYNTHETIC_SOURCES,
}


class IsolationError(Exception):
    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


def origin_for(organisation_id: str) -> str:
    _require_known_org(organisation_id)
    return ORIGIN_BY_ORG[organisation_id]


def assert_known_organisation(organisation_id: str) -> None:
    _require_known_org(organisation_id)


def assert_data_origin(organisation_id: str, data_origin: str | None) -> None:
    _require_known_org(organisation_id)
    if data_origin is None:
        return
    expected = ORIGIN_BY_ORG[organisation_id]
    if data_origin != expected:
        raise IsolationError(
            f"data_origin={data_origin} cannot be written to {organisation_id}. "
            f"That organisation accepts data_origin={expected} only."
        )
    if organisation_id != SYNTHETIC_ORG_ID and data_origin == SYNTHETIC_DATA_ORIGIN:
        raise IsolationError("Synthetic rows cannot be written outside org_synthetic.")
    if organisation_id == SYNTHETIC_ORG_ID and data_origin != SYNTHETIC_DATA_ORIGIN:
        raise IsolationError("org_synthetic accepts data_origin=synthetic only.")


def assert_context_write(
    organisation_id: str,
    source_system: str,
    data_origin: str | None = None,
) -> None:
    _require_known_org(organisation_id)
    assert_data_origin(organisation_id, data_origin if data_origin is not None else origin_for(organisation_id))
    allowed = SOURCES_BY_ORG[organisation_id]
    if source_system not in allowed:
        raise IsolationError(
            f"Source {source_system} cannot write into {organisation_id}. "
            f"Allowed sources: {', '.join(sorted(allowed))}."
        )
    if organisation_id != SYNTHETIC_ORG_ID and source_system in SYNTHETIC_SOURCES:
        raise IsolationError("Synthetic sources cannot write outside org_synthetic.")
    if organisation_id == SYNTHETIC_ORG_ID and source_system not in SYNTHETIC_SOURCES:
        raise IsolationError("org_synthetic accepts synthetic_hubspot and synthetic_excel only.")
    if organisation_id == LIVE_ORG_ID and source_system in SYNTHETIC_SOURCES:
        raise IsolationError("Synthetic sources cannot write into org_live.")
    if organisation_id == DEMO_ORG_ID and source_system in SYNTHETIC_SOURCES:
        raise IsolationError("Synthetic sources cannot write into org_helios.")


def assert_helios_write(organisation_id: str, data_origin: str | None = DEMO_DATA_ORIGIN) -> None:
    if organisation_id != DEMO_ORG_ID:
        raise IsolationError("Helios writes stay on org_helios.")
    assert_data_origin(organisation_id, data_origin)


def assert_live_write(
    organisation_id: str,
    source_system: str = LIVE_HUBSPOT_SOURCE,
    data_origin: str | None = LIVE_DATA_ORIGIN,
) -> None:
    if organisation_id != LIVE_ORG_ID:
        raise IsolationError("Live HubSpot writes stay on org_live.")
    assert_context_write(organisation_id, source_system, data_origin)


def assert_synthetic_write(
    organisation_id: str,
    source_system: str | None = None,
    data_origin: str | None = SYNTHETIC_DATA_ORIGIN,
) -> None:
    if organisation_id != SYNTHETIC_ORG_ID:
        raise IsolationError("Synthetic writes stay on org_synthetic.")
    assert_data_origin(organisation_id, data_origin)
    if source_system is not None:
        assert_context_write(organisation_id, source_system, data_origin)


def assert_timeline_write(organisation_id: str, data_origin: str | None = SYNTHETIC_DATA_ORIGIN) -> None:
    if organisation_id != SYNTHETIC_ORG_ID:
        raise IsolationError("The synthetic timeline can write only to org_synthetic.")
    assert_data_origin(organisation_id, data_origin)


def assert_live_foundation(organisation_id: str) -> None:
    if organisation_id == SYNTHETIC_ORG_ID:
        raise IsolationError("Live HubSpot and Excel Graph sources cannot be registered on org_synthetic.")
    if organisation_id not in {DEMO_ORG_ID, LIVE_ORG_ID}:
        raise IsolationError(f"Live foundation sources cannot be registered on {organisation_id}.")


def assert_temporary_test_database(database_path: Path, deployment_database: Path) -> None:
    test_path = database_path.resolve()
    live_path = deployment_database.resolve()
    if test_path == live_path:
        raise IsolationError("Automated tests cannot write into the deployment database.")
    if test_path.parent == live_path.parent and test_path.name == live_path.name:
        raise IsolationError("Automated tests cannot write into the deployment database.")


def _require_known_org(organisation_id: str) -> None:
    if organisation_id not in KNOWN_ORGS:
        raise IsolationError(
            f"Unknown organisation {organisation_id}. "
            "Helios, synthetic, and live writes stay on their own organisations."
        )
