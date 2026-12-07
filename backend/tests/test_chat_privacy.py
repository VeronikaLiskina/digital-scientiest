"""Chat history stays private to its authenticated owner, including curators."""

import pytest
import pytest_asyncio
from sqlalchemy import select

from app.api import assistant
from app.main import app
from app.models.chat import Chat, ChatMessage
from app.models.user import User
from app.schemas.assistant import AssistantAskRequest, ChatMessageCreate
from app.security.dependencies import current_user
from tests.conftest import TestingSessionLocal


pytestmark = pytest.mark.real_auth


@pytest.mark.parametrize(
    ("schema", "payload"),
    [
        (AssistantAskRequest, {"question": "What is known about this topic?"}),
        (ChatMessageCreate, {"content": "What is known about this topic?"}),
    ],
)
def test_omitted_answer_mode_uses_publication_evidence(schema, payload):
    assert schema(**payload).mode == "publications"


@pytest_asyncio.fixture
async def chat_users():
    async with TestingSessionLocal() as db:
        owner = User(username="chat-owner", password_hash="unused", role="researcher")
        stranger = User(username="chat-stranger", password_hash="unused", role="curator")
        db.add_all([owner, stranger])
        await db.commit()
        return owner, stranger


def authenticate_as(user):
    app.dependency_overrides[current_user] = lambda: user


@pytest.mark.parametrize("stranger_role", ["researcher", "curator"])
async def test_other_users_cannot_list_read_send_or_delete_chat(
    client, chat_users, monkeypatch, stranger_role,
):
    owner, stranger = chat_users
    async with TestingSessionLocal() as db:
        persisted = await db.get(User, stranger.id)
        persisted.role = stranger_role
        await db.commit()
    stranger.role = stranger_role

    async def no_generation(**kwargs):
        pytest.fail("Unauthorized chat access must be rejected before generation")

    monkeypatch.setattr(assistant, "_answer_question", no_generation)
    authenticate_as(owner)
    created = await client.post(
        "/assistant/chats", json={"title": "Private owner chat", "owner_id": stranger.id},
    )
    assert created.status_code == 201, created.text
    chat_id = created.json()["id"]
    async with TestingSessionLocal() as db:
        saved = await db.get(Chat, chat_id)
        # Identity comes from the authenticated user, never a request field.
        assert saved.owner_id == owner.id
        db.add(ChatMessage(chat_id=chat_id, role="user", content="Private conversation"))
        await db.commit()

    authenticate_as(stranger)
    other_chat = await client.post("/assistant/chats", json={"title": "Stranger's own chat"})
    assert other_chat.status_code == 201, other_chat.text
    listed = await client.get("/assistant/chats")
    assert listed.status_code == 200
    assert [chat["id"] for chat in listed.json()] == [other_chat.json()["id"]]
    for method, suffix, payload in [
        ("GET", "", None),
        ("POST", "/messages", {"content": "Try to add a message"}),
        ("DELETE", "", None),
    ]:
        response = await client.request(method, f"/assistant/chats/{chat_id}{suffix}", json=payload)
        assert response.status_code == 404, response.text
        assert "Private" not in response.text

    # Returning to the owner restores the original history, unchanged by attempts.
    authenticate_as(owner)
    reopened = await client.get(f"/assistant/chats/{chat_id}")
    assert reopened.status_code == 200
    assert [message["content"] for message in reopened.json()["messages"]] == ["Private conversation"]
    listed = await client.get("/assistant/chats")
    assert [chat["id"] for chat in listed.json()] == [chat_id]
    assert (await client.delete(f"/assistant/chats/{chat_id}")).status_code == 204
    assert (await client.get(f"/assistant/chats/{chat_id}")).status_code == 404


