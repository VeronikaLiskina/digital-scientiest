from dataclasses import replace

import pytest
from cryptography.fernet import Fernet
from pydantic import SecretStr

from app.core.config import settings
from app.services.ai_configuration import (
    AIConfiguration, ExternalTransferDenied, get_ai_configuration, save_ai_configuration,
    require_external_transfer, metadata_transfer_consent,
)
from app.services.llm.base import LLMConfigurationError
from app.services.llm.factory import create_llm_provider


@pytest.fixture(autouse=True)
def private_settings(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "ai_config_path", str(tmp_path / "private" / "ai.json"))
    monkeypatch.setattr(settings, "llm_encryption_key", SecretStr(Fernet.generate_key().decode()))
    monkeypatch.setattr(settings, "external_ai_allowed", False)


def test_ciphertext_and_hot_configuration():
    first = AIConfiguration(api_key="secret-not-in-file", model="model-one", enabled=True, external_transmission_enabled=True)
    save_ai_configuration(first)
    assert "secret-not-in-file" not in __import__("pathlib").Path(settings.ai_config_path).read_text()
    assert get_ai_configuration() == first
    save_ai_configuration(replace(first, model="model-two"))
    assert get_ai_configuration().model == "model-two"


def test_owner_denial_prevents_provider_construction_even_with_key(monkeypatch):
    save_ai_configuration(AIConfiguration(api_key="secret", enabled=True, external_transmission_enabled=True))
    with pytest.raises(ExternalTransferDenied):
        create_llm_provider()


@pytest.mark.parametrize("url", ["https://127.0.0.1/v1", "https://localhost/v1", "http://api.groq.com/openai/v1", "https://api.groq.com.evil.test/openai/v1", "https://api.groq.com/openai/v1?redirect=x"])
def test_api_allowlist_rejects_internal_and_lookalike_urls(url):
    with pytest.raises(LLMConfigurationError):
        save_ai_configuration(AIConfiguration(base_url=url))


def test_metadata_requires_separate_document_permission(monkeypatch):
    monkeypatch.setattr(settings, "external_ai_allowed", True)
    save_ai_configuration(AIConfiguration(api_key="secret", enabled=True, external_transmission_enabled=True, metadata_ai_enabled=True))
    with pytest.raises(ExternalTransferDenied):
        require_external_transfer(metadata=True)
    with metadata_transfer_consent(True):
        assert require_external_transfer(metadata=True).api_key == "secret"
    with pytest.raises(ExternalTransferDenied):
        require_external_transfer(metadata=True)


async def test_existing_provider_checks_revocation_before_network(monkeypatch):
    monkeypatch.setattr(settings, "external_ai_allowed", True)
    config = AIConfiguration(provider="api", base_url="https://api.openai.com/v1", api_key="secret", enabled=True, external_transmission_enabled=True)
    save_ai_configuration(config)
    provider = create_llm_provider()
    save_ai_configuration(replace(config, enabled=False))
    # No transport mock: a successful test must reject before any HTTP request.
    with pytest.raises(ExternalTransferDenied):
        await provider.generate("private text", system_prompt="test")
    with pytest.raises(ExternalTransferDenied):
        provider.generate_sync("private text", system_prompt="test")


async def test_settings_api_never_returns_key_and_disable_clears_it(client):
    response = await client.patch("/api/ai-settings", json={"model":"test-model", "api_key":"super-secret"})
    assert response.status_code == 200
    assert response.json()["key_configured"] is True
    assert "super-secret" not in response.text
    assert "api_key" not in response.json()
    assert "super-secret" not in (await client.get("/api/ai-settings")).text
    assert (await client.patch("/api/ai-settings", json={"model":"other-model"})).json()["key_configured"] is True
    assert (await client.post("/api/ai-settings/disable")).json()["key_configured"] is False
    assert (await client.get('/api/ai-settings')).json()['key_configured'] is False


async def test_settings_api_cannot_override_owner_denial(client):
    assert (await client.patch("/api/ai-settings", json={"model":"test-model", "external_transmission_enabled":True})).status_code == 403
    assert (await client.post("/api/ai-settings/test")).status_code == 403
