"""Talk to a local Ollama server. This module does not download a model."""

import json
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

from watson.services.ai.limits import ProcessingLimits

_LOOPBACK = frozenset({"127.0.0.1", "localhost", "::1"})


class LocalModelError(Exception):
    def __init__(self, state: str, message: str, installed: list[str] | None = None):
        super().__init__(message)
        self.state = state
        self.message = message
        self.installed = installed or []


class _RefuseRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise LocalModelError("refused", "The local model server tried to redirect the request. That was refused.")


class OllamaClient:
    def __init__(self, base_url: str, model: str, limits: ProcessingLimits):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.limits = limits
        assert_local(self.base_url)
        self._opener = build_opener(_RefuseRedirect)

    def installed_models(self) -> list[str]:
        status, raw = self._call("GET", "/api/tags", None, self.limits.connect_timeout_seconds)
        if status != 200:
            raise LocalModelError("error", f"The local model server returned HTTP {status} for its model list.")
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise LocalModelError("error", "The local model server returned a model list that was not JSON.") from exc
        names = []
        for item in payload.get("models") or []:
            name = item.get("name") if isinstance(item, dict) else None
            if isinstance(name, str) and name:
                names.append(name)
        return names

    def complete(self, prompt: str) -> str:
        body = {
            "model": self.model,
            "stream": False,
            "messages": [{"role": "user", "content": prompt}],
            "options": {"num_predict": self.limits.max_output_tokens},
        }
        status, raw = self._call("POST", "/api/chat", body, self.limits.timeout_seconds)
        if status == 404:
            raise LocalModelError(
                "model_missing",
                f"Ollama is running, but {self.model} is not installed. This app does not download models.",
            )
        if status != 200:
            raise LocalModelError("error", f"The local model returned HTTP {status}.")
        try:
            payload = json.loads(raw.decode("utf-8"))
            content = payload["message"]["content"]
        except (UnicodeDecodeError, json.JSONDecodeError, KeyError, TypeError) as exc:
            raise LocalModelError("error", "The local model returned a response this app could not read.") from exc
        if not isinstance(content, str) or not content.strip():
            raise LocalModelError("error", "The local model returned an empty response.")
        return content

    def _call(self, method: str, path: str, body: dict | None, timeout: float) -> tuple[int, bytes]:
        data = None if body is None else json.dumps(body).encode("utf-8")
        request = Request(
            self.base_url + path,
            data=data,
            method=method,
            headers={"Content-Type": "application/json", "Accept": "application/json"},
        )
        try:
            with self._opener.open(request, timeout=timeout) as response:
                return response.status, response.read()
        except LocalModelError:
            raise
        except HTTPError as exc:
            detail = exc.read()
            exc.close()
            return exc.code, detail
        except (URLError, TimeoutError, OSError) as exc:
            raise LocalModelError(
                "not_running",
                f"Ollama is not running at {self.base_url}. No model was called and no model was downloaded.",
            ) from exc


def assert_local(base_url: str) -> None:
    parsed = urlparse(base_url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in {"http", "https"} or host not in _LOOPBACK:
        raise LocalModelError(
            "refused",
            f"Refusing to contact {base_url}. Models stay on this machine. External AI APIs are not used.",
        )


def model_is_installed(selected: str, installed: list[str]) -> bool:
    wanted = selected.strip().lower()
    for name in installed:
        candidate = name.lower()
        if candidate == wanted or candidate.startswith(wanted + ":"):
            return True
    return False
