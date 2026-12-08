"""Account provisioning uses real sessions, hashes and database constraints."""
import pytest
from sqlalchemy import select

from conftest import TestingSessionLocal
from app.models.user import User
from app.security.passwords import hash_password, verify_password

pytestmark = [pytest.mark.asyncio, pytest.mark.real_auth]
ORIGIN = {"Origin": "http://localhost:5173"}
PAYLOAD = {"username": "scientist", "full_name": "Иван Петров", "password": "science password 123", "role": "researcher"}


async def sign_in(client, role="curator"):
    async with TestingSessionLocal() as db:
        db.add(User(username="manager", role=role, password_hash=hash_password("manager password")))
        await db.commit()
    response = await client.post("/api/auth/login", json={"username": "manager", "password": "manager password"}, headers=ORIGIN)
    assert response.status_code == 200
    return {**ORIGIN, "X-CSRF-Token": response.json()["csrf_token"]}


async def test_created_researcher_can_sign_in_and_has_no_admin_rights(client):
    headers = await sign_in(client)
    created = await client.post("/api/users", json=PAYLOAD, headers=headers)
    assert created.status_code == 201
    user = created.json()
    assert user["username"] == "scientist"
    assert user["full_name"] == "Иван Петров"
    assert user["role"] == "researcher" and user["is_active"] is True
    assert "password" not in created.text
    async with TestingSessionLocal() as db:
        stored = await db.get(User, user["id"])
        assert stored.password_hash != PAYLOAD["password"]
        assert verify_password(PAYLOAD["password"], stored.password_hash)
    listed = await client.get("/api/users")
    assert listed.status_code == 200
    assert user["id"] in {item["id"] for item in listed.json()}
    assert "password" not in listed.text
    await client.post("/api/auth/logout", headers=headers)
    login = await client.post("/api/auth/login", json={"username": "scientist", "password": PAYLOAD["password"]}, headers=ORIGIN)
    assert login.status_code == 200
    assert login.json()["user"]["id"] == user["id"]
    assert (await client.get("/api/publications")).status_code == 200
    staff_headers = {**ORIGIN, "X-CSRF-Token": login.json()["csrf_token"]}
    assert (await client.get("/api/users")).status_code == 403
    assert (await client.post("/api/users", json={**PAYLOAD, "username": "another"}, headers=staff_headers)).status_code == 403
    assert (await client.post("/api/authors", json={"full_name": "An Author"}, headers=staff_headers)).status_code == 403


async def test_anonymous_cannot_list_or_create_users(client):
    assert (await client.get("/api/users")).status_code == 401
    assert (await client.post("/api/users", json=PAYLOAD, headers=ORIGIN)).status_code == 401


async def test_duplicate_username_does_not_replace_password_or_profile(client):
    headers = await sign_in(client)
    first = await client.post("/api/users", json={**PAYLOAD, "username": " scientist "}, headers=headers)
    assert first.status_code == 201
    assert first.json()["username"] == "scientist"
    duplicate = await client.post("/api/users", json={**PAYLOAD, "password": "different password", "full_name": "Другой сотрудник"}, headers=headers)
    assert duplicate.status_code == 409
    async with TestingSessionLocal() as db:
        users = list((await db.scalars(select(User).where(User.username == "scientist"))).all())
        assert len(users) == 1
        assert users[0].full_name == "Иван Петров"
        assert verify_password(PAYLOAD["password"], users[0].password_hash)


@pytest.mark.parametrize("changes", [
    {"username": "   "}, {"username": "two words"}, {"username": "a" * 256},
    {"password": "tiny-secret"}, {"password": " " * 12}, {"password": "s" * 1025},
    {"full_name": "n" * 256}, {"role": "owner"}, {"role": None}, {"is_active": False},
    {"author_id": 1, "is_author": False},
])
async def test_invalid_input_and_role_injection_never_leak_passwords(client, changes):
    headers = await sign_in(client)
    data = {**PAYLOAD, **changes}
    response = await client.post("/api/users", json=data, headers=headers)
    assert response.status_code == 422
    assert data["password"] not in response.text
    listed = await client.get("/api/users")
    assert listed.status_code == 200
    assert [u["username"] for u in listed.json()] == ["manager"]


async def test_user_creation_requires_csrf_and_trusted_origin(client):
    headers = await sign_in(client)
    assert (await client.post("/api/users", json=PAYLOAD, headers=ORIGIN)).status_code == 403
    evil_headers = {**headers, "Origin": "https://evil.example"}
    assert (await client.post("/api/users", json=PAYLOAD, headers=evil_headers)).status_code == 403
    response = await client.post("/api/users", json={"username": "staff", "password": PAYLOAD["password"], "role": "researcher"}, headers=headers)
    assert response.status_code == 201
    assert response.json()["full_name"] is None
