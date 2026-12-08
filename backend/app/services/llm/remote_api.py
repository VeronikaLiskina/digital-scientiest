from __future__ import annotations

from typing import Any, Callable
import asyncio
from time import monotonic

import httpx
from app.services.assistant_diagnostics import record_stage
from app.services.ai_configuration import validate_api_url
from app.services.llm.access_errors import provider_access_error
from app.services.llm.safe_transport import PublicAsyncTransport, PublicSyncTransport

from app.services.llm.base import (
    LLMConfigurationError,
    LLMGenerationError,
    LLMRateLimitError,
    LLMTimeoutError,
    LLMUnavailableError,
    ResponseFormat,
)


class RemoteAPILLMProvider:
    """Chat Completions API; never starts or falls back to a local model."""

    name = "api"

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        timeout_seconds: int,
        max_completion_tokens: int,
        request_options: dict[str, Any] | None = None,
        permission_check: Callable[[], None] | None = None,
    ) -> None:
        if not api_key.strip() or not model.strip():
            raise LLMConfigurationError("Для API модели необходимы ключ и имя модели")
        try:
            url = httpx.URL(base_url.strip())
        except httpx.InvalidURL as exc:
            raise LLMConfigurationError("Некорректный LLM_API_BASE_URL") from exc
        if url.scheme != "https" or not url.host or url.userinfo or url.query or url.fragment:
            raise LLMConfigurationError("LLM_API_BASE_URL должен быть HTTPS-адресом API")
        self.url = f"{validate_api_url(str(url)).rstrip('/')}/chat/completions"
        self.headers = {"Authorization": f"Bearer {api_key.strip()}"}
        self.model = model.strip()
        self.timeout = timeout_seconds
        self.max_completion_tokens = max_completion_tokens
        self.request_options = request_options or {}
        self.permission_check = permission_check

    def _payload(self, prompt: str, system_prompt: str, response_format: ResponseFormat) -> dict:
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": prompt},
            ],
            "max_completion_tokens": self.max_completion_tokens,
            **self.request_options,
        }
        if isinstance(response_format, dict):
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": "digital_scientist_response",
                    "strict": True,
                    "schema": response_format,
                },
            }
        elif response_format == "json":
            payload["response_format"] = {"type": "json_object"}
        elif response_format is not None:
            raise LLMGenerationError("Неподдерживаемый формат ответа API")
        return payload

    @staticmethod
    def _answer(response: httpx.Response, *, connection_test: bool = False) -> str:
        status = response.status_code
        if status in {401, 403, 404}:
            raise provider_access_error(response)
        if status == 429:
            raise LLMRateLimitError("Лимит API временно исчерпан; повторите запрос позже")
        if status >= 500:
            raise LLMUnavailableError(f"API модели временно недоступен: HTTP {status}")
        if not 200 <= status < 300:
            raise LLMGenerationError(f"API модели отклонил запрос: HTTP {status}")
        try:
            choice = response.json()["choices"][0]
            answer = choice["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise LLMGenerationError("API модели вернул некорректный ответ") from exc
        if connection_test and choice.get('finish_reason') in {'stop', 'length'} and (answer is None or isinstance(answer, str)):
            return 'OK'  # A short probe can exhaust reasoning tokens before text.
        if choice.get("finish_reason") == "length":
            raise LLMGenerationError("Ответ модели прерван лимитом длины; сократи ответ и заверши JSON")
        if not isinstance(answer, str) or not answer.strip():
            raise LLMGenerationError("Модель вернула пустой ответ")
        return answer.strip()

    async def generate(
        self, prompt: str, *, system_prompt: str, response_format: ResponseFormat = None,
    ) -> str:
        payload = self._payload(prompt, system_prompt, response_format)
        return await self._send_async(payload)

    async def check_connection(self) -> None:
        payload = self._payload('Reply OK', 'Connection test. Reply OK.', None)
        payload['max_completion_tokens'] = 16
        await self._send_async(payload, connection_test=True)

    def _record_attempt(self, attempt: int, started: float, response=None, error=None) -> None:
        usage = {}
        if response is not None:
            try:
                body = response.json()
                raw_usage = body.get("usage", {}) if isinstance(body, dict) else {}
                if isinstance(raw_usage, dict):
                    usage = {key: value for key in ("prompt_tokens", "completion_tokens", "total_tokens")
                             if type(value := raw_usage.get(key)) is int and value >= 0}
            except ValueError:
                pass
        record_stage("provider_attempt", provider=self.name, model=self.model, attempt=attempt,
                     duration_ms=round(max(0, monotonic() - started) * 1000, 3),
                     status="error" if error is not None else "success",
                     **({"error": type(error).__name__} if error is not None else {}),
                     **({"usage": usage} if usage else {}))

    @staticmethod
    def _retryable(error: BaseException) -> bool:
        # Configuration, permission, timeout, 429 and malformed answers never retry.
        return isinstance(error, (httpx.NetworkError, httpx.RemoteProtocolError, LLMUnavailableError))

    def _remaining(self, deadline: float) -> float:
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise LLMTimeoutError("API модели не ответил за отведённое время")
        return remaining

    @staticmethod
    def _raise_transport_error(error: BaseException) -> None:
        if isinstance(error, (TimeoutError, httpx.TimeoutException)):
            raise LLMTimeoutError("API модели не ответил за отведённое время") from error
        if isinstance(error, httpx.RequestError):
            raise LLMUnavailableError("Не удалось подключиться к API модели") from error
        raise error

    async def _send_async(self, payload: dict, *, connection_test: bool = False) -> str:
        deadline = monotonic() + self.timeout
        async with httpx.AsyncClient(timeout=self.timeout, transport=PublicAsyncTransport(),
                                     trust_env=False, follow_redirects=False) as client:
            for attempt in (1, 2):
                if self.permission_check:
                    self.permission_check()
                remaining = self._remaining(deadline)
                started, response = monotonic(), None
                try:
                    response = await asyncio.wait_for(
                        client.post(self.url, headers=self.headers, json=payload,
                                    timeout=self.timeout if attempt == 1 else remaining),
                        timeout=remaining,
                    )
                    answer = self._answer(response, connection_test=connection_test)
                    self._remaining(deadline)
                except BaseException as exc:
                    self._record_attempt(attempt, started, response, exc)
                    if attempt == 1 and self._retryable(exc) and not isinstance(exc, httpx.TimeoutException):
                        continue
                    self._raise_transport_error(exc)
                else:
                    self._record_attempt(attempt, started, response)
                    return answer

    def generate_sync(
        self, prompt: str, *, system_prompt: str, response_format: ResponseFormat = None,
    ) -> str:
        payload = self._payload(prompt, system_prompt, response_format)
        deadline = monotonic() + self.timeout
        with httpx.Client(timeout=self.timeout, transport=PublicSyncTransport(),
                          trust_env=False, follow_redirects=False) as client:
            for attempt in (1, 2):
                if self.permission_check:
                    self.permission_check()
                remaining = self._remaining(deadline)
                started, response = monotonic(), None
                try:
                    response = client.post(self.url, headers=self.headers, json=payload,
                                           timeout=self.timeout if attempt == 1 else remaining)
                    answer = self._answer(response)
                    self._remaining(deadline)
                except BaseException as exc:
                    self._record_attempt(attempt, started, response, exc)
                    if attempt == 1 and self._retryable(exc) and not isinstance(exc, httpx.TimeoutException):
                        continue
                    self._raise_transport_error(exc)
                else:
                    self._record_attempt(attempt, started, response)
                    return answer
