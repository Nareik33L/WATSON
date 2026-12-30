"""Background local inference with validation, cache, and busy handling.

Today reads the latest stored result and never waits for a model call.
Unchanged evidence reuses the cache. One local generation runs at a time
across Sales OS features.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from watson.config import Settings
from watson.db.models import AiInferenceCache
from watson.db.session import make_engine, make_session_factory
from watson.services.ai.local_http import begin_request, cancel_active_request
from watson.services.ai.pipeline import current_limits, selected_model
from watson.services.ai.provider import LocalModelError, get_provider
from watson.services.ai.runtime_config import selected_provider
from watson.services.audit import new_id

log = logging.getLogger("watson.ai")

_lock = threading.Lock()
_job: dict | None = None
_sync_active = False


def evidence_hash(payload: dict) -> str:
    packed = json.dumps(payload, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(packed.encode("utf-8")).hexdigest()


def cached_inference(
    session: Session,
    *,
    organisation_id: str,
    task_key: str,
    digest: str,
    provider: str,
    model: str,
) -> AiInferenceCache | None:
    return session.scalars(
        select(AiInferenceCache).where(
            AiInferenceCache.organisation_id == organisation_id,
            AiInferenceCache.task_key == task_key,
            AiInferenceCache.evidence_hash == digest,
            AiInferenceCache.provider == provider,
            AiInferenceCache.model == model,
        )
    ).first()


def store_inference(
    session: Session,
    *,
    organisation_id: str,
    task_key: str,
    digest: str,
    provider: str,
    model: str,
    status: str,
    result: dict | None,
    message: str,
    data_origin: str,
) -> AiInferenceCache:
    now = datetime.now(timezone.utc)
    row = cached_inference(
        session,
        organisation_id=organisation_id,
        task_key=task_key,
        digest=digest,
        provider=provider,
        model=model,
    )
    packed = json.dumps(result or {}, ensure_ascii=True)
    if row is None:
        row = AiInferenceCache(
            id=new_id("aic"),
            organisation_id=organisation_id,
            task_key=task_key,
            evidence_hash=digest,
            provider=provider,
            model=model,
            status=status,
            result_json=packed,
            message=message,
            data_origin=data_origin,
            created_at=now,
            updated_at=now,
        )
        session.add(row)
    else:
        row.status = status
        row.result_json = packed
        row.message = message
        row.updated_at = now
    session.flush()
    return row


def clear_cached_inference(
    session: Session,
    *,
    organisation_id: str,
    task_key: str,
    digest: str,
    provider: str,
    model: str,
) -> bool:
    row = cached_inference(
        session,
        organisation_id=organisation_id,
        task_key=task_key,
        digest=digest,
        provider=provider,
        model=model,
    )
    if row is None:
        return False
    session.delete(row)
    session.flush()
    return True


def inference_busy(organisation_id: str, task_key: str, digest: str) -> bool:
    with _lock:
        if _job is None:
            return False
        return (
            _job["organisation_id"] == organisation_id
            and _job["task_key"] == task_key
            and _job["digest"] == digest
            and _job["thread"].is_alive()
        )


def generation_in_flight() -> bool:
    with _lock:
        if _sync_active:
            return True
        return _job is not None and _job["thread"].is_alive()


def try_begin_sync_generation() -> bool:
    """Take the single local-generation slot for a request-path call."""
    global _sync_active
    with _lock:
        if _sync_active:
            return False
        if _job is not None and _job["thread"].is_alive():
            return False
        _sync_active = True
        begin_request()
        return True


def end_sync_generation() -> None:
    global _sync_active
    with _lock:
        _sync_active = False


def start_inference(
    settings: Settings,
    *,
    organisation_id: str,
    task_key: str,
    digest: str,
    prompt: str,
    data_origin: str,
    validate,
) -> str:
    """Start one background completion. Returns processing, busy, or the cached state."""
    global _job
    with _lock:
        if _sync_active:
            return "busy"
        if _job is not None and _job["thread"].is_alive():
            if (
                _job["organisation_id"] == organisation_id
                and _job["task_key"] == task_key
                and _job["digest"] == digest
            ):
                return "processing"
            _job["cancelled"] = True
            cancel_active_request()
            return "busy"
        job = {
            "organisation_id": organisation_id,
            "task_key": task_key,
            "digest": digest,
            "cancelled": False,
        }
        begin_request()
        thread = threading.Thread(
            target=_run_job,
            args=(settings, job, prompt, data_origin, validate),
            name="local-ai-inference",
            daemon=True,
        )
        job["thread"] = thread
        _job = job
        thread.start()
        return "processing"


def wait_for_idle(timeout: float = 5) -> None:
    thread = None
    with _lock:
        if _job is not None:
            thread = _job["thread"]
    if thread is not None:
        thread.join(timeout)
    deadline = timeout
    step = 0.05
    waited = 0.0
    while generation_in_flight() and waited < deadline:
        threading.Event().wait(step)
        waited += step


def reset_inference_state() -> None:
    """Cancel any in-flight generation. Used by tests between cases."""
    global _job, _sync_active
    with _lock:
        job = _job
        if job is not None:
            job["cancelled"] = True
        _sync_active = False
    cancel_active_request()
    if job is not None:
        job["thread"].join(2)
    with _lock:
        if _job is job:
            _job = None
        _sync_active = False
    begin_request()


def _run_job(settings: Settings, job: dict, prompt: str, data_origin: str, validate) -> None:
    engine = make_engine(settings.database_path)
    factory = make_session_factory(engine)
    try:
        with factory() as session:
            model = selected_model(session, settings)
            provider_name = selected_provider(settings)
            limits = current_limits(settings, model)
            status = "invalid"
            result = None
            message = "The local model did not return a usable result."
            try:
                if job.get("cancelled"):
                    session.rollback()
                    return
                if len(prompt) > limits.max_input_chars:
                    message = (
                        f"This request is {len(prompt)} characters. The limit is {limits.max_input_chars}. "
                        "It was not sent to the model."
                    )
                else:
                    provider = get_provider(settings, limits)
                    raw = provider.complete(model, prompt)
                    result = validate(raw)
                    if result:
                        status = "ready"
                        message = (
                            f"Local model {model} refined this list. Facts stay tied to stored evidence. "
                            "Nothing left this machine."
                        )
                    else:
                        status = "invalid"
                        message = "The local model did not return a usable Today list."
            except LocalModelError as exc:
                message = exc.message
                result = None
                if exc.state == "cancelled" or job.get("cancelled"):
                    session.rollback()
                    return
                if exc.state in {"not_running", "refused"}:
                    session.rollback()
                    return
                if exc.state == "timeout":
                    status = "timeout"
                else:
                    status = "invalid"
            except (json.JSONDecodeError, ValueError, TypeError, KeyError):
                message = "The local model did not return a usable Today list."
                result = None
                status = "invalid"
            if job.get("cancelled"):
                session.rollback()
                return
            store_inference(
                session,
                organisation_id=job["organisation_id"],
                task_key=job["task_key"],
                digest=job["digest"],
                provider=provider_name,
                model=model,
                status=status,
                result=result if isinstance(result, dict) else {"actions": result or []},
                message=message,
                data_origin=data_origin,
            )
            session.commit()
    except Exception:
        log.exception("Background local inference failed. The deterministic list stays available.")
    finally:
        engine.dispose()
        global _job
        with _lock:
            if _job is job:
                _job = None
