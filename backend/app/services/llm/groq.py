from __future__ import annotations

from typing import Any, Callable
import asyncio
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import math

import httpx

from groq import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AsyncGroq,
    RateLimitError,
)

from app.services.llm.base import (
    LLMConfigurationError,
    LLMGenerationError,
    LLMRateLimitError,
    LLMTimeoutError,
    LLMUnavailableError,
    ResponseFormat,
)
from app.services.llm.access_errors import provider_access_error


class GroqLLMProvider:
    name = "groq"

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        timeout_seconds: int,
        max_completion_tokens: int,
        reasoning_effort: str,
        max_retries: int = 1,
        client: Any | None = None,
        permission_check: Callable[[], None] | None = None,
    ) -> None:
        if not api_key.strip() and client is None:
            raise LLMConfigurationError(
                "Для провайдера Groq не задан GROQ_API_KEY"
            )
        self.model = model
        self.max_completion_tokens = max_completion_tokens
        self.reasoning_effort = reasoning_effort
        self.permission_check = permission_check
        self.max_retries = min(2, max(0, max_retries))
        self.client = client or AsyncGroq(
            api_key=api_key,
            base_url="https://api.groq.com",
            http_client=httpx.AsyncClient(follow_redirects=False),
            timeout=timeout_seconds,
            max_retries=0,  # Every retry must re-check the current permission.
        )

    @staticmethod
    def _retry_after(headers) -> float | None:
        value = headers.get("retry-after")
        if value is None:
            return None
        try:
            delay = float(value)
        except ValueError:
            try:
                until = parsedate_to_datetime(value)
                if until.tzinfo is None:
                    until = until.replace(tzinfo=timezone.utc)
                delay = (until - datetime.now(timezone.utc)).total_seconds()
            except (TypeError, ValueError, OverflowError):
                return None
        return max(0.0, delay) if math.isfinite(delay) and delay <= 30 else None

    async def _completion(self, request):
        for attempt in range(self.max_retries + 1):
            try:
                if self.permission_check:
                    self.permission_check()
                return await self.client.chat.completions.create(**request)
            except RateLimitError as exc:
                delay = self._retry_after(exc.response.headers)
                if delay is None or attempt == self.max_retries:
                    raise
            except APITimeoutError:
                raise  # A full generation timeout must not double the wait.
            except APIConnectionError:
                if attempt == self.max_retries:
                    raise
                delay = float(2 ** attempt)
            except APIStatusError as exc:
                if exc.status_code < 500 or attempt == self.max_retries:
                    raise
                delay = self._retry_after(exc.response.headers)
                if "retry-after" in exc.response.headers and delay is None:
                    raise
                delay = delay if delay is not None else float(2 ** attempt)
            await asyncio.sleep(delay)

    @staticmethod
    def _structured_response_format(schema: ResponseFormat) -> dict | None:
        if schema is None:
            return None
        if not isinstance(schema, dict):
            raise LLMGenerationError(
                "Groq structured output requires a JSON Schema object"
            )
        return {
            "type": "json_schema",
            "json_schema": {
                "name": "digital_scientist_response",
                "strict": True,
                "schema": schema,
            },
        }

    async def generate(
        self,
        prompt: str,
        *,
        system_prompt: str,
        response_format: ResponseFormat = None,
    ) -> str:
        request: dict[str, Any] = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": prompt},
            ],
            "temperature": 0.1,
            "max_completion_tokens": self.max_completion_tokens,
            "reasoning_effort": self.reasoning_effort,
            "reasoning_format": "hidden",
        }
        structured_format = self._structured_response_format(response_format)
        if structured_format is not None:
            request["response_format"] = structured_format

        try:
            completion = await self._completion(request)
        except RateLimitError as exc:
            raise LLMRateLimitError(
                "Лимит Groq временно исчерпан; повторите запрос позже"
            ) from exc
        except APITimeoutError as exc:
            raise LLMTimeoutError(
                "Groq не успел подготовить ответ за отведённое время"
            ) from exc
        except APIConnectionError as exc:
            raise LLMUnavailableError("Не удалось подключиться к Groq") from exc
        except APIStatusError as exc:
            # Provider bodies can repeat private prompts or publication text.
            # Keep exceptions safe for generation retry logs as well as HTTP.
            if exc.status_code in {401, 403}:
                raise provider_access_error(exc.response, body=exc.body) from exc
            if exc.status_code >= 500:
                raise LLMUnavailableError(
                    f"Groq временно недоступен: HTTP {exc.status_code}"
                ) from exc
            raise LLMGenerationError(
                f"Groq отклонил запрос: HTTP {exc.status_code}"
            ) from exc

        try:
            choice = completion.choices[0]
            answer = choice.message.content
        except (AttributeError, IndexError, TypeError) as exc:
            raise LLMGenerationError(
                "Groq вернул ответ в неожиданном формате"
            ) from exc
        if getattr(choice, "finish_reason", None) == "length":
            raise LLMGenerationError("Ответ модели прерван лимитом длины; сократи ответ и заверши JSON")
        if not isinstance(answer, str) or not answer.strip():
            raise LLMGenerationError("Модель вернула пустой ответ")
        return answer.strip()
