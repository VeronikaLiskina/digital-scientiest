from dataclasses import replace

from fastapi import APIRouter, HTTPException

from app.core.config import settings
from app.schemas.ai_settings import AISettingsUpdate
from app.services.ai_configuration import (
    AIConfiguration, ALLOWED_API_URLS, get_ai_configuration, save_ai_configuration, delete_ai_configuration,
    validate_configuration, validate_api_url, ExternalTransferDenied,
)
from app.services.llm.base import LocalLLMError, LLMConfigurationError
from app.services.llm.remote_api import RemoteAPILLMProvider

router = APIRouter(prefix="/ai-settings", tags=["AI settings"])


def _public(config: AIConfiguration) -> dict:
    return {
        **{key: value for key, value in vars(config).items() if key != "api_key"},
        "key_configured": bool(config.api_key),
        "server_external_permission": settings.external_ai_allowed,
        "allowed_api_urls": list(ALLOWED_API_URLS),
        "configured": bool(config.api_key and config.model),
        "connection_ready": bool(settings.external_ai_allowed and config.api_key and config.enabled and config.external_transmission_enabled),
    }


@router.get("")
def read_settings():
    try:
        return _public(get_ai_configuration())
    except LocalLLMError as exc:
        raise HTTPException(503, str(exc)) from exc


def _draft_config(data: AISettingsUpdate) -> AIConfiguration:
    previous = get_ai_configuration()
    values = data.model_dump(exclude={"api_key"})
    values['base_url'] = validate_api_url(values['base_url'])
    if previous.api_key and data.api_key is None and (values['provider'], values['base_url']) != (previous.provider, previous.base_url.rstrip('/')):
        raise LLMConfigurationError('При смене поставщика или адреса введите новый API-ключ')
    values['api_key'] = data.api_key.get_secret_value().strip() if data.api_key is not None else previous.api_key
    config = AIConfiguration(**values)
    validate_configuration(config)
    return config


@router.patch("")
def update_settings(data: AISettingsUpdate):
    try:
        config = _draft_config(data)
        if config.external_transmission_enabled and not settings.external_ai_allowed:
            raise HTTPException(403, "Внешняя передача запрещена владельцем сервера")
        save_ai_configuration(config)
        return _public(config)
    except LocalLLMError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/disable")
def disable_settings():
    try:
        config = replace(get_ai_configuration(), enabled=False, external_transmission_enabled=False,
                         metadata_ai_enabled=False, api_key="")
        save_ai_configuration(config)
        return _public(config)
    except LocalLLMError as exc:
        raise HTTPException(503, str(exc)) from exc


@router.delete("")
def delete_settings():
    try:
        delete_ai_configuration()
        return _public(get_ai_configuration())
    except LocalLLMError as exc:
        raise HTTPException(503, str(exc)) from exc


@router.post("/test")
async def test_settings(data: AISettingsUpdate | None = None):
    # Even a synthetic network probe is blocked while the owner forbids external traffic.
    if not settings.external_ai_allowed:
        raise HTTPException(403, "Проверка API отключена: внешняя передача запрещена")
    try:
        config = _draft_config(data) if data is not None else get_ai_configuration()
        validate_configuration(config)
        def check_permission():
            if not settings.external_ai_allowed:
                raise ExternalTransferDenied('Внешняя передача запрещена')
        provider = RemoteAPILLMProvider(base_url=validate_api_url(config.base_url), api_key=config.api_key,
                                       model=config.model, timeout_seconds=15, max_completion_tokens=16,
                                       permission_check=check_permission)
        await provider.check_connection()
        return {"ok": True, "model": config.model, "message": f"Соединение с моделью {config.model} установлено. Документы не передавались; настройки не изменены."}
    except LocalLLMError as exc:
        raise HTTPException(502, "Проверка API не пройдена. Проверьте ключ, модель и доступность провайдера.") from exc
