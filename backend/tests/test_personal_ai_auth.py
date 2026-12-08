import pytest

from conftest import TestingSessionLocal
from app.core.config import settings
from app.models.user import User
from app.security.passwords import hash_password

pytestmark = [pytest.mark.asyncio, pytest.mark.real_auth]


async def test_real_admin_sessions_share_project_settings_and_enforce_csrf(client):
    async with TestingSessionLocal() as db:
        db.add_all([User(username='alice', role='curator', password_hash=hash_password('test password')),
                    User(username='bob', role='curator', password_hash=hash_password('test password'))])
        await db.commit()
    assert (await client.get('/api/ai-settings')).status_code == 401
    async def login(username):
        response = await client.post('/api/auth/login', json={'username': username, 'password': 'test password'},
                                     headers={'Origin': 'http://localhost:5173'})
        assert response.status_code == 200
        return {'X-CSRF-Token': response.json()['csrf_token'], 'Origin': 'http://localhost:5173'}

    alice = await login('alice')
    assert (await client.patch('/api/ai-settings', json={'model': 'alice-model', 'api_key': 'alice-test-key'})).status_code == 403
    assert (await client.patch('/api/ai-settings', json={'model': 'alice-model', 'api_key': 'alice-test-key'}, headers=alice)).status_code == 200
    assert (await client.delete('/api/ai-settings')).status_code == 403
    bob = await login('bob')
    own = await client.get('/api/ai-settings?user_id=1', headers={'X-User-Id': '1'})
    assert own.status_code == 200 and own.json()['key_configured'] is True
    assert own.json()['model'] == 'alice-model'
    assert 'alice-test-key' not in own.text
    invalid = await client.patch('/api/ai-settings', json={'user_id': 1, 'model': 'bob-model'}, headers=bob)
    assert invalid.status_code == 422
    assert (await client.patch('/api/ai-settings', json={'model': 'bob-model', 'api_key': 'bob-test-key'}, headers=bob)).status_code == 200
    assert (await client.delete('/api/ai-settings', headers=bob)).status_code == 200
    await login('alice')
    assert (await client.get('/api/ai-settings')).json()['key_configured'] is False


async def test_researcher_cannot_access_any_ai_settings_endpoint(client, monkeypatch):
    from app.services.llm.remote_api import RemoteAPILLMProvider

    async def forbidden_probe(*args, **kwargs):
        pytest.fail('A researcher must not send an API connection probe')

    monkeypatch.setattr(settings, 'external_ai_allowed', True)
    monkeypatch.setattr(RemoteAPILLMProvider, 'check_connection', forbidden_probe)
    async with TestingSessionLocal() as db:
        db.add(User(username='researcher', role='researcher', password_hash=hash_password('test password')))
        await db.commit()
    login = await client.post('/api/auth/login', json={'username': 'researcher', 'password': 'test password'},
                              headers={'Origin': 'http://localhost:5173'})
    assert login.status_code == 200
    headers = {'X-CSRF-Token': login.json()['csrf_token'], 'Origin': 'http://localhost:5173'}
    requests = [
        ('GET', '/api/ai-settings', None),
        ('PATCH', '/api/ai-settings', {'model': 'forbidden', 'api_key': 'test-only-key'}),
        ('DELETE', '/api/ai-settings', None),
        ('POST', '/api/ai-settings/disable', None),
        ('POST', '/api/ai-settings/test', {'model': 'forbidden', 'api_key': 'test-only-key'}),
    ]
    for method, path, body in requests:
        response = await client.request(method, path, json=body, headers=headers)
        assert response.status_code == 403, (method, path, response.status_code)
    assert (await client.get('/api/publications')).status_code == 200
