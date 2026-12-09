import pytest
from sqlalchemy import select

from app.db.database import get_db
from app.models.user import User
from app.security.passwords import hash_password

pytestmark = [pytest.mark.asyncio, pytest.mark.real_auth]


@pytest.fixture(autouse=True)
def isolate_login_limiter(monkeypatch):
    from collections import OrderedDict
    from app.security import rate_limit
    monkeypatch.setattr(rate_limit, '_failures', OrderedDict())


async def add_user(role='researcher', active=True):
    from conftest import TestingSessionLocal
    async with TestingSessionLocal() as db:
        db.add(User(username='test-user', password_hash=hash_password('correct password'), role=role, is_active=active, full_name='Test Person', position='Researcher'))
        await db.commit()


async def login(client):
    return await client.post('/api/auth/login', json={'username': 'test-user', 'password': 'correct password'}, headers={'Origin': 'http://localhost:5173'})


async def test_authentication_and_csrf(client):
    assert (await client.get('/api/auth/me')).status_code == 401
    await add_user()
    assert (await client.post('/api/auth/login', json={'username': 'test-user', 'password': 'wrong'}, headers={'Origin': 'http://localhost:5173'})).status_code == 401
    assert (await client.post('/api/auth/login', json={'username': 'test-user', 'password': 'correct password'}, headers={'Origin': 'https://evil.example'})).status_code == 403
    response = await login(client)
    assert response.status_code == 200
    assert response.json()['user']['full_name'] == 'Test Person'
    assert response.json()['user']['position'] == 'Researcher'
    assert response.json()['user']['laboratory_id'] is None
    token = response.json()['csrf_token']
    assert 'httponly' in response.headers['set-cookie'].lower()
    assert (await client.get('/api/auth/me')).json()['user']['role'] == 'researcher'
    assert (await client.post('/api/auth/logout')).status_code == 403
    assert (await client.post('/api/auth/logout', headers={'X-CSRF-Token': token})).status_code == 204
    assert (await client.get('/api/auth/me')).status_code == 401


async def test_researcher_cannot_mutate_or_read_processing_logs(client):
    await add_user()
    token = (await login(client)).json()['csrf_token']
    assert (await client.get('/api/processing-logs')).status_code == 403
    assert (await client.post('/api/authors', json={}, headers={'X-CSRF-Token': token})).status_code == 403


async def test_disabled_user_cannot_login(client):
    await add_user(active=False)
    assert (await login(client)).status_code == 401



async def test_disabled_and_expired_sessions_are_rejected(client):
    from datetime import datetime, timedelta, timezone
    from conftest import TestingSessionLocal
    from app.models.user import UserSession
    await add_user()
    assert (await login(client)).status_code == 200
    async with TestingSessionLocal() as db:
        user = await db.scalar(select(User).where(User.username == 'test-user'))
        user.is_active = False
        await db.commit()
    assert (await client.get('/api/auth/me')).status_code == 401
    async with TestingSessionLocal() as db:
        user = await db.scalar(select(User).where(User.username == 'test-user'))
        user.is_active = True
        session = await db.scalar(select(UserSession).where(UserSession.user_id == user.id))
        session.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        await db.commit()
    assert (await client.get('/api/auth/me')).status_code == 401


async def test_curator_write_requires_csrf(client):
    await add_user(role='curator')
    token = (await login(client)).json()['csrf_token']
    assert (await client.post('/api/authors', json={})).status_code == 403
    assert (await client.post('/api/authors', json={}, headers={'X-CSRF-Token': token})).status_code == 422


async def test_bad_origin_and_invalid_input_are_rejected(client):
    assert (await client.post('/api/auth/login', json={'username': '', 'password': 'x'}, headers={'Origin': 'http://localhost:5173'})).status_code == 422
    for origin in ('null', 'http://localhost:5173.evil.example', 'http://localhost:5173/'):
        assert (await client.post('/api/auth/login', json={'username': 'test-user', 'password': 'wrong'}, headers={'Origin': origin})).status_code == 403


async def test_non_ascii_csrf_is_rejected(client):
    await add_user(role='curator')
    await login(client)
    response = await client.post('/api/auth/logout', headers=[(b'X-CSRF-Token', b'\xff')])
    assert response.status_code == 403


async def test_login_is_throttled_after_repeated_bad_passwords(client):
    await add_user()
    for _ in range(5):
        response = await client.post('/api/auth/login', json={'username': 'test-user', 'password': 'bad'}, headers={'Origin': 'http://localhost:5173'})
        assert response.status_code == 401
    assert (await login(client)).status_code == 429


async def test_local_login_is_disabled_by_default(client, monkeypatch):
    from app.security.config import auth_settings
    monkeypatch.setattr(auth_settings, 'local_login_enabled', False)
    options = await client.get('/api/auth/options')
    assert options.json()['local_login_available'] is False
    assert (await client.post('/api/auth/local-login', headers={'Origin': 'http://localhost:5173'})).status_code == 404


async def test_local_login_uses_only_configured_active_account(client, monkeypatch):
    from app.security.config import auth_settings
    monkeypatch.setattr(auth_settings, 'local_login_enabled', True)
    monkeypatch.setattr(auth_settings, 'local_login_username', 'test-user')
    await add_user(role='curator')
    options = (await client.get('/api/auth/options')).json()
    assert options['local_login_available'] is True
    assert options['display_name'] == 'Test Person'
    assert (await client.post('/api/auth/local-login', headers={'Origin': 'https://evil.example'})).status_code == 403
    result = await client.post('/api/auth/local-login', json={'username': 'someone-else'}, headers={'Origin': 'http://localhost:5173'})
    assert result.status_code == 200
    assert result.json()['user']['username'] == 'test-user'
    assert (await client.get('/api/auth/me')).status_code == 200
    assert (await client.post('/api/auth/logout', headers={'X-CSRF-Token': result.json()['csrf_token']})).status_code == 204
    assert (await client.get('/api/auth/me')).status_code == 401
    from conftest import TestingSessionLocal
    async with TestingSessionLocal() as db:
        user = await db.scalar(select(User).where(User.username == 'test-user'))
        user.is_active = False
        await db.commit()
    assert (await client.get('/api/auth/options')).json()['local_login_available'] is False
    assert (await client.post('/api/auth/local-login', headers={'Origin': 'http://localhost:5173'})).status_code == 404

