import asyncio
import json

import httpx
import pytest
from groq import AsyncGroq

from app.services.llm.groq import GroqLLMProvider
from app.services.llm.base import LLMConfigurationError, LLMRateLimitError
from app.services.ai_configuration import ExternalTransferDenied


@pytest.fixture(autouse=True)
async def prepare_test_database():
    yield


@pytest.fixture
async def make_provider():
    clients = []

    def create(handler, permission_check=None):
        client = AsyncGroq(api_key="test-key", base_url="https://api.groq.com", max_retries=0,
                           http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
        clients.append(client)
        return GroqLLMProvider(api_key="test-key", model="test-model", timeout_seconds=5,
                               max_completion_tokens=256, reasoning_effort="low", max_retries=1,
                               client=client, permission_check=permission_check)

    yield create
    for client in clients:
        await client.close()


def success():
    return httpx.Response(200, json={"choices": [{"message": {"content": "supported answer"}, "finish_reason": "stop"}]})


async def test_server_error_retries_same_payload_after_provider_delay(make_provider, monkeypatch):
    requests, delays = [], []

    def respond(request):
        requests.append(json.loads(request.content))
        return httpx.Response(503, headers={"Retry-After": "0.01"}, json={"error": {"message": "unavailable"}}) if len(requests) == 1 else success()

    async def sleep(delay):
        delays.append(delay)

    monkeypatch.setattr(asyncio, "sleep", sleep)
    answer = await make_provider(respond).generate("approved question", system_prompt="rules")
    assert answer == "supported answer"
    assert requests[0] == requests[1]
    assert delays == [0.01]


async def test_long_quota_delay_does_not_hang_or_resubmit(make_provider):
    calls = []
    def respond(request):
        calls.append(request)
        return httpx.Response(429, headers={"Retry-After": "3600"}, json={"error": {"message": "limited"}})
    with pytest.raises(LLMRateLimitError):
        await make_provider(respond).generate("question", system_prompt="rules")
    assert len(calls) == 1


async def test_permission_revocation_during_wait_prevents_second_transmission(make_provider, monkeypatch):
    calls = []
    allowed = True

    def guard():
        if not allowed:
            raise ExternalTransferDenied("revoked")

    def respond(request):
        calls.append(request)
        return httpx.Response(503, headers={"Retry-After": "0.01"}, json={"error": {"message": "unavailable"}})

    async def sleep(_delay):
        nonlocal allowed
        allowed = False

    monkeypatch.setattr(asyncio, "sleep", sleep)
    with pytest.raises(ExternalTransferDenied):
        await make_provider(respond, guard).generate("question", system_prompt="rules")
    assert len(calls) == 1


async def test_authentication_errors_are_not_retried(make_provider):
    calls = []
    def respond(request):
        calls.append(request)
        return httpx.Response(401, json={"error": {"message": "bad key"}})
    with pytest.raises(LLMConfigurationError):
        await make_provider(respond).generate("question", system_prompt="rules")
    assert len(calls) == 1


@pytest.mark.parametrize("failure", ["connection", "server"])
async def test_transient_failures_retry_once(make_provider, monkeypatch, failure):
    calls, delays = [], []

    def respond(request):
        calls.append(request)
        if len(calls) == 1:
            if failure == "connection":
                raise httpx.ConnectError("disconnected", request=request)
            return httpx.Response(503, json={"error": {"message": "unavailable"}})
        return success()

    async def sleep(delay):
        delays.append(delay)

    monkeypatch.setattr(asyncio, "sleep", sleep)
    assert await make_provider(respond).generate("question", system_prompt="rules") == "supported answer"
    assert len(calls) == 2
    assert delays == [1.0]


async def test_short_rate_limit_is_explicit_without_resubmitting(make_provider, monkeypatch):
    calls = []

    def respond(request):
        calls.append(request)
        return httpx.Response(429, headers={"Retry-After": "0.01"}, json={"error": {"message": "limited"}})

    async def sleep(_delay):
        pass

    monkeypatch.setattr(asyncio, "sleep", sleep)
    with pytest.raises(LLMRateLimitError):
        await make_provider(respond).generate("question", system_prompt="rules")
    assert len(calls) == 1


async def test_cancel_during_retry_wait_prevents_second_send(make_provider, monkeypatch):
    calls = []

    def respond(request):
        calls.append(request)
        return httpx.Response(503, headers={"Retry-After": "0.01"}, json={"error": {"message": "unavailable"}})

    async def sleep(_delay):
        raise asyncio.CancelledError()

    monkeypatch.setattr(asyncio, "sleep", sleep)
    with pytest.raises(asyncio.CancelledError):
        await make_provider(respond).generate("question", system_prompt="rules")
    assert len(calls) == 1
