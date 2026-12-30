"""Loopback OpenAI-compatible client for oMLX and similar local runtimes.

This talks only to GET /v1/models and POST /v1/chat/completions. It does not
download a model or call a runtime admin API.
"""

from __future__ import annotations

import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener

from watson.services.ai.limits import ProcessingLimits
from watson.services.ai.ollama import _RefuseRedirect, assert_local
from watson.services.ai.provider import LocalModelError


def normalise_openai_base(base_url: str) -> str:
    url = base_url.rstrip("/")
    if url.endswith("/v1"):
        return url
    return url + "/v1"


class OpenAICompatibleClient:
    def __init__(self, base_url: str, limits: ProcessingLimits, api_key: str = ""):
        self.base_url = normalise_openai_base(base_url)
        self.limits = limits
        self.api_key = api_key
        assert_local(self.base_url)
        self._opener = build_opener(_RefuseRedirect)

    def installed_models(self) -> list[str]:
        status, raw = self._call("GET", "/models", None, self.limits.connect_timeout_seconds)
        if status != 200:
            raise LocalModelError("error", f"The local model server returned HTTP {status} for its model list.")
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise LocalModelError("error", "The local model server returned a model list that was not JSON.") from exc
        names = []
        for item in payload.get("data") or payload.get("models") or []:
            if isinstance(item, str) and item:
                names.append(item)
                continue
            if not isinstance(item, dict):
                continue
            name = item.get("id") or item.get("name")
            if isinstance(name, str) and name:
                names.append(name)
        return names

    def complete(self, model: str, prompt: str) -> str:
        body = {
            "model": model,
            "stream": False,
            "messages": [{"role": "user", "content": prompt}],
            "max_tokens": self.limits.max_output_tokens,
            "response_format": {"type": "json_object"},
        }
        status, raw = self._call("POST", "/chat/completions", body, self.limits.timeout_seconds)
        if status == 404:
            raise LocalModelError(
                "model_missing",
                f"The local runtime is running, but {model} is not installed. This app does not download models.",
            )
        if status != 200:
            raise LocalModelError("error", f"The local model returned HTTP {status}.")
        try:
            payload = json.loads(raw.decode("utf-8"))
            content = payload["choices"][0]["message"]["content"]
        except (UnicodeDecodeError, json.JSONDecodeError, KeyError, IndexError, TypeError) as exc:
            raise LocalModelError("error", "The local model returned a response this app could not read.") from exc
        if isinstance(content, dict):
            content = json.dumps(content)
        if not isinstance(content, str) or not content.strip():
            raise LocalModelError("error", "The local model returned an empty response.")
        return content

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def _call(self, method: str, path: str, body: dict | None, timeout: float) -> tuple[int, bytes]:
        data = None if body is None else json.dumps(body).encode("utf-8")
        request = Request(
            self.base_url + path,
            data=data,
            method=method,
            headers=self._headers(),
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
                f"The local model server is not running at {self.base_url}. No model was called and no model was downloaded.",
            ) from exc
