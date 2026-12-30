"""Talk to a local Ollama server. This module does not download a model."""

import json
from urllib.parse import urlparse

from watson.services.ai.limits import ProcessingLimits
from watson.services.ai.local_http import loopback_request
from watson.services.ai.provider import LocalModelError

_LOOPBACK = frozenset({"127.0.0.1", "localhost", "::1"})


class OllamaClient:
    def __init__(self, base_url: str, model: str, limits: ProcessingLimits):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.limits = limits
        assert_local(self.base_url)

    def installed_models(self) -> list[str]:
        status, raw = self._call("GET", "/api/tags", None, self.limits.connect_timeout_seconds, listing=True)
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
            "format": "json",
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

    def _call(
        self,
        method: str,
        path: str,
        body: dict | None,
        timeout: float,
        *,
        listing: bool = False,
    ) -> tuple[int, bytes]:
        data = None if body is None else json.dumps(body).encode("utf-8")
        return loopback_request(
            method,
            self.base_url + path,
            data,
            timeout,
            {"Content-Type": "application/json", "Accept": "application/json"},
            listing=listing,
            cancellable=not listing,
            runtime_label="Ollama",
        )


def assert_local(base_url: str) -> None:
    parsed = urlparse(base_url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in {"http", "https"} or host not in _LOOPBACK:
        raise LocalModelError(
            "refused",
            f"Refusing to contact {base_url}. Models stay on this machine. External AI APIs are not used.",
        )


