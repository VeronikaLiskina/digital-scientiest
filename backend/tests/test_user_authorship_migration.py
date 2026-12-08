"""Upgrade an actual old Alembic schema in the dedicated test database."""
import asyncio
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text

from app.core.config import settings
from app.db.database import Base
from conftest import test_engine, TEST_DATABASE_URL

pytestmark = pytest.mark.asyncio


async def test_upgrade_preserves_accounts_authors_publications_and_pdf_links(monkeypatch):
    assert test_engine.url.database == "digital_scientist_test", "migration check must only use the dedicated test database"
    config = Config(str(Path(__file__).parents[1] / "alembic.ini"))
    config.set_main_option("script_location", str(Path(__file__).parents[1] / "migrations"))
    monkeypatch.setattr(settings, "database_url", TEST_DATABASE_URL)
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.execute(text("DROP TABLE IF EXISTS alembic_version"))
    try:
        await asyncio.to_thread(command.upgrade, config, "d3e4f5a6b7c8")
        async with test_engine.begin() as conn:
            await conn.execute(text("INSERT INTO users (username, password_hash, role, full_name) VALUES ('old-admin', 'unchanged-hash', 'curator', 'Same Name')"))
            await conn.execute(text("INSERT INTO authors (full_name) VALUES ('Same Name')"))
            await conn.execute(text("INSERT INTO source_files (file_name, file_path, file_type, has_figures, has_tables, processing_status) VALUES ('paper.pdf', '/uploads/paper.pdf', 'pdf', false, false, 'completed')"))
            await conn.execute(text("INSERT INTO publications (title, status, source_file_id) VALUES ('Existing paper', 'processed', 1)"))
            await conn.execute(text("INSERT INTO publication_authors (publication_id, author_id) VALUES (1, 1)"))
        await asyncio.to_thread(command.upgrade, config, "head")
        async with test_engine.connect() as conn:
            row = (await conn.execute(text("SELECT username, password_hash, role, is_author, author_id FROM users"))).one()
            assert tuple(row) == ("old-admin", "unchanged-hash", "curator", False, None)
            assert (await conn.execute(text("SELECT title, source_file_id FROM publications"))).one() == ("Existing paper", 1)
            assert (await conn.execute(text("SELECT count(*) FROM publication_authors"))).scalar_one() == 1
            assert (await conn.execute(text("SELECT file_path FROM source_files"))).scalar_one() == "/uploads/paper.pdf"
            assert (await conn.execute(text("SELECT count(*) FROM authorship_claims"))).scalar_one() == 0
            assert (await conn.execute(text("SELECT version_num FROM alembic_version"))).scalar_one() == "e4f5a6b7c8d9"
    finally:
        async with test_engine.begin() as conn:
            await conn.execute(text("DROP TABLE IF EXISTS alembic_version"))
