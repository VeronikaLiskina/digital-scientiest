"""Authorship is moderated identity, never an authorization role."""
import asyncio
import pytest
from sqlalchemy import select, text, update
from sqlalchemy.exc import IntegrityError

from conftest import TestingSessionLocal
from app.models.author import Author
from app.models.authorship_claim import AuthorshipClaim
from app.models.publication import Publication
from app.models.source_file import SourceFile
from app.models.user import User
from test_user_management import sign_in, ORIGIN, PAYLOAD
from app.security.config import auth_settings

pytestmark = [pytest.mark.asyncio, pytest.mark.real_auth]


async def author_id(name="Test Author"):
    async with TestingSessionLocal() as db:
        author = Author(full_name=name)
        db.add(author)
        await db.commit()
        return author.id


async def login(client, username="scientist"):
    result = await client.post("/api/auth/login", json={"username": username, "password": PAYLOAD["password"]}, headers=ORIGIN)
    assert result.status_code == 200
    return {**ORIGIN, "X-CSRF-Token": result.json()["csrf_token"]}


async def provision(client, headers, **changes):
    result = await client.post("/api/users", headers=headers, json={**PAYLOAD, "role": "researcher", **changes})
    assert result.status_code == 201, result.text
    return result.json()


async def test_claim_needs_admin_and_confirmed_authorship_gives_no_edit_rights(client):
    admin = await sign_in(client)
    aid = await author_id()
    person = await provision(client, admin)
    staff = await login(client)
    assert (await client.get("/api/profile")).json()["authorship_status"] == "not_author"
    response = await client.post("/api/profile/authorship-claims", json={"author_id": aid}, headers=staff)
    assert response.status_code == 201, response.text
    claim = response.json()
    profile = (await client.get("/api/profile")).json()
    assert profile["authorship_status"] == "pending" and profile["author"] is None
    assert (await client.get("/api/profile/publications")).status_code == 403
    assert (await client.post(f"/api/users/authorship-claims/{claim['id']}/review", json={"decision": "approved"}, headers=staff)).status_code == 403
    admin = await login_manager(client)
    queue = await client.get("/api/users/authorship-claims")
    assert queue.status_code == 200 and queue.json()[0]["user_id"] == person["id"]
    reviewed = await client.post(f"/api/users/authorship-claims/{claim['id']}/review", json={"decision": "approved"}, headers=admin)
    assert reviewed.status_code == 200, reviewed.text
    assert (await client.post(f"/api/users/authorship-claims/{claim['id']}/review", json={"decision": "approved"}, headers=admin)).status_code == 409
    staff = await login(client)
    profile = (await client.get("/api/profile")).json()
    assert profile["authorship_status"] == "confirmed" and profile["author"]["id"] == aid
    assert profile["role"] == "researcher"
    assert (await client.patch("/api/publications/1", json={"title": "hacked"}, headers=staff)).status_code == 403


async def login_manager(client):
    result = await client.post("/api/auth/login", json={"username": "manager", "password": "manager password"}, headers=ORIGIN)
    assert result.status_code == 200
    return {**ORIGIN, "X-CSRF-Token": result.json()["csrf_token"]}


async def test_reject_reason_resubmit_cancel_and_unlink_require_confirmation(client):
    admin = await sign_in(client)
    aid = await author_id()
    await provision(client, admin, is_author=True)
    staff = await login(client)
    assert (await client.get("/api/profile")).json()["authorship_status"] == "unlinked"
    claim = (await client.post("/api/profile/authorship-claims", json={"author_id": aid}, headers=staff)).json()
    admin = await login_manager(client)
    route = f"/api/users/authorship-claims/{claim['id']}/review"
    assert (await client.post(route, json={"decision": "rejected", "reason": " "}, headers=admin)).status_code == 422
    assert (await client.post(route, json={"decision": "rejected", "reason": "Уточните авторство"}, headers=admin)).status_code == 200
    staff = await login(client)
    profile = (await client.get("/api/profile")).json()
    assert profile["authorship_status"] == "rejected" and profile["claim"]["reason"] == "Уточните авторство"
    assert (await client.post("/api/profile/authorship-claims", json={"author_id": aid}, headers=staff)).status_code == 201
    assert (await client.post("/api/profile/authorship-claims", json={"author_id": aid}, headers=staff)).status_code == 409
    assert (await client.patch("/api/profile/authorship", json={"is_author": False}, headers=staff)).status_code == 409
    assert (await client.patch("/api/profile/authorship", json={"is_author": False, "confirm_unlink": True}, headers=staff)).status_code == 200
    assert (await client.get("/api/profile")).json()["authorship_status"] == "not_author"
    assert (await client.patch("/api/profile/authorship", json={"is_author": True}, headers=staff)).status_code == 200
    assert (await client.get("/api/profile")).json()["authorship_status"] == "unlinked"