async def test_unowned_legacy_chats_are_archived_for_every_role(client, chat_users, monkeypatch):
    async with TestingSessionLocal() as db:
        legacy = Chat(title="Legacy private chat")
        db.add(legacy)
        await db.flush()
        db.add(ChatMessage(chat_id=legacy.id, role="user", content="Legacy private text"))
        await db.commit()
        legacy_id = legacy.id

    async def no_generation(**kwargs):
        pytest.fail("Archived chat must never reach generation")

    monkeypatch.setattr(assistant, "_answer_question", no_generation)
    for user in chat_users:
        authenticate_as(user)
        assert (await client.get("/assistant/chats")).json() == []
        assert (await client.get(f"/assistant/chats/{legacy_id}")).status_code == 404
        sent = await client.post(f"/assistant/chats/{legacy_id}/messages", json={"content": "Try legacy"})
        assert sent.status_code == 404
        assert (await client.delete(f"/assistant/chats/{legacy_id}")).status_code == 404

    async with TestingSessionLocal() as db:
        legacy = await db.get(Chat, legacy_id)
        assert legacy is not None
        assert legacy.owner_id is None
        assert (await db.scalars(select(ChatMessage).where(ChatMessage.chat_id == legacy_id))).one().content == "Legacy private text"


async def test_owner_can_send_messages_using_publication_mode_by_default(client, chat_users, monkeypatch):
    modes = []

    async def answer_without_external_requests(**kwargs):
        modes.append(kwargs["mode"])
        return {
            "question": kwargs["question"],
            "answer": "The archive has insufficient information.",
            "sources": [],
            "answer_blocks": [{"text": "The archive has insufficient information.", "source_ids": []}],
            "answer_origin": "internal",
            "catalog": None,
        }

    monkeypatch.setattr(assistant, "_answer_question", answer_without_external_requests)
    authenticate_as(chat_users[0])
    chat_id = (await client.post("/assistant/chats", json={})).json()["id"]
    sent = await client.post(f"/assistant/chats/{chat_id}/messages", json={"content": "Any evidence?"})
    assert sent.status_code == 200, sent.text
    assert sent.json()["assistant_message"]["answer_origin"] == "internal"
    history = await client.get(f"/assistant/chats/{chat_id}")
    assert [message["role"] for message in history.json()["messages"]] == ["user", "assistant"]
    asked = await client.post("/assistant/ask", json={"question": "Any evidence?"})
    assert asked.status_code == 200, asked.text
    assert modes == ["publications", "publications"]


@pytest.mark.parametrize(
    ("method", "path", "payload"),
    [
        ("GET", "/assistant/chats", None),
        ("POST", "/assistant/chats", {}),
        ("GET", "/assistant/chats/123", None),
        ("POST", "/assistant/chats/123/messages", {"content": "Any evidence?"}),
        ("DELETE", "/assistant/chats/123", None),
    ],
)
async def test_anonymous_cannot_access_chat_history(client, method, path, payload):
    response = await client.request(method, path, json=payload)
    assert response.status_code == 401, response.text


async def test_real_logout_and_login_preserve_private_history(client, chat_users):
    from app.security.passwords import hash_password

    password = "chat-test-private-password"
    async with TestingSessionLocal() as db:
        for user in await db.scalars(select(User)):
            user.password_hash = hash_password(password)
        await db.commit()

    client.headers["Origin"] = "http://localhost:5173"

    async def login(username):
        response = await client.post("/api/auth/login", json={"username": username, "password": password})
        assert response.status_code == 200, response.text
        client.headers["X-CSRF-Token"] = response.json()["csrf_token"]

    async def logout():
        response = await client.post("/api/auth/logout")
        assert response.status_code == 204, response.text
        assert (await client.get("/assistant/chats")).status_code == 401

    await login(chat_users[0].username)
    created = await client.post("/assistant/chats", json={"title": "Saved owner history"})
    assert created.status_code == 201, created.text
    chat_id = created.json()["id"]
    async with TestingSessionLocal() as db:
        db.add(ChatMessage(chat_id=chat_id, role="user", content="Private saved message"))
        await db.commit()
    await logout()

    await login(chat_users[1].username)
    assert (await client.get("/assistant/chats")).json() == []
    assert (await client.get(f"/assistant/chats/{chat_id}")).status_code == 404
    assert (await client.delete(f"/assistant/chats/{chat_id}")).status_code == 404
    await logout()

    await login(chat_users[0].username)
    reopened = await client.get(f"/assistant/chats/{chat_id}")
    assert reopened.status_code == 200, reopened.text
    assert [message["content"] for message in reopened.json()["messages"]] == ["Private saved message"]
    assert (await client.delete(f"/assistant/chats/{chat_id}")).status_code == 204
    assert (await client.get(f"/assistant/chats/{chat_id}")).status_code == 404
