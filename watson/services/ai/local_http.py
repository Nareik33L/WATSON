"""Loopback HTTP for local model runtimes.

Calls use a wall-clock deadline, not only an inactivity timeout. A superseded
generation can be closed so the client does not wait until the runtime finishes.
Listing stays independent of the in-flight generation. This module does not
download a model or call a runtime admin API.
"""

from __future__ import annotations

import http.client
import socket
import threading
import time
from urllib.parse import urlparse

from watson.services.ai.provider import LocalModelError

_REDIRECTS = frozenset({301, 302, 303, 307, 308})
_lock = threading.Lock()
_active: http.client.HTTPConnection | None = None
_cancel = threading.Event()


def begin_request() -> None:
    _cancel.clear()


def cancel_active_request() -> None:
    _cancel.set()
    with _lock:
        conn = _active
    if conn is None:
        return
    sock = getattr(conn, "sock", None)
    if sock is not None:
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
    try:
        conn.close()
    except OSError:
        return


def request_cancelled() -> bool:
    return _cancel.is_set()


def loopback_request(
    method: str,
    url: str,
    body: bytes | None,
    timeout: float,
    headers: dict[str, str],
    *,
    listing: bool = False,
    cancellable: bool = False,
    runtime_label: str = "The local model server",
) -> tuple[int, bytes]:
    from watson.services.ai.ollama import assert_local

    assert_local(url)
    parsed = urlparse(url)
    host = parsed.hostname or ""
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    path = parsed.path or "/"
    if parsed.query:
        path = f"{path}?{parsed.query}"
    deadline = time.monotonic() + max(timeout, 0.05)
    conn = _connect(parsed.scheme, host, port, _remaining(deadline))
    if cancellable:
        _register(conn)
    try:
        if cancellable and _cancel.is_set():
            raise LocalModelError("cancelled", "The local model request was cancelled.")
        conn.request(method, path, body=body, headers=headers)
        _set_timeout(conn, _remaining(deadline))
        response = conn.getresponse()
        if response.status in _REDIRECTS:
            raise LocalModelError(
                "refused",
                "The local model server tried to redirect the request. That was refused.",
            )
        payload = _read_body(conn, response, deadline, cancellable=cancellable)
        return response.status, payload
    except LocalModelError:
        raise
    except Exception as exc:
        raise _classify(
            exc,
            url,
            listing=listing,
            cancellable=cancellable,
            runtime_label=runtime_label,
        ) from exc
    finally:
        if cancellable:
            _unregister(conn)
        try:
            conn.close()
        except OSError:
            pass


def _connect(scheme: str, host: str, port: int, timeout: float) -> http.client.HTTPConnection:
    if scheme == "https":
        return http.client.HTTPSConnection(host, port, timeout=timeout)
    return http.client.HTTPConnection(host, port, timeout=timeout)


def _read_body(
    conn: http.client.HTTPConnection,
    response: http.client.HTTPResponse,
    deadline: float,
    *,
    cancellable: bool,
) -> bytes:
    chunks: list[bytes] = []
    while True:
        if cancellable and _cancel.is_set():
            raise LocalModelError("cancelled", "The local model request was cancelled.")
        remaining = _remaining(deadline)
        if remaining <= 0:
            raise TimeoutError("local model wall-clock timeout")
        _set_timeout(conn, remaining)
        chunk = response.read(65536)
        if not chunk:
            break
        chunks.append(chunk)
    return b"".join(chunks)


def _remaining(deadline: float) -> float:
    return deadline - time.monotonic()


def _set_timeout(conn: http.client.HTTPConnection, timeout: float) -> None:
    sock = conn.sock
    if sock is not None:
        sock.settimeout(max(timeout, 0.05))


def _register(conn: http.client.HTTPConnection) -> None:
    global _active
    with _lock:
        _active = conn


def _unregister(conn: http.client.HTTPConnection) -> None:
    global _active
    with _lock:
        if _active is conn:
            _active = None


def _classify(
    exc: BaseException,
    url: str,
    *,
    listing: bool,
    cancellable: bool,
    runtime_label: str,
) -> LocalModelError:
    if cancellable and _cancel.is_set():
        return LocalModelError("cancelled", "The local model request was cancelled.")
    if _is_timeout(exc):
        if listing:
            return LocalModelError(
                "timeout",
                f"{runtime_label} did not return its model list from {url} in time. "
                "The runtime may still be busy. No model was downloaded.",
            )
        return LocalModelError(
            "timeout",
            f"{runtime_label} timed out at {url}. No second attempt was started. No model was downloaded.",
        )
    return LocalModelError(
        "not_running",
        f"{runtime_label} is not running at {url}. No model was called and no model was downloaded.",
    )


def _is_timeout(exc: BaseException) -> bool:
    if isinstance(exc, (TimeoutError, socket.timeout)):
        return True
    reason = getattr(exc, "reason", None)
    if isinstance(reason, (TimeoutError, socket.timeout)):
        return True
    text = str(exc).lower()
    return "timed out" in text or "timeout" in text