async def test_admin_role_assignment_rebind_and_duplicate_author_are_atomic(client):
    admin = await sign_in(client)
    aid = await author_id()
    other = await author_id("Other Author")
    person = await provision(client, admin, role="curator", is_author=True, author_id=aid)
    assert person["role"] == "curator" and person["authorship_status"] == "confirmed"
    duplicate = await client.post("/api/users", headers=admin, json={**PAYLOAD, "username": "other", "role": "researcher", "is_author": True, "author_id": aid})
    assert duplicate.status_code == 409
    assert (await client.post("/api/users", headers=admin, json={**PAYLOAD, "username": "missing", "role": "researcher", "is_author": True, "author_id": 987654})).status_code == 404
    changed = await client.patch(f"/api/users/{person['id']}", json={"role": "researcher", "is_author": True, "author_id": other}, headers=admin)
    assert changed.status_code == 200 and changed.json()["author"]["id"] == other
    free = await provision(client, admin, username="other", is_author=True, author_id=aid)
    assert free["author"]["id"] == aid
    assert (await client.patch(f"/api/users/{person['id']}", json={"author_id": aid}, headers=admin)).status_code == 409
    assert (await client.patch("/api/users/1", json={"role": "researcher"}, headers=admin)).status_code == 409


async def test_own_publications_follow_live_catalog_links_and_unlink_preserves_science(client, tmp_path):
    admin = await sign_in(client)
    aid = await author_id()
    person = await provision(client, admin, is_author=True, author_id=aid)
    pdf = tmp_path / "existing-paper.pdf"
    pdf.write_bytes(b"%PDF-1.4\nexisting publication file")
    async with TestingSessionLocal() as db:
        author = await db.get(Author, aid)
        source = SourceFile(file_name=pdf.name, file_path=str(pdf), file_type="pdf", processing_status="completed")
        first = Publication(title="Own work", year=2025, authors=[author], source_file=source)
        second = Publication(title="Someone else's work", authors=[])
        db.add_all([first, second])
        await db.commit()
        first_id, second_id = first.id, second.id
        source_id = source.id
    staff = await login(client)
    listed = (await client.get("/api/profile/publications?author_id=999&user_id=999")).json()
    assert [p["id"] for p in listed] == [first_id]
    admin = await login_manager(client)
    assert (await client.patch(f"/api/publications/{second_id}", json={"author_ids": [aid]}, headers=admin)).status_code == 200
    staff = await login(client)
    assert {p["id"] for p in (await client.get("/api/profile/publications")).json()} == {first_id, second_id}
    assert (await client.patch("/api/profile/authorship", json={"is_author": False}, headers=staff)).status_code == 409
    assert (await client.patch("/api/profile/authorship", json={"is_author": False, "confirm_unlink": True}, headers=staff)).status_code == 200
    async with TestingSessionLocal() as db:
        assert await db.get(Author, aid) is not None
        assert len((await db.scalars(select(Publication).where(Publication.authors.any(Author.id == aid)))).all()) == 2
        await db.delete(await db.get(User, person["id"]))
        await db.commit()
        assert await db.get(Author, aid) is not None
        assert await db.get(Publication, first_id) is not None
        assert await db.get(SourceFile, source_id) is not None
        assert pdf.read_bytes() == b"%PDF-1.4\nexisting publication file"


async def test_self_service_cannot_change_identity_role_or_other_users_and_requires_csrf(client):
    admin = await sign_in(client)
    await provision(client, admin)
    staff = await login(client)
    for data in ({"is_author": True, "role": "curator"}, {"is_author": True, "user_id": 1}, {"is_author": True, "author_id": 1}):
        assert (await client.patch("/api/profile/authorship", json=data, headers=staff)).status_code == 422
    assert (await client.patch("/api/profile/authorship", json={"is_author": True}, headers=ORIGIN)).status_code == 403
    assert (await client.patch("/api/users/1", json={"role": "curator"}, headers=staff)).status_code == 403


