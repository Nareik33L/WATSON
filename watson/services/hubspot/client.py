"""Read HubSpot CRM records.

Requests are GET only. The token is sent to api.hubapi.com, or to a loopback
stand-in. Redirects are refused so the token cannot follow them.
Adapted from the GET-only client on PR 62. PR 62 is not merged.
"""

from __future__ import annotations

import json
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

_HUBSPOT = "api.hubapi.com"
_LOOPBACK = frozenset({"127.0.0.1", "localhost", "::1"})
_ALLOWED_PREFIXES = (
    "/crm/v3/objects/",
    "/crm/v3/owners",
    "/crm/v3/pipelines/",
    "/crm/v4/objects/",
)
PAGE_LIMIT = 100
MAX_PAGES = 10000
PAGE_RETRIES = 2
_RETRY_STATUSES = {429, 500, 502, 503, 504}


class HubSpotError(Exception):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.message = message
        self.status = status


class _RefuseRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise HubSpotError("HubSpot tried to redirect the request. That was refused, and the token was not forwarded.")


class HubSpotClient:
    def __init__(self, token: str, base_url: str = "https://api.hubapi.com"):
        self._token = token
        self.base_url = base_url.rstrip("/")
        _assert_allowed(self.base_url)
        self._opener = build_opener(_RefuseRedirect)
        self.methods_used: list[str] = []

    def get_json(self, path: str, query: dict | None = None) -> dict:
        if not path.startswith("/") or path.startswith("//") or not path.startswith(_ALLOWED_PREFIXES):
            raise HubSpotError("Only HubSpot CRM reads are allowed.")
        url = self.base_url + path
        if query:
            pairs = {key: value for key, value in query.items() if value}
            if pairs:
                url = f"{url}?{urlencode(pairs)}"
        request = Request(
            url,
            method="GET",
            headers={"Authorization": f"Bearer {self._token}", "Accept": "application/json"},
        )
        self.methods_used.append("GET")
        try:
            with self._opener.open(request, timeout=20) as response:
                raw = response.read()
        except HubSpotError:
            raise
        except HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")
            code = exc.code
            exc.close()
            raise HubSpotError(_http_message(code, detail, self._token), status=code) from None
        except (URLError, TimeoutError, OSError):
            raise HubSpotError("HubSpot could not be reached. Nothing was written back.") from None
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise HubSpotError("HubSpot returned a response that was not JSON. Nothing was written back.") from exc
        if not isinstance(payload, dict):
            raise HubSpotError("HubSpot returned a response this app could not read. Nothing was written back.")
        return payload

    def collect(self, path: str, query: dict | None = None) -> list:
        rows: list = []
        after = ""
        seen: set[str] = set()
        pages = 0
        while True:
            pages += 1
            if pages > MAX_PAGES:
                raise HubSpotError(
                    "HubSpot retrieval stopped at the page bound. Retrieval is incomplete. Nothing was written back."
                )
            params = dict(query or {})
            params["limit"] = str(PAGE_LIMIT)
            if after:
                params["after"] = after
            payload = self._get_page(path, params)
            found = payload.get("results")
            if not isinstance(found, list):
                raise HubSpotError(
                    "HubSpot returned a partial page without a results list. Retrieval is incomplete. Nothing was written back."
                )
            for item in found:
                if not isinstance(item, dict):
                    raise HubSpotError(
                        "HubSpot returned a partial page with a record this app could not read. Retrieval is incomplete. Nothing was written back."
                    )
            rows.extend(found)
            after = _next_after(payload)
            if not after:
                return rows
            if after in seen:
                raise HubSpotError(
                    "HubSpot paging repeated a cursor. Retrieval is incomplete. Nothing was written back."
                )
            seen.add(after)

    def _get_page(self, path: str, query: dict) -> dict:
        last_error: HubSpotError | None = None
        for attempt in range(PAGE_RETRIES + 1):
            try:
                return self.get_json(path, query)
            except HubSpotError as exc:
                last_error = exc
                if not _retryable(exc) or attempt >= PAGE_RETRIES:
                    if attempt > 0:
                        raise HubSpotError(
                            f"{exc.message} Retrieval stayed incomplete after retry.",
                            status=exc.status,
                        ) from None
                    raise
        raise last_error or HubSpotError("HubSpot retrieval failed. Nothing was written back.")

    def collect_associations(self, from_kind: str, object_id: str, to_kind: str) -> list[str]:
        path = f"/crm/v4/objects/{from_kind}/{object_id}/associations/{to_kind}"
        rows = self.collect(path, {})
        found: list[str] = []
        for row in rows:
            value = row.get("toObjectId") or row.get("id")
            if not value:
                raise HubSpotError(
                    "HubSpot returned an association this app could not read. Retrieval is incomplete. Nothing was written back."
                )
            found.append(str(value))
        return found

    def read_owners(self) -> list[dict]:
        return self.collect("/crm/v3/owners", {})

    def read_deal_pipelines(self) -> list[dict]:
        payload = self._get_page("/crm/v3/pipelines/deals", {})
        found = payload.get("results")
        if not isinstance(found, list):
            raise HubSpotError(
                "HubSpot returned pipelines this app could not read. Retrieval is incomplete. Nothing was written back."
            )
        return found


def _next_after(payload: dict) -> str:
    nxt = payload.get("paging")
    if nxt in (None, {}):
        return ""
    if not isinstance(nxt, dict):
        raise HubSpotError(
            "HubSpot returned paging this app could not read. Retrieval is incomplete. Nothing was written back."
        )
    next_page = nxt.get("next")
    if not next_page:
        return ""
    if not isinstance(next_page, dict):
        raise HubSpotError(
            "HubSpot returned paging this app could not read. Retrieval is incomplete. Nothing was written back."
        )
    after = next_page.get("after")
    if after in (None, ""):
        return ""
    return str(after)


def _retryable(exc: HubSpotError) -> bool:
    if exc.status in {401, 403, 404}:
        return False
    if exc.status is None:
        return True
    return exc.status in _RETRY_STATUSES


def _assert_allowed(base_url: str) -> None:
    parsed = urlparse(base_url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme == "https" and host == _HUBSPOT:
        return
    if parsed.scheme == "http" and host in _LOOPBACK:
        return
    raise HubSpotError("HubSpot is only contacted at api.hubapi.com. The token was not sent.")


def _http_message(code: int, body: str, token: str) -> str:
    detail = ""
    try:
        payload = json.loads(body)
        if isinstance(payload, dict) and isinstance(payload.get("message"), str):
            detail = payload["message"]
    except json.JSONDecodeError:
        detail = ""
    if token and token in detail:
        detail = detail.replace(token, "[token]")
    if code == 401:
        lead = "HubSpot refused the token. It is still stored on this machine. Nothing was written back."
    elif code == 403:
        lead = "HubSpot refused this read. The scope may be missing. Nothing was written back."
    elif code == 429:
        lead = "HubSpot rate-limited the read. Nothing was written back, and the previous local context was left as it was."
    else:
        lead = f"HubSpot returned HTTP {code}. Nothing was written back, and the previous local context was left as it was."
    if detail:
        return f"{lead} {detail[:240]}"
    return lead
