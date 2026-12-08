from dataclasses import replace

from fastapi import APIRouter, HTTPException

from app.schemas.ai_settings import AISettingsUpdate
from app.services.ai_configuration import (
    AIConfiguration, ALLOWED_API_URLS, get_project_ai_configuration, save_project_ai_configuration,
    validate_configuration, validate_api_url,
)
from app.services.llm.base import LocalLLMError, LLMConfigurationError
from app.services.llm.remote_api import RemoteAPILLMProvider

router = APIRouter(prefix="/ai-settings", tags=["AI settings"])


def _public(config: AIConfiguration) -> dict:
    return {
        **{key: value for key, value in vars(config).items() if key != "api_key"},
        "key_configured": bool(config.api_key),
        "server_external_permission": True,  # Compatibility with older clients.
        "scope": "project",
        "allowed_api_urls": list(ALLOWED_API_URLS),
        "configured": bool(config.api_key and config.model),
        "connection_ready": bool(config.api_key and config.enabled and config.model),
    }


@router.get("")
def read_settings():
    try:
        return _public(get_project_ai_configuration())
    except LocalLLMError as exc:
        raise HTTPException(503, str(exc)) from exc


def _draft_config(data: AISettingsUpdate) -> AIConfiguration:
    previous = get_project_ai_configuration()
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
        save_project_ai_configuration(config)
        return _public(config)
    except LocalLLMError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/disable")
def disable_settings():
    try:
        config = replace(get_project_ai_configuration(), enabled=False, external_transmission_enabled=False,
                         metadata_ai_enabled=False, api_key="")
        save_project_ai_configuration(config)
        return _public(config)
    except LocalLLMError as exc:
        raise HTTPException(503, str(exc)) from exc


@router.delete("")
def delete_settings():
    try:
        # Persist an empty disabled connection so environment keys cannot reappear.
        config = AIConfiguration()
        save_project_ai_configuration(config)
        return _public(config)
    except LocalLLMError as exc:
        raise HTTPException(503, str(exc)) from exc


@router.post("/test")
async def test_settings(data: AISettingsUpdate | None = None):
    try:
        config = _draft_config(data) if data is not None else get_project_ai_configuration()
        validate_configuration(config)
        provider = RemoteAPILLMProvider(base_url=validate_api_url(config.base_url), api_key=config.api_key,
                                       model=config.model, timeout_seconds=15, max_completion_tokens=16)
        await provider.check_connection()
        return {"ok": True, "model": config.model, "message": f"Соединение с моделью {config.model} установлено. Документы не передавались; настройки не изменены."}
    except LocalLLMError as exc:
        raise HTTPException(502, "Проверка API не пройдена. Проверьте ключ, модель и доступность провайдера.") from exc
