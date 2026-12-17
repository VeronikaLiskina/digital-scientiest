"""Public metadata traces and explicitly enabled private scientific artifacts."""
from __future__ import annotations

from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime, timezone
from functools import wraps
import hashlib
import json
import logging
import os
from pathlib import Path
import time
import uuid


# Inherit Uvicorn's configured INFO handler in the deployed service. Root
# logging otherwise defaults to WARNING and silently drops diagnostic events.
logger = logging.getLogger("uvicorn.error.assistant_trace")


@dataclass
class _Trace:
    trace_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    started: float = field(default_factory=time.perf_counter)
    previous: float = field(default_factory=time.perf_counter)
    audit_path: Path | None = None


_active: ContextVar[_Trace | None] = ContextVar("assistant_trace", default=None)


def text_identity(text: str) -> dict:
    """Correlate query transformations without logging the query itself."""
    return {"characters": len(text), "sha256": hashlib.sha256(text.encode()).hexdigest()}


def record_stage(stage: str, **metadata) -> None:
    trace = _active.get()
    if trace is None:
        return
    now = time.perf_counter()
    event = {"trace_id": trace.trace_id, "stage": stage,
             "elapsed_ms": round((now - trace.started) * 1000, 3),
             "since_previous_ms": round((now - trace.previous) * 1000, 3), **metadata}
    trace.previous = now
    logger.info("assistant_trace=%s", json.dumps(event, ensure_ascii=False),
                extra={"assistant_trace": event})


def record_artifact(stage: str, **payload) -> None:
    """Append explicitly selected text only to an allowlisted request's sink.

    Never forward payloads or exception messages to public logging. An audit
    failure is diagnostic only and must not affect answer generation.
    """
    trace = _active.get()
    if trace is None or trace.audit_path is None:
        return
    try:
        event = {**payload, "trace_id": trace.trace_id, "stage": stage,
                 "timestamp": datetime.now(timezone.utc).isoformat(),
                 "elapsed_ms": round((time.perf_counter() - trace.started) * 1000, 3)}
        encoded = json.dumps(event, ensure_ascii=False) + "\n"
        trace.audit_path.parent.mkdir(parents=True, exist_ok=True)
        descriptor = os.open(trace.audit_path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(descriptor, "a", encoding="utf-8", newline="\n") as sink:
            sink.write(encoded)
    except Exception as exc:
        record_stage("diagnostic_artifact_error", error=type(exc).__name__)


def trace_assistant_request(function):
    @wraps(function)
    async def traced(*args, **kwargs):
        trace = _Trace()
        directory = os.getenv("ASSISTANT_SCIENTIFIC_AUDIT_DIR", "").strip()
        allowed_questions = {value.strip() for value in
            os.getenv("ASSISTANT_SCIENTIFIC_AUDIT_QUESTIONS", "").split(",") if value.strip()}
        question = kwargs.get("question", "")
        if directory and hashlib.sha256(question.encode()).hexdigest() in allowed_questions:
            trace.audit_path = Path(directory) / f"{trace.trace_id}.jsonl"
        token = _active.set(trace)
        record_stage("request_started", query=text_identity(kwargs.get("question", "")), mode=kwargs.get("mode", "auto"))
        try:
            result = await function(*args, **kwargs)
            record_stage("request_finished", source_count=len(result.get("sources", [])),
                         origin=result.get("answer_origin"))
            return result
        except BaseException as exc:
            record_stage("request_failed", error=type(exc).__name__)
            raise
        finally:
            # Child tasks inherit the same trace object. Revoke their sink too
            # when the request ends, then restore the caller's context.
            trace.audit_path = None
            _active.reset(token)
    return traced
