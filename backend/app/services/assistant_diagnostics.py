"""Request-scoped RAG traces containing metadata, never document/provider text."""
from __future__ import annotations

from contextvars import ContextVar
from dataclasses import dataclass, field
from functools import wraps
import hashlib
import json
import logging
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


def trace_assistant_request(function):
    @wraps(function)
    async def traced(*args, **kwargs):
        token = _active.set(_Trace())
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
            _active.reset(token)
    return traced
