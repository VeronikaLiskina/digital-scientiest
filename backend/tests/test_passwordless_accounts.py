"""Passwordless account selection must retain identities, roles and session checks."""
import pytest
from sqlalchemy import select

from app.models.user import User
from app.security.config import auth_settings
from app.security.passwords import hash_password

pytestmark = [pytest.mark.asyncio, pytest.mark.real_auth]
ORIGIN = {'Origin': 'http://localhost:5173'}


@pytest.fixture(autouse=True)
def all_accounts_mode(monkeypatch):
    monkeypatch.setattr(auth_settings, 'local_login_enabled', True)
    monkeypatch.setattr(auth_settings, 'local_login_username', '')


@pytest.fixture
async def accounts():
    from conftest import TestingSessionLocal
    async with TestingSessionLocal() as db:
        users = [
            User(username='admin', full_name='Администратор', role='curator', password_hash=hash_password('existing password')),
            User(username='scientist', full_name='Научный сотрудник', role='researcher', password_hash=hash_password('existing password')),
            User(username='disabled', role='curator', password_hash='disabled-hash', is_active=False),
        ]
        db.add_all(users)
        await db.commit()
        return {user.username: user.id for user in users}


async def test_selector_lists_only_active_accounts_without_private_fields(client, accounts):
    result = (await client.get('/api/auth/options')).json()
    assert result['local_login_available'] is True
    choices = result['accounts']
    assert {item['username'] for item in choices} == {'admin', 'scientist'}
    assert all(set(item) == {'id', 'username', 'full_name', 'role'} for item in choices)
    assert (await client.get('/api/auth/me')).status_code == 401


@pytest.mark.parametrize(('username', 'role', 'write_status'), [
    ('admin', 'curator', 422), ('scientist', 'researcher', 403),
])
async def test_selected_identity_gets_its_own_role_cookie_and_csrf(client, accounts, username, role, write_status):
    result = await client.post('/api/auth/local-login', json={'user_id': accounts[username]}, headers=ORIGIN)
    assert result.status_code == 200
    data = result.json()
    assert data['user']['username'] == username
    assert data['user']['role'] == role
    assert 'httponly' in result.headers['set-cookie'].lower()
    assert (await client.get('/api/auth/me')).json()['user']['id'] == accounts[username]
    assert (await client.post('/api/authors', json={}, headers={'X-CSRF-Token': data['csrf_token']})).status_code == write_status
    assert (await client.post('/api/auth/logout')).status_code == 403
    assert (await client.post('/api/auth/logout', headers={'X-CSRF-Token': data['csrf_token']})).status_code == 204
    assert (await client.get('/api/auth/me')).status_code == 401


@pytest.mark.parametrize('selection', [None, {}, {'user_id': 0}, {'user_id': -1}])
async def test_selection_is_required_and_must_be_positive(client, accounts, selection):
    result = await client.post('/api/auth/local-login', json=selection, headers=ORIGIN)
    assert result.status_code == 422


@pytest.mark.parametrize('username', ['disabled', 'missing'])
async def test_unknown_or_disabled_account_cannot_be_selected(client, accounts, username):
    result = await client.post('/api/auth/local-login', json={'user_id': accounts.get(username, 99999)}, headers=ORIGIN)
    assert result.status_code == 404
    assert (await client.get('/api/auth/me')).status_code == 401


async def test_account_disabled_after_listing_cannot_login(client, accounts):
    from conftest import TestingSessionLocal
    assert (await client.get('/api/auth/options')).json()['local_login_available']
    async with TestingSessionLocal() as db:
        user = await db.get(User, accounts['scientist'])
        user.is_active = False
        await db.commit()
    assert (await client.post('/api/auth/local-login', json={'user_id': accounts['scientist']}, headers=ORIGIN)).status_code == 404


@pytest.mark.parametrize('origin', [None, 'https://evil.example'])
async def test_account_selection_requires_allowed_origin(client, accounts, origin):
    headers = {'Origin': origin} if origin else {}
    assert (await client.post('/api/auth/local-login', json={'user_id': accounts['admin']}, headers=headers)).status_code == 403


async def test_mode_can_be_turned_off_without_changing_existing_passwords(client, accounts, monkeypatch):
    from conftest import TestingSessionLocal
    async with TestingSessionLocal() as db:
        original_hash = (await db.get(User, accounts['scientist'])).password_hash
    monkeypatch.setattr(auth_settings, 'local_login_enabled', False)
    options = (await client.get('/api/auth/options')).json()
    assert options['local_login_available'] is False
    assert options.get('accounts', []) == []
    assert (await client.post('/api/auth/local-login', json={'user_id': accounts['admin']}, headers=ORIGIN)).status_code == 404
    result = await client.post('/api/auth/login', json={'username': 'scientist', 'password': 'existing password'}, headers=ORIGIN)
    assert result.status_code == 200
    async with TestingSessionLocal() as db:
        user = await db.get(User, accounts['scientist'])
        assert user.password_hash == original_hash
        assert len((await db.scalars(select(User))).all()) == 3
