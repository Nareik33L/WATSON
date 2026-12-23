"""Local read-only HubSpot stand-in.

This is not a live HubSpot portal. It answers GET calls on loopback so
Phase 2 ingest can be tested without a private app token. Paging cursors
are opaque tokens, not numeric offsets.
"""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

OBJECT_KINDS = (
    "deals",
    "companies",
    "contacts",
    "notes",
    "emails",
    "calls",
    "meetings",
    "tasks",
)


class StandInState:
    def __init__(self) -> None:
        self.token = "standin-read-only-token"
        self.objects: dict[str, list[dict]] = {kind: [] for kind in OBJECT_KINDS}
        self.forbidden: set[str] = set()
        self.methods: list[str] = []
        self.refuse_token = False
        self.page_failures: dict[tuple[str, int], int] = {}
        self.page_status: dict[tuple[str, int], int] = {}
        self.page_requests: list[tuple[str, int]] = []
        self.cursors: dict[str, tuple[str, int]] = {}
        self.cursor_seq = 0
        self.omit_list_associations = False
        self.truncate_associations = False
        self.malformed_list_associations = False
        self.malformed_paths: set[str] = set()
        self.owners = [
            {"id": "own-1", "email": "alex@example.test", "firstName": "Alex", "lastName": "Hart", "archived": False}
        ]
        self.pipelines = [
            {
                "id": "default",
                "label": "Sales Pipeline",
                "stages": [
                    {"id": "qualified", "label": "Qualified"},
                    {"id": "proposal", "label": "Proposal"},
                    {"id": "negotiation", "label": "Negotiation"},
                ],
            }
        ]
        self.on_page = None

    def seed_small(self) -> None:
        self.objects["companies"] = [
            _row("co-1", {"name": "Northwind Fabrication", "hs_lastmodifieddate": "2026-12-20T10:00:00.000Z"})
        ]
        self.objects["contacts"] = [
            _row(
                "ct-1",
                {
                    "firstname": "Priya",
                    "lastname": "Shah",
                    "hs_lastmodifieddate": "2026-12-20T10:05:00.000Z",
                },
                companies=["co-1"],
            )
        ]
        self.objects["deals"] = [
            _row(
                "deal-1",
                {
                    "dealname": "Plant retrofit",
                    "dealstage": "proposal",
                    "amount": "120000",
                    "deal_currency_code": "GBP",
                    "closedate": "2026-06-30",
                    "pipeline": "default",
                    "hubspot_owner_id": "own-1",
                    "hs_lastmodifieddate": "2026-12-20T11:00:00.000Z",
                    "hs_next_step": "",
                },
                companies=["co-1"],
            )
        ]
        self.objects["emails"] = [
            _row(
                "em-1",
                {
                    "hs_email_subject": "Customer asked for a revised proposal",
                    "hs_timestamp": "2026-12-21T09:00:00.000Z",
                    "hs_lastmodifieddate": "2026-12-21T09:00:00.000Z",
                },
                companies=["co-1"],
                deals=["deal-1"],
            )
        ]
        self.objects["notes"] = [
            _row(
                "nt-1",
                {
                    "hs_note_body": "Internal note after the call",
                    "hs_timestamp": "2026-12-21T10:00:00.000Z",
                    "hs_lastmodifieddate": "2026-12-21T10:00:00.000Z",
                },
                companies=["co-1"],
                deals=["deal-1"],
            )
        ]

    def seed_increasing_deals(self, count: int) -> None:
        """Seed one company and deals with strictly increasing modified times."""
        self.objects["companies"] = [
            _row("co-1", {"name": "Northwind Fabrication", "hs_lastmodifieddate": "2026-12-20T10:00:00.000Z"})
        ]
        self.objects["contacts"] = []
        self.objects["notes"] = []
        self.objects["emails"] = []
        self.objects["calls"] = []
        self.objects["meetings"] = []
        self.objects["tasks"] = []
        deals = []
        for index in range(1, count + 1):
            minute = 10 + index
            hour = 11 + (minute // 60)
            minute = minute % 60
            stamp = f"2026-12-20T{hour:02d}:{minute:02d}:00.000Z"
            deals.append(
                _row(
                    f"deal-{index}",
                    {
                        "dealname": f"Deal {index}",
                        "dealstage": "qualified",
                        "amount": "1000",
                        "deal_currency_code": "GBP",
                        "closedate": "2026-07-01",
                        "pipeline": "default",
                        "hs_lastmodifieddate": stamp,
                        "hs_next_step": "Call",
                    },
                    companies=["co-1"],
                )
            )
        self.objects["deals"] = deals

    def seed_many_notes(self, count: int, start_index: int = 1) -> None:
        notes = list(self.objects.get("notes") or [])
        for index in range(start_index, start_index + count):
            minute = index % 60
            hour = 8 + (index // 60)
            stamp = f"2026-12-22T{hour:02d}:{minute:02d}:00.000Z"
            notes.append(
                _row(
                    f"nt-{index}",
                    {
                        "hs_note_body": f"Internal note {index}",
                        "hs_timestamp": stamp,
                        "hs_lastmodifieddate": stamp,
                    },
                    companies=["co-1"],
                    deals=["deal-1"],
                )
            )
        self.objects["notes"] = notes

    def seed_many_deals(self, count: int) -> None:
        self.objects["deals"] = [
            _row(
                f"deal-{index}",
                {
                    "dealname": f"Deal {index}",
                    "dealstage": "qualified",
                    "amount": "1000",
                    "deal_currency_code": "GBP",
                    "closedate": "2026-07-01",
                    "pipeline": "default",
                    "hs_lastmodifieddate": "2026-12-20T11:00:00.000Z",
                    "hs_next_step": "Call",
                },
                companies=["co-1"],
            )
            for index in range(1, count + 1)
        ]

    def issue_cursor(self, kind: str, start: int) -> str:
        self.cursor_seq += 1
        token = f"hsCur_{kind}_{self.cursor_seq}_Nk9xQ"
        self.cursors[token] = (kind, start)
        return token


def serve_standin(state: StandInState | None = None) -> tuple[ThreadingHTTPServer, StandInState]:
    current = state or StandInState()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            current.methods.append("GET")
            parsed = urlparse(self.path)
            auth = self.headers.get("Authorization", "")
            if current.refuse_token or auth != f"Bearer {current.token}":
                self._send(401, {"message": "This token was refused."})
                return
            if parsed.path in current.malformed_paths:
                self._send_raw(200, b"not-json")
                return
            if parsed.path == "/crm/v3/owners" or parsed.path.startswith("/crm/v3/owners/"):
                if "owners" in current.forbidden:
                    self._send(403, {"message": "This scope is not granted."})
                    return
                self._send(200, {"results": list(current.owners)})
                return
            if parsed.path.startswith("/crm/v3/pipelines/"):
                if "pipelines" in current.forbidden:
                    self._send(403, {"message": "This scope is not granted."})
                    return
                self._send(200, {"results": list(current.pipelines)})
                return
            association = _association_path(parsed.path)
            if association is not None:
                from_kind, object_id, to_kind = association
                row = _find(current, from_kind, object_id)
                if row is None:
                    self._send(404, {"message": "Not found."})
                    return
                results = []
                for item in _association_ids(row, to_kind):
                    results.append({"toObjectId": item, "associationTypes": [{"category": "HUBSPOT_DEFINED", "typeId": 1}]})
                self._send(200, {"results": results})
                return
            kind = _kind(parsed.path)
            if kind is None:
                self._send(404, {"message": "Not found."})
                return
            if kind in current.forbidden:
                self._send(403, {"message": "This scope is not granted."})
                return
            query = parse_qs(parsed.query)
            limit = int((query.get("limit") or ["100"])[0])
            after = (query.get("after") or [""])[0]
            rows = current.objects.get(kind, [])
            if after:
                mapped = current.cursors.get(after)
                if mapped is None or mapped[0] != kind:
                    self._send(400, {"message": "The paging cursor was not recognised."})
                    return
                start = mapped[1]
            else:
                start = 0
            current.page_requests.append((kind, start))
            remaining = current.page_failures.get((kind, start), 0)
            if remaining > 0:
                current.page_failures[(kind, start)] = remaining - 1
                status = current.page_status.get((kind, start), 500)
                self._send(status, {"message": "Temporary stand-in page failure."})
                return
            if callable(current.on_page):
                current.on_page(kind, start, current)
                rows = current.objects.get(kind, [])
            page = [_present(row, current) for row in rows[start : start + limit]]
            nxt = start + limit
            payload = {"results": page}
            if nxt < len(rows):
                payload["paging"] = {"next": {"after": current.issue_cursor(kind, nxt)}}
            self._send(200, payload)

        def do_POST(self):
            current.methods.append("POST")
            self._send(405, {"message": "The stand-in is read-only."})

        def do_PATCH(self):
            current.methods.append("PATCH")
            self._send(405, {"message": "The stand-in is read-only."})

        def do_DELETE(self):
            current.methods.append("DELETE")
            self._send(405, {"message": "The stand-in is read-only."})

        def log_message(self, fmt, *args):
            return

        def _send(self, status: int, payload: dict) -> None:
            self._send_raw(status, json.dumps(payload).encode("utf-8"))

        def _send_raw(self, status: int, raw: bytes) -> None:
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    return server, current


def _kind(path: str) -> str | None:
    prefix = "/crm/v3/objects/"
    if not path.startswith(prefix):
        return None
    kind = path[len(prefix) :].strip("/")
    if kind in OBJECT_KINDS:
        return kind
    return None


def _association_path(path: str) -> tuple[str, str, str] | None:
    prefix = "/crm/v4/objects/"
    if not path.startswith(prefix):
        return None
    parts = path[len(prefix) :].strip("/").split("/")
    if len(parts) == 4 and parts[2] == "associations" and parts[0] in OBJECT_KINDS and parts[3] in OBJECT_KINDS:
        return parts[0], parts[1], parts[3]
    return None


def _find(state: StandInState, kind: str, object_id: str) -> dict | None:
    for row in state.objects.get(kind, []):
        if str(row.get("id")) == str(object_id):
            return row
    return None


def _association_ids(row: dict, kind: str) -> list[str]:
    associations = row.get("associations") or {}
    group = associations.get(kind) or {}
    results = group.get("results") if isinstance(group, dict) else None
    ids = []
    if isinstance(results, list):
        for item in results:
            if isinstance(item, dict):
                value = item.get("id") or item.get("toObjectId")
                if value:
                    ids.append(str(value))
    return ids


def _present(row: dict, state: StandInState) -> dict:
    presented = {
        "id": row.get("id"),
        "properties": dict(row.get("properties") or {}),
        "updatedAt": row.get("updatedAt"),
    }
    if state.omit_list_associations:
        return presented
    if state.malformed_list_associations:
        presented["associations"] = "unexpected"
        return presented
    associations = row.get("associations")
    if not isinstance(associations, dict):
        presented["associations"] = associations
        return presented
    shaped = {}
    for kind, group in associations.items():
        if not isinstance(group, dict):
            shaped[kind] = group
            continue
        results = []
        source = group.get("results")
        if isinstance(source, list):
            for item in source:
                if isinstance(item, dict):
                    assoc_id = str(item.get("id") or item.get("toObjectId") or "")
                    if assoc_id:
                        results.append({"id": assoc_id, "type": f"{kind[:-1]}_to_{kind}"})
        payload = {"results": results[:1] if state.truncate_associations and results else results}
        if (state.truncate_associations and len(results) > 1) or group.get("paging"):
            payload["paging"] = group.get("paging") or {"next": {"after": "assoc-more"}}
        shaped[kind] = payload
    presented["associations"] = shaped
    return presented


def _row(object_id: str, properties: dict, companies: list[str] | None = None, deals: list[str] | None = None) -> dict:
    associations = {}
    if companies:
        associations["companies"] = {"results": [{"id": item} for item in companies]}
    if deals:
        associations["deals"] = {"results": [{"id": item} for item in deals]}
    return {"id": object_id, "properties": properties, "associations": associations, "updatedAt": properties.get("hs_lastmodifieddate")}
