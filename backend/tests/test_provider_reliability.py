"""Provider budgets and diagnostics, with all transmissions intercepted locally."""
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import httpx
import pytest
from groq import AsyncGroq

from app.services.ai_configuration import ExternalTransferDenied
from app.services.llm import groq, remote_api
from app.services.llm.base import (
    LLMConfigurationError, LLMGenerationError, LLMRateLimitError,
    LLMTimeoutError, LLMUnavailableError,
)


@pytest.fixture(autouse=True)
async def prepare_test_database():
    # This unit suite must never recreate PostgreSQL tables.
    yield


def success():
    return httpx.Response(200, json={
        "choices": [{"message": {"content": "supported answer"}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 12, "completion_tokens": 3, "total_tokens": 15,
                  "private": "private provider body"},
    })


def make_remote(monkeypatch, handler, **overrides):
    monkeypatch.setattr(remote_api, "PublicAsyncTransport", lambda: httpx.MockTransport(handler))
    monkeypatch.setattr(remote_api, "PublicSyncTransport", lambda: httpx.MockTransport(handler))
    return remote_api.RemoteAPILLMProvider(**{
        "base_url": "https://provider.test/v1", "api_key": "private-api-key",
        "model": "test-model", "timeout_seconds": 10, "max_completion_tokens": 100,
        **overrides,
    })


async def invoke(provider, sync):
    if sync:
        return provider.generate_sync("private prompt", system_prompt="private system")
    return await provider.generate("private prompt", system_prompt="private system")


@pytest.mark.parametrize("sync", [False, True])
@pytest.mark.parametrize("failure", ["connection", "server"])
async def test_remote_transient_retry_records_each_attempt_without_private_text(monkeypatch, sync, failure):
    calls, events = [], []

    def respond(request):
        calls.append(request)
        if len(calls) == 1:
            if failure == "connection":
                raise httpx.ConnectError("private provider body", request=request)
            return httpx.Response(503, text="private provider body")
        return success()

    monkeypatch.setattr(remote_api, "record_stage", lambda stage, **data: events.append((stage, data)), raising=False)
    assert await invoke(make_remote(monkeypatch, respond), sync) == "supported answer"
    assert len(calls) == 2
    assert calls[0].content == calls[1].content
    assert [data["attempt"] for _, data in events] == [1, 2]
    assert [data["status"] for _, data in events] == ["error", "success"]
    assert all(stage == "provider_attempt" for stage, _ in events)
    assert all(data["provider"] == "api" and data["model"] == "test-model" for _, data in events)
    assert all(data["duration_ms"] >= 0 for _, data in events)
    assert events[0][1]["error"] in {"ConnectError", "LLMUnavailableError"}
    assert events[1][1]["usage"] == {"prompt_tokens": 12, "completion_tokens": 3, "total_tokens": 15}
    assert "private" not in json.dumps(events)


@pytest.mark.parametrize("sync", [False, True])
@pytest.mark.parametrize("status,error", [(429, LLMRateLimitError), (401, LLMConfigurationError),
                                         (400, LLMGenerationError), (302, LLMGenerationError)])
async def test_remote_nontransient_errors_never_retry(monkeypatch, sync, status, error):
    calls = []

    def respond(request):
        calls.append(request)
        return httpx.Response(status, headers={"Retry-After": "0.01"}, text="private body")

    with pytest.raises(error):
        await invoke(make_remote(monkeypatch, respond), sync)
    assert len(calls) == 1


@pytest.mark.parametrize("sync", [False, True])
@pytest.mark.parametrize("failure", ["timeout", "json", "ssrf"])
async def test_remote_timeout_bad_json_and_configuration_errors_never_retry(monkeypatch, sync, failure):
    calls, events = [], []

    def respond(request):
        calls.append(request)
        if failure == "timeout":
            raise httpx.ReadTimeout("private body", request=request)
        if failure == "ssrf":
            raise LLMConfigurationError("public address required")
        return httpx.Response(200, text="private invalid JSON")

    monkeypatch.setattr(remote_api, "record_stage", lambda stage, **data: events.append(data), raising=False)
    error = {"timeout": LLMTimeoutError, "json": LLMGenerationError, "ssrf": LLMConfigurationError}[failure]
    with pytest.raises(error):
        await invoke(make_remote(monkeypatch, respond), sync)
    assert len(calls) == 1
    assert len(events) == 1 and events[0]["status"] == "error"
    assert "private" not in json.dumps(events)


@pytest.mark.parametrize("sync", [False, True])
async def test_remote_rechecks_permission_before_retry(monkeypatch, sync):
    calls = []

    def guard():
        if calls:
            raise ExternalTransferDenied("revoked")

    def respond(request):
        calls.append(request)
        return httpx.Response(503)

    with pytest.raises(ExternalTransferDenied):
        await invoke(make_remote(monkeypatch, respond, permission_check=guard), sync)
    assert len(calls) == 1


@pytest.mark.parametrize("sync", [False, True])
async def test_remote_retry_uses_only_remaining_timeout_budget(monkeypatch, sync):
    clock, calls = [100.0], []
    monkeypatch.setattr(remote_api, "monotonic", lambda: clock[0], raising=False)

    def respond(request):
        calls.append(request)
        if len(calls) == 1:
            clock[0] += 9.5
            return httpx.Response(503)
        return success()

    assert await invoke(make_remote(monkeypatch, respond), sync) == "supported answer"
    assert len(calls) == 2
    assert calls[0].extensions["timeout"]["read"] == 10
    assert calls[1].extensions["timeout"]["read"] == pytest.approx(0.5)


@pytest.mark.parametrize("sync", [False, True])
async def test_remote_exhausted_total_budget_prevents_second_send(monkeypatch, sync):
    clock, calls = [100.0], []
    monkeypatch.setattr(remote_api, "monotonic", lambda: clock[0], raising=False)

    def respond(request):
        calls.append(request)
        clock[0] += 11
        return httpx.Response(503)

    with pytest.raises(LLMTimeoutError):
        await invoke(make_remote(monkeypatch, respond), sync)
    assert len(calls) == 1


@pytest.fixture
async def make_groq():
    clients = []

    def make(handler, **overrides):
        client = AsyncGroq(api_key="private-api-key", max_retries=2,
                           http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
        clients.append(client)
        return groq.GroqLLMProvider(**{
            "api_key": "", "model": "test-model", "timeout_seconds": 10,
            "max_completion_tokens": 100, "reasoning_effort": "low", "client": client,
            **overrides,
        })

    yield make
    for client in clients:
        await client.close()


async def test_groq_disables_sdk_retries_and_caps_extra_transient_attempt(make_groq, monkeypatch):
    calls, events = [], []

    def respond(request):
        calls.append(request)
        return httpx.Response(503, text="private provider body")

    async def sleep(_delay):
        pass

    monkeypatch.setattr(asyncio, "sleep", sleep)
    monkeypatch.setattr(groq, "record_stage", lambda stage, **data: events.append(data), raising=False)
    with pytest.raises(LLMUnavailableError):
        await make_groq(respond, max_retries=20).generate("private prompt", system_prompt="private system")
    assert len(calls) == 2
    assert [event["attempt"] for event in events] == [1, 2]
    assert all(event["status"] == "error" for event in events)
    assert "private" not in json.dumps(events)


async def test_groq_rate_limit_never_retries_even_with_short_retry_after(make_groq):
    calls = []

    def respond(request):
        calls.append(request)
        return httpx.Response(429, headers={"Retry-After": "0.01"}, text="quota depleted")

    with pytest.raises(LLMRateLimitError):
        await make_groq(respond).generate("question", system_prompt="rules")
    assert len(calls) == 1


async def test_groq_success_records_only_safe_usage_counts(make_groq, monkeypatch):
    events = []
    monkeypatch.setattr(groq, "record_stage", lambda stage, **data: events.append(data), raising=False)
    assert await make_groq(lambda request: success()).generate("private prompt", system_prompt="rules") == "supported answer"
    assert len(events) == 1
    assert events[0]["usage"] == {"prompt_tokens": 12, "completion_tokens": 3, "total_tokens": 15}
    assert events[0]["status"] == "success" and events[0]["duration_ms"] >= 0
    assert "private" not in json.dumps(events)


async def test_groq_retry_delay_cannot_exceed_shared_budget(make_groq, monkeypatch):
    clock, calls, sleeps = [100.0], [], []
    monkeypatch.setattr(groq, "monotonic", lambda: clock[0], raising=False)

    def respond(request):
        calls.append(request)
        clock[0] += 9.5
        return httpx.Response(503)

    async def sleep(delay):
        sleeps.append(delay)

    monkeypatch.setattr(asyncio, "sleep", sleep)
    with pytest.raises(LLMUnavailableError):
        await make_groq(respond).generate("question", system_prompt="rules")
    assert len(calls) == 1 and sleeps == []


@pytest.mark.parametrize("provider_name", ["api", "groq"])
async def test_async_provider_enforces_wall_clock_and_cancels_pending_request(monkeypatch, provider_name):
    cancelled, calls = [], []

    async def slow(**_kwargs):
        calls.append(True)
        try:
            await asyncio.sleep(10)
        finally:
            cancelled.append(True)

    if provider_name == "groq":
        client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=slow)))
        provider = groq.GroqLLMProvider(api_key="", model="test-model", timeout_seconds=0.01,
                                      max_completion_tokens=100, reasoning_effort="low", client=client)
    else:
        async def handler(request):
            await slow()
            return success()
        provider = make_remote(monkeypatch, handler, timeout_seconds=0.01)
    with pytest.raises(LLMTimeoutError):
        await provider.generate("question", system_prompt="rules")
    assert len(calls) == 1 and cancelled == [True]
