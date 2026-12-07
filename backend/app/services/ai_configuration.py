"""Encrypted runtime configuration isolated by authenticated account.

No archive content or credentials are sent merely by loading configuration.
The server-side external_ai_allowed switch is an independent approval gate.
"""
from __future__ import annotations

import json
import os
import tempfile
import hashlib
import ipaddress
import re
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
import httpx

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import settings
from app.services.llm.base import LLMConfigurationError

ALLOWED_API_URLS = (
    "https://api.groq.com/openai/v1",
    "https://api.openai.com/v1",
    "https://openrouter.ai/api/v1",
)
_metadata_consent = ContextVar("explicit_metadata_consent", default=False)
_account_id: ContextVar[int | None] = ContextVar("ai_account_id", default=None)


class ExternalTransferDenied(LLMConfigurationError):
    pass


@dataclass(frozen=True)
class AIConfiguration:
    provider: str = "groq"
    base_url: str = ALLOWED_API_URLS[0]
    model: str = "openai/gpt-oss-120b"
    api_key: str = field(default="", repr=False)
    enabled: bool = False
    external_transmission_enabled: bool = False
    metadata_ai_enabled: bool = False


def validate_api_url(url: str) -> str:
    try:
        if re.search(r'[\x00-\x20\\]', url):
            raise ValueError()
        parsed = httpx.URL(url.rstrip('/'))
        host = parsed.host.rstrip('.')
        if parsed.scheme != 'https' or not host or parsed.userinfo or parsed.query or parsed.fragment:
            raise ValueError()
        if host == 'localhost' or host.endswith(('.localhost', '.local', '.internal')) or '.' not in host and ':' not in host:
            raise ValueError()
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            if not re.fullmatch(r'[A-Za-z0-9.-]+', host):
                raise ValueError()
        else:
            if not address.is_global or getattr(address, 'ipv4_mapped', None) and not address.ipv4_mapped.is_global:
                raise ValueError()
        return str(parsed).rstrip('/')
    except (ValueError, httpx.InvalidURL):
        raise LLMConfigurationError('Укажите публичный HTTPS-адрес API без логина, параметров и фрагмента') from None


def _cipher() -> Fernet:
    try:
        return Fernet(settings.llm_encryption_key.get_secret_value().encode("ascii"))
    except (ValueError, UnicodeError) as exc:
        raise LLMConfigurationError("На сервере не настроен ключ шифрования настроек ИИ") from exc


def _config_path() -> Path:
    owner = _account_id.get()
    base = Path(settings.ai_config_path)
    # Legacy shared settings remain available only to non-web diagnostics.
    return base if owner is None else base.parent / 'accounts' / f'{owner}.json'


@contextmanager
def ai_account_scope(user_id: int):
    if not isinstance(user_id, int) or isinstance(user_id, bool) or user_id <= 0:
        raise LLMConfigurationError('Не удалось определить владельца настроек ИИ')
    token = _account_id.set(user_id)
    try:
        yield
    finally:
        _account_id.reset(token)


def get_ai_configuration() -> AIConfiguration:
    path = _config_path()
    if not path.exists():
        if _account_id.get() is not None:
            return AIConfiguration()  # Never inherit shared or environment keys.
        provider = settings.llm_provider
        return AIConfiguration(
            provider=provider,
            base_url=ALLOWED_API_URLS[0] if provider == "groq" else settings.llm_api_base_url,
            model=settings.groq_model if provider == "groq" else settings.llm_api_model,
            api_key=(settings.groq_api_key if provider == "groq" else settings.llm_api_key).get_secret_value(),
        )
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        encrypted = data.pop("encrypted_api_key", "")
        key = _cipher().decrypt(encrypted.encode("ascii")).decode("utf-8") if encrypted else ""
        config = AIConfiguration(api_key=key, **data)
        validate_api_url(config.base_url)
        return config
    except (OSError, ValueError, TypeError, InvalidToken, UnicodeError) as exc:
        raise LLMConfigurationError("Не удалось прочитать защищённые настройки ИИ") from exc


def validate_configuration(config: AIConfiguration) -> None:
    validate_api_url(config.base_url)
    if config.provider not in {"groq", "openai", "openrouter", "api"} or not config.model.strip():
        raise LLMConfigurationError("Укажите API-провайдера и модель")
    if config.provider == "groq" and config.base_url != ALLOWED_API_URLS[0]:
        raise LLMConfigurationError("Для Groq разрешён только официальный адрес")
    if config.api_key and (not config.api_key.isascii() or any(ord(char) <= 32 or ord(char) == 127 for char in config.api_key)):
        raise LLMConfigurationError('API-ключ содержит недопустимые символы')


def save_ai_configuration(config: AIConfiguration) -> None:
    validate_configuration(config)
    data = {key: value for key, value in vars(config).items() if key != "api_key"}
    data["encrypted_api_key"] = _cipher().encrypt(config.api_key.encode()).decode("ascii") if config.api_key else ""
    path = _config_path()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, temporary = tempfile.mkstemp(prefix=".ai-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as target:
            json.dump(data, target, ensure_ascii=False)
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def delete_ai_configuration() -> None:
    if _account_id.get() is None:
        raise LLMConfigurationError('Удаление доступно только для личного подключения')
    _config_path().unlink(missing_ok=True)


def external_transfer_allowed() -> bool:
    config = get_ai_configuration()
    return settings.external_ai_allowed and config.enabled and config.external_transmission_enabled


def connection_cache_identity() -> tuple[str, ...]:
    config = get_ai_configuration()
    fingerprint = hashlib.sha256(json.dumps(vars(config), sort_keys=True).encode()).hexdigest()
    return (str(_account_id.get()), fingerprint)


def require_external_transfer(*, metadata: bool = False) -> AIConfiguration:
    config = get_ai_configuration()
    if not (settings.external_ai_allowed and config.enabled and config.external_transmission_enabled):
        raise ExternalTransferDenied("Внешняя передача данных отключена. Доступны каталог и локальный поиск.")
    if metadata and not (config.metadata_ai_enabled and _metadata_consent.get()):
        raise ExternalTransferDenied("Для анализа метаданных нет отдельного разрешения на передачу этого PDF")
    validate_api_url(config.base_url)
    return config


def send_guard(config: AIConfiguration, *, metadata: bool = False):
    owner = _account_id.get()
    def check():
        if _account_id.get() != owner or require_external_transfer(metadata=metadata) != config:
            raise ExternalTransferDenied("Настройки ИИ изменились. Повторите запрос с текущими разрешениями.")
    return check


@contextmanager
def metadata_transfer_consent(allowed: bool):
    token = _metadata_consent.set(allowed)
    try:
        yield
    finally:
        _metadata_consent.reset(token)
