"""Exercise live pilot access boundaries with temporary users and chats only.

Run from backend with an explicit host DATABASE_URL and the local API running.
No publications, PDFs, catalogue entries or AI settings are changed. Credentials,
cookies, CSRF tokens, document text and filesystem paths never enter the report.
"""
from __future__ import annotations

import argparse
import asyncio
from contextlib import AsyncExitStack
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import sys
from uuid import uuid4

import httpx
from fastapi import HTTPException
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.models import Chat, ChatMessage, Publication, SourceFile, User, UserSession
from app.security.config import auth_settings
from app.security.dependencies import token_digest
from app.security.passwords import hash_password
from app.services.pdf_file_access import resolve_managed_pdf_path


class SmokeFailure(Exception):
    pass


async def run(base_url: str, origin: str, report_path: Path) -> dict:
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        raise SmokeFailure("DATABASE_URL must explicitly identify the running pilot database")
    engine = create_async_engine(database_url, echo=False)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    prefix = f"pilot_smoke_{datetime.now(timezone.utc):%Y%m%d}_{uuid4().hex[:12]}"
    report = {"run_id": prefix, "started_at": datetime.now(timezone.utc).isoformat(),
              "checks": [], "archive_mutations": False, "cleanup_complete": False}
    user_ids: list[int] = []
    chat_ids: list[int] = []
    session_ids: list[int] = []

    def check(name: str, passed: bool, **details):
        report["checks"].append({"name": name, "passed": bool(passed), **details})

    def required_status(name: str, response: httpx.Response, expected: int):
        check(name, response.status_code == expected, observed=response.status_code, expected=expected)
        if response.status_code != expected:
            raise SmokeFailure(name)

    async def remember_session(client: httpx.AsyncClient):
        token = client.cookies.get(auth_settings.cookie_name)
        if not token:
            raise SmokeFailure("login did not establish a session cookie")
        async with session_factory() as db:
            session_id = await db.scalar(select(UserSession.id).where(UserSession.token_digest == token_digest(token)))
        if session_id is None:
            raise SmokeFailure("API and smoke database do not share the session record")
        session_ids.append(session_id)

    try:
        async with AsyncExitStack() as stack:
            clients = [await stack.enter_async_context(httpx.AsyncClient(
                base_url=base_url, timeout=30, follow_redirects=False, headers={"Origin": origin},
            )) for _ in range(4)]
            anonymous, researcher_a, researcher_b, curator = clients
            required_status("anonymous_archive_denied", await anonymous.get("/api/authors"), 401)
            required_status("anonymous_assistant_denied", await anonymous.get("/assistant/chats"), 401)

            credentials = []
            async with session_factory() as db:
                for index in (1, 2):
                    password = secrets.token_urlsafe(32)
                    username = f"{prefix}_researcher{index}"
                    user = User(username=username, full_name="Temporary pilot smoke researcher",
                                role="researcher", is_active=True, password_hash=hash_password(password))
                    db.add(user)
                    await db.flush()
                    user_ids.append(user.id)
                    credentials.append({"username": username, "password": password})
                await db.commit()

            for index, (client, credential) in enumerate(zip((researcher_a, researcher_b), credentials), 1):
                response = await client.post("/api/auth/login", json=credential)
                required_status(f"researcher_{index}_login", response, 200)
                client.headers["X-CSRF-Token"] = response.json()["csrf_token"]
                await remember_session(client)
                required_status(f"researcher_{index}_archive_read", await client.get("/api/authors"), 200)
                # Invalid input cannot create a catalogue entry even if the role guard regresses.
                required_status(f"researcher_{index}_catalogue_write_denied", await client.post("/api/authors", json={}), 403)
                required_status(f"researcher_{index}_ai_settings_denied", await client.get("/api/ai-settings"), 403)
                created = await client.post("/assistant/chats", json={"title": f"{prefix}_{index}"})
                required_status(f"researcher_{index}_chat_create", created, 201)
                chat_ids.append(created.json()["id"])

            for index, (client, own_id, other_id) in enumerate((
                (researcher_a, chat_ids[0], chat_ids[1]),
                (researcher_b, chat_ids[1], chat_ids[0]),
            ), 1):
                required_status(f"researcher_{index}_own_chat_read", await client.get(f"/assistant/chats/{own_id}"), 200)
                listed = await client.get("/assistant/chats")
                required_status(f"researcher_{index}_chat_list", listed, 200)
                listed_ids = {chat["id"] for chat in listed.json()}
                check(f"researcher_{index}_chat_list_is_private", own_id in listed_ids and other_id not in listed_ids)
                required_status(f"researcher_{index}_other_chat_read_denied", await client.get(f"/assistant/chats/{other_id}"), 404)
                required_status(f"researcher_{index}_other_chat_send_denied", await client.post(
                    f"/assistant/chats/{other_id}/messages", json={"content": "Temporary isolation check", "mode": "publications"}), 404)
                required_status(f"researcher_{index}_other_chat_delete_denied", await client.delete(f"/assistant/chats/{other_id}"), 404)

            response = await curator.post("/api/auth/local-login")
            required_status("curator_quick_login", response, 200)
            if response.json()["user"]["role"] != "curator":
                raise SmokeFailure("quick login account is not a curator")
            curator.headers["X-CSRF-Token"] = response.json()["csrf_token"]
            await remember_session(curator)
            for index, chat_id in enumerate(chat_ids, 1):
                required_status(f"curator_private_chat_{index}_read_denied", await curator.get(f"/assistant/chats/{chat_id}"), 404)
                required_status(f"curator_private_chat_{index}_send_denied", await curator.post(
                    f"/assistant/chats/{chat_id}/messages", json={"content": "Temporary isolation check", "mode": "publications"}), 404)
                required_status(f"curator_private_chat_{index}_delete_denied", await curator.delete(f"/assistant/chats/{chat_id}"), 404)

            async with session_factory() as db:
                publication_count = await db.scalar(select(func.count(Publication.id)))
                source_hashes = dict((await db.execute(select(SourceFile.id, SourceFile.file_hash))).all())
                document_rows = (await db.execute(select(Publication.id, Publication.title, SourceFile.file_path)
                    .outerjoin(SourceFile, SourceFile.id == Publication.source_file_id)
                    .order_by(Publication.id))).all()
                unavailable = None
                for document in document_rows:
                    try:
                        if document.file_path:
                            resolve_managed_pdf_path(document.file_path)
                            continue
                    except HTTPException:
                        pass
                    unavailable = document
                    break

            response = await curator.post("/assistant/ask", json={"question": "Сколько публикаций загружено?", "mode": "publications"})
            required_status("catalogue_count_request", response, 200)
            answer = response.json()
            numbers = re.findall(r"\d+", answer["answer"])
            check("catalogue_count_matches_sql", numbers == [str(publication_count)] and answer["sources"] == []
                  and answer["answer_origin"] == "internal", database_count=publication_count,
                  returned_count=int(numbers[0]) if len(numbers) == 1 else None)

            response = await curator.post("/assistant/ask", json={"question": "Покажи все публикации", "mode": "publications"})
            required_status("catalogue_list_request", response, 200)
            catalog = response.json().get("catalog") or {}
            check("catalogue_total_matches_sql", catalog.get("total") == publication_count
                  and response.json()["answer_origin"] == "catalog" and response.json()["sources"] == [],
                  database_count=publication_count, returned_total=catalog.get("total"))

            if unavailable is None:
                check("missing_document_has_no_sources", True, skipped="all_existing_pdfs_available")
            else:
                response = await curator.post("/assistant/ask", json={
                    "question": f"Каковы экспериментальные результаты и выводы статьи «{unavailable.title}»?",
                    "mode": "publications",
                })
                required_status("missing_document_request", response, 200)
                strict = response.json()
                check("missing_document_has_no_sources", strict["sources"] == [] and strict["answer_origin"] == "internal"
                      and strict.get("catalog") is None, publication_id=unavailable.id, source_count=len(strict["sources"]))

            response = await curator.get("/api/source-files")
            required_status("source_file_metadata_read", response, 200)
            available = [item for item in response.json() if item.get("pdf_available") and source_hashes.get(item["id"])]
            if not available:
                raise SmokeFailure("no existing managed PDF with a stored hash is available")
            source_id = available[0]["id"]
            digest = hashlib.sha256()
            byte_count = 0
            async with curator.stream("GET", f"/api/source-files/{source_id}/download") as downloaded:
                required_status("existing_pdf_download", downloaded, 200)
                check("existing_pdf_inline", downloaded.headers.get("content-disposition", "").startswith("inline;"))
                async for chunk in downloaded.aiter_bytes():
                    digest.update(chunk)
                    byte_count += len(chunk)
            check("existing_pdf_hash_matches", digest.hexdigest() == source_hashes[source_id], source_file_id=source_id, bytes=byte_count)
            nonexistent_id = max(source_hashes, default=0) + 1_000_000
            required_status("missing_pdf_download_denied", await curator.get(f"/api/source-files/{nonexistent_id}/download"), 404)

            required_status("researcher_logout", await researcher_a.post("/api/auth/logout"), 204)
            required_status("logged_out_archive_denied", await researcher_a.get("/api/authors"), 401)
            required_status("logged_out_identity_denied", await researcher_a.get("/api/auth/me"), 401)
    except Exception as exc:
        report["failure_type"] = type(exc).__name__
        if isinstance(exc, SmokeFailure):
            report["failure_check"] = str(exc)
    finally:
        try:
            async with session_factory() as db:
                if chat_ids:
                    owned_ids = select(Chat.id).where(Chat.id.in_(chat_ids), Chat.owner_id.in_(user_ids))
                    await db.execute(delete(ChatMessage).where(ChatMessage.chat_id.in_(owned_ids)))
                    await db.execute(delete(Chat).where(Chat.id.in_(chat_ids), Chat.owner_id.in_(user_ids)))
                if session_ids:
                    await db.execute(delete(UserSession).where(UserSession.id.in_(session_ids)))
                if user_ids:
                    await db.execute(delete(UserSession).where(UserSession.user_id.in_(user_ids)))
                    await db.execute(delete(User).where(User.id.in_(user_ids), User.username.like(prefix + "%")))
                await db.commit()
                users_left = await db.scalar(select(func.count(User.id)).where(User.id.in_(user_ids)))
                sessions_left = await db.scalar(select(func.count(UserSession.id)).where(UserSession.id.in_(session_ids)))
                chats_left = await db.scalar(select(func.count(Chat.id)).where(Chat.id.in_(chat_ids)))
                report["cleanup_complete"] = users_left == sessions_left == chats_left == 0
        except Exception as exc:
            report["cleanup_error_type"] = type(exc).__name__
        await engine.dispose()
        report["passed"] = not report.get("failure_type") and report["cleanup_complete"] and all(item["passed"] for item in report["checks"])
        report["completed_at"] = datetime.now(timezone.utc).isoformat()
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--origin", default="http://localhost:5173")
    parser.add_argument("--report", type=Path, default=Path(__file__).resolve().parents[2] / "exports/pilot-2026-12-02/api-smoke.json")
    args = parser.parse_args()
    report = asyncio.run(run(args.base_url, args.origin, args.report))
    print(json.dumps({"passed": report["passed"], "checks": len(report["checks"]), "cleanup_complete": report["cleanup_complete"]}))
    raise SystemExit(0 if report["passed"] else 1)


if __name__ == "__main__":
    main()
