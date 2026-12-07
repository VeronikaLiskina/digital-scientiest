"""Synthetic, explicitly reviewed PDFs for mocked assistant pipeline tests."""

import hashlib

import pytest_asyncio
from pypdf import PdfWriter
from sqlalchemy import text

from app.core.config import settings
from app.db.database import Base
from app.models.publication import Publication
from app.models.source_file import SourceFile
from app.services import ai_configuration
from conftest import TestingSessionLocal, test_engine


async def approve_synthetic_publications(db, publication_ids, tmp_path, monkeypatch):
    # These tests replace providers/retrievers, while admission and the global
    # permission check remain real and operate on explicitly approved fixtures.
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path))
    monkeypatch.setattr(settings, "external_ai_allowed", True)
    monkeypatch.setattr(ai_configuration, "get_ai_configuration", lambda: ai_configuration.AIConfiguration(
        enabled=True, external_transmission_enabled=True,
    ))
    for publication_id in publication_ids:
        path = tmp_path / f"synthetic-{publication_id}.pdf"
        writer = PdfWriter()
        writer.add_blank_page(width=200, height=200)
        writer.write(path)
        source = SourceFile(file_name=path.name, file_path=str(path), file_type="application/pdf",
                            file_hash=hashlib.sha256(path.read_bytes()).hexdigest())
        db.add(source)
        await db.flush()
        publication = await db.get(Publication, publication_id)
        publication.source_file_id = source.id
        publication.review_status = "verified"
        publication.external_sharing_allowed = True
    await db.commit()


@pytest_asyncio.fixture
async def eligible_archive_db(monkeypatch, tmp_path):
    async with test_engine.begin() as conn:
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    try:
        async with TestingSessionLocal() as db:
            publication_ids = [1, 2, 3, 7, 42, 52, 99]
            db.add_all(Publication(id=publication_id, title=f"Synthetic document {publication_id}")
                       for publication_id in publication_ids)
            await db.commit()
            await approve_synthetic_publications(db, publication_ids, tmp_path, monkeypatch)
            yield db
    finally:
        async with test_engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
