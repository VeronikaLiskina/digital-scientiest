from __future__ import annotations

from app.core.config import settings
from app.services.ai_configuration import require_external_transfer, send_guard
from app.services.llm.base import LLMProvider
from app.services.llm.groq import GroqLLMProvider
from app.services.llm.remote_api import RemoteAPILLMProvider
from app.services.llm.ollama import OllamaLLMProvider


def create_http_llm_provider(*, timeout_seconds: int | None = None, metadata: bool = False) -> RemoteAPILLMProvider:
    """Both processes read the shared configuration on every request."""
    config = require_external_transfer(metadata=metadata)
    return RemoteAPILLMProvider(
        base_url=config.base_url, api_key=config.api_key, model=config.model,
        timeout_seconds=timeout_seconds or settings.llm_api_timeout_seconds,
        max_completion_tokens=settings.llm_api_max_completion_tokens,
        request_options={"temperature": 0.1} if config.provider == "groq" else None,
        permission_check=send_guard(config, metadata=metadata),
    )


def create_local_provider() -> OllamaLLMProvider:
    """Explicit diagnostic adapter; never an automatic untested fallback."""
    return OllamaLLMProvider(
        base_url=settings.ollama_base_url, model=settings.ollama_model,
        timeout_seconds=settings.ollama_timeout_seconds, keep_alive=settings.ollama_keep_alive,
        num_ctx=settings.ollama_num_ctx, num_predict=settings.ollama_num_predict,
        num_thread=settings.ollama_num_thread, num_batch=settings.ollama_num_batch,
        use_mmap=settings.ollama_use_mmap,
    )


def create_llm_provider() -> LLMProvider:
    config = require_external_transfer()
    if config.provider == "groq":
        return GroqLLMProvider(
            api_key=config.api_key, model=config.model,
            timeout_seconds=settings.groq_timeout_seconds,
            max_completion_tokens=settings.groq_max_completion_tokens,
            reasoning_effort=settings.groq_reasoning_effort, max_retries=settings.groq_max_retries,
            permission_check=send_guard(config),
        )
    return create_http_llm_provider()
