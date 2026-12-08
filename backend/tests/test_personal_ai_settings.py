from dataclasses import replace

import pytest
from cryptography.fernet import Fernet
from pydantic import SecretStr

from app.core.config import settings
from app.models.user import User
from app.security.dependencies import current_user
from app.services import ai_configuration as configs
from app.services.llm.factory import create_llm_provider
from app.main import app


@pytest.fixture(autouse=True)
def private_settings(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, 'ai_config_path', str(tmp_path / 'private' / 'ai.json'))
    monkeypatch.setattr(settings, 'llm_encryption_key', SecretStr(Fernet.generate_key().decode()))
    monkeypatch.setattr(settings, 'external_ai_allowed', False)


def act_as(user_id):
    app.dependency_overrides[current_user] = lambda: User(id=user_id, username=f'user-{user_id}', role='curator')


async def test_administrators_manage_the_common_project_connection(client):
    act_as(101)
    response = await client.patch('/api/ai-settings', json={'model': 'model-one', 'api_key': 'alice-secret'})
    assert response.status_code == 200
    assert response.json()['key_configured']
    act_as(202)
    other = await client.get('/api/ai-settings')
    assert other.status_code == 200
    assert other.json()['key_configured'] is True
    assert other.json()['model'] == 'model-one'
    assert (await client.patch('/api/ai-settings', json={'model': 'model-two', 'api_key': 'bob-secret'})).status_code == 200
    act_as(101)
    mine = (await client.get('/api/ai-settings')).json()
    assert mine['model'] == 'model-two'
    assert 'alice-secret' not in str(mine)
    assert (await client.delete('/api/ai-settings')).status_code == 200
    empty = (await client.get('/api/ai-settings')).json()
    assert empty['key_configured'] is False and empty['model'] != 'model-one'
    act_as(202)
    assert (await client.get('/api/ai-settings')).json()['key_configured'] is False


async def test_new_employee_inherits_common_connection_without_exposing_credentials(client):
    configs.save_ai_configuration(configs.AIConfiguration(api_key='legacy-secret'))
    act_as(101)
    response = await client.get('/api/ai-settings')
    assert response.status_code == 200
    assert response.json()['key_configured'] is True
    assert 'legacy-secret' not in response.text
    with configs.ai_account_scope(101):
        assert configs.get_ai_configuration().api_key == 'legacy-secret'


async def test_saving_common_connection_replaces_current_admin_personal_override(client):
    with configs.ai_account_scope(101):
        configs.save_ai_configuration(configs.AIConfiguration(api_key='old-key', model='personal'))
    act_as(101)
    response = await client.patch('/api/ai-settings', json={'model': 'project', 'api_key': 'project-key', 'enabled': True})
    assert response.status_code == 200
    for account_id in (101, 202):
        with configs.ai_account_scope(account_id):
            assert configs.get_ai_configuration().model == 'project'
            assert configs.get_ai_configuration().api_key == 'project-key'


async def test_url_switch_does_not_reuse_previous_providers_key(client):
    act_as(101)
    assert (await client.patch('/api/ai-settings', json={'model': 'first', 'api_key': 'private-groq-key'})).status_code == 200
    response = await client.patch('/api/ai-settings', json={
        'provider': 'api', 'base_url': 'https://api.openai.com/v1', 'model': 'other',
    })
    assert response.status_code == 422
    assert (await client.get('/api/ai-settings')).json()['model'] == 'first'


async def test_validation_errors_do_not_echo_keys(client):
    act_as(101)
    secret = 'do-not-echo-this-' * 300
    response = await client.patch('/api/ai-settings', json={'model': 'test', 'api_key': secret})
    assert response.status_code == 422
    assert secret not in response.text


def test_account_providers_hot_switch_and_check_the_same_owner(monkeypatch):
    monkeypatch.setattr(settings, 'external_ai_allowed', True)
    first = configs.AIConfiguration(api_key='alice-key', model='one', enabled=True, external_transmission_enabled=True)
    with configs.ai_account_scope(101):
        configs.save_ai_configuration(first)
        old = create_llm_provider()
        assert old.model == 'one'
        configs.save_ai_configuration(replace(first, model='two'))
        assert create_llm_provider().model == 'two'
        with pytest.raises(configs.ExternalTransferDenied):
            old.permission_check()
    with configs.ai_account_scope(202):
        assert configs.get_ai_configuration().api_key == ''
        configs.save_ai_configuration(replace(first, api_key='bob-key', model='bob-model'))
    with configs.ai_account_scope(101):
        assert create_llm_provider().model == 'two'
        configs.delete_ai_configuration()
        with pytest.raises(configs.ExternalTransferDenied):
            create_llm_provider()


async def test_connection_probe_uses_draft_without_saving_or_archive_content(client, monkeypatch):
    from app.services.llm.remote_api import RemoteAPILLMProvider
    calls = []

    async def check(provider, *args, **kwargs):
        calls.append((provider.model, provider.headers['Authorization'], args))
        return 'OK'

    monkeypatch.setattr(RemoteAPILLMProvider, 'generate', check)
    monkeypatch.setattr(RemoteAPILLMProvider, 'check_connection', check, raising=False)
    monkeypatch.setattr(settings, 'external_ai_allowed', True)
    act_as(101)
    await client.patch('/api/ai-settings', json={'model': 'old', 'api_key': 'old-key'})
    response = await client.post('/api/ai-settings/test', json={
        'provider': 'api', 'base_url': 'https://models.example/v1', 'model': 'draft-model', 'api_key': 'draft-key',
    })
    assert response.status_code == 200
    assert calls == [('draft-model', 'Bearer draft-key', ())]
    assert (await client.get('/api/ai-settings')).json()['model'] == 'old'


async def test_legacy_server_denial_does_not_block_draft_probe(client, monkeypatch):
    from app.services.llm.remote_api import RemoteAPILLMProvider
    calls = []
    async def probe(provider, *args, **kwargs):
        calls.append(provider.model)
    monkeypatch.setattr(RemoteAPILLMProvider, 'check_connection', probe)
    act_as(101)
    assert (await client.post('/api/ai-settings/test', json={'model': 'draft', 'api_key': 'draft-key'})).status_code == 200
    assert calls == ['draft']


async def test_translation_cache_is_separate_for_each_account_and_model(monkeypatch):
    from app.api.assistant import _translate_search_query
    from app.services.local_llm_service import LocalLLMService
    calls = []
    async def translate(service, question, **kwargs):
        calls.append(configs.get_ai_configuration().model)
        return 'translated ' + str(len(calls))
    monkeypatch.setattr(LocalLLMService, '__init__', lambda *args, **kwargs: None)
    monkeypatch.setattr(LocalLLMService, 'translate_search_query', translate)
    with configs.ai_account_scope(101):
        configs.save_ai_configuration(configs.AIConfiguration(model='alice-one'))
        first = await _translate_search_query('один вопрос', source_language='ru')
        assert await _translate_search_query('один вопрос', source_language='ru') == first
        configs.save_ai_configuration(configs.AIConfiguration(model='alice-two'))
        assert await _translate_search_query('один вопрос', source_language='ru') != first
    with configs.ai_account_scope(202):
        assert await _translate_search_query('один вопрос', source_language='ru') != first
    assert calls == ['alice-one', 'alice-two', configs.AIConfiguration().model]