async def test_deactivation_revokes_sessions_and_reserves_link_until_admin_unlinks(client):
    admin = await sign_in(client)
    aid = await author_id()
    person = await provision(client, admin, is_author=True, author_id=aid)
    await login(client)
    staff_cookie = client.cookies.get(auth_settings.cookie_name)
    admin = await login_manager(client)
    result = await client.patch(f"/api/users/{person['id']}", json={"is_active": False}, headers=admin)
    assert result.status_code == 200 and result.json()["author"]["id"] == aid
    assert (await client.post("/api/auth/login", json={"username": "scientist", "password": PAYLOAD["password"]}, headers=ORIGIN)).status_code == 401
    assert staff_cookie
    async with TestingSessionLocal() as db:
        from app.models.user import UserSession
        assert not (await db.scalars(select(UserSession).where(UserSession.user_id == person["id"]))).all()
    assert (await client.patch(f"/api/users/{person['id']}", json={"is_author": False}, headers=admin)).status_code == 200
    assert (await provision(client, admin, username="replacement", is_author=True, author_id=aid))["author"]["id"] == aid


async def test_two_simultaneous_approvals_cannot_claim_the_same_author(client):
    admin = await sign_in(client)
    aid = await author_id()
    first = await provision(client, admin)
    second = await provision(client, admin, username="second")
    async with TestingSessionLocal() as db:
        await db.execute(update(User).where(User.id.in_([first["id"], second["id"]])).values(is_author=True))
        claims = [AuthorshipClaim(user_id=uid, author_id=aid, author_name="Test Author") for uid in (first["id"], second["id"])]
        db.add_all(claims)
        await db.commit()
        ids = [claim.id for claim in claims]
    replies = await asyncio.gather(*(client.post(f"/api/users/authorship-claims/{cid}/review", json={"decision": "approved"}, headers=admin) for cid in ids))
    assert sorted(reply.status_code for reply in replies) == [200, 409]
    async with TestingSessionLocal() as db:
        assert len((await db.scalars(select(User.id).where(User.author_id == aid))).all()) == 1
        assert len((await db.scalars(select(AuthorshipClaim.id).where(AuthorshipClaim.status == "approved"))).all()) == 1


async def test_direct_database_writers_cannot_duplicate_links_or_pending_claims(client):
    admin = await sign_in(client)
    aid = await author_id()
    await provision(client, admin, is_author=True, author_id=aid)
    async with TestingSessionLocal() as db:
        db.add(User(username="direct", password_hash="unused", role="researcher", is_author=True, author_id=aid))
        with pytest.raises(IntegrityError):
            await db.commit()
        await db.rollback()
        user = User(username="claims", password_hash="unused", role="researcher", is_author=True)
        db.add(user)
        await db.commit()
        uid = user.id
        db.add_all([AuthorshipClaim(user_id=uid, author_id=aid, author_name="Test Author") for _ in range(2)])
        with pytest.raises(IntegrityError):
            await db.commit()


async def test_admin_rebind_cancels_pending_claim_and_deleted_author_does_not_confirm(client):
    admin = await sign_in(client)
    aid, other = await author_id(), await author_id("Other")
    person = await provision(client, admin)
    staff = await login(client)
    claim = (await client.post("/api/profile/authorship-claims", json={"author_id": aid}, headers=staff)).json()
    admin = await login_manager(client)
    assert (await client.patch(f"/api/users/{person['id']}", json={"is_author": True, "author_id": other}, headers=admin)).status_code == 200
    assert (await client.post(f"/api/users/authorship-claims/{claim['id']}/review", json={"decision": "approved"}, headers=admin)).status_code == 409
    async with TestingSessionLocal() as db:
        await db.delete(await db.get(Author, other))
        await db.commit()
    await login(client)
    profile = (await client.get("/api/profile")).json()
    assert profile["authorship_status"] == "unlinked" and profile["author"] is None
    assert (await client.get("/api/profile/publications")).status_code == 403


async def test_queued_admin_request_cannot_write_after_role_is_revoked(client):
    admin = await sign_in(client)
    async with TestingSessionLocal() as blocker:
        await blocker.execute(text("SELECT pg_advisory_xact_lock(738294061)"))
        request = asyncio.create_task(client.post("/api/users", headers=admin, json={**PAYLOAD, "role": "researcher"}))
        try:
            async with TestingSessionLocal() as observer:
                for _ in range(100):
                    waiting = await observer.scalar(text("SELECT count(*) FROM pg_locks WHERE locktype='advisory' AND objid=738294061 AND NOT granted"))
                    if waiting:
                        break
                    await asyncio.sleep(.02)
                assert waiting, "request did not reach transaction lock"
            await blocker.execute(update(User).where(User.username == "manager").values(role="researcher"))
            await blocker.commit()
            result = await asyncio.wait_for(request, timeout=5)
            assert result.status_code == 403
        finally:
            await blocker.rollback()
            if not request.done():
                request.cancel()
                await asyncio.gather(request, return_exceptions=True)
