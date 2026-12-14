"""Read HubSpot CRM records.

Requests are GET only. The token is sent to api.hubapi.com, or to a loopback
test double. Redirects are refused so the token cannot follow them.
"""

import json
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

_HUBSPOT = "api.hubapi.com"
_LOOPBACK = frozenset({"127.0.0.1", "localhost", "::1"})
_PAGE_LIMIT = 10


class HubSpotError(Exception):
    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class _RefuseRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise HubSpotError("HubSpot tried to redirect the request. That was refused, and the token was not forwarded.")


class HubSpotClient:
    def __init__(self, token: str, base_url: str = "https://api.hubapi.com"):
        self._token = token
        self.base_url = base_url.rstrip("/")
        _assert_allowed(self.base_url)
        self._opener = build_opener(_RefuseRedirect)

    def get_json(self, path: str, query: dict | None = None) -> dict:
        if not path.startswith("/crm/") or path.startswith("//"):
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
        try:
            with self._opener.open(request, timeout=20) as response:
                raw = response.read()
        except HubSpotError:
            raise
        except HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")
            code = exc.code
            exc.close()
            raise HubSpotError(_http_message(code, detail, self._token)) from None
        except (URLError, TimeoutError, OSError):
            raise HubSpotError("HubSpot could not be reached. Nothing was written back.") from None
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise HubSpotError("HubSpot returned a response that was not JSON. Nothing was written back.") from exc
        if not isinstance(payload, dict):
            raise HubSpotError("HubSpot returned a response this app could not read. Nothing was written back.")
        return payload

    def collect(self, path: str, query: dict | None = None) -> tuple[list, bool]:
        rows: list = []
        after = ""
        for _ in range(_PAGE_LIMIT):
            params = dict(query or {})
            params["limit"] = "100"
            if after:
                params["after"] = after
            payload = self.get_json(path, params)
            found = payload.get("results")
            if isinstance(found, list):
                rows.extend(found)
            nxt = payload.get("paging") or {}
            after = str((nxt.get("next") or {}).get("after") or "")
            if not after:
                return rows, False
        return rows, True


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
    if code in {401, 403}:
        lead = "HubSpot refused the token. It is still stored on this machine. Nothing was written back."
    else:
        lead = f"HubSpot returned HTTP {code}. Nothing was written back, and the previous local copy was left as it was."
    if detail:
        return f"{lead} {detail[:240]}"
    return lead
