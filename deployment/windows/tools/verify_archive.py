"""Verify restored scientific records and PDF content without AI/API calls."""
import asyncio
import hashlib
import json
import sys
from pathlib import Path
from sqlalchemy import func, select, text
from app.db.database import async_session_maker
from app.models import Author, DocumentChunk, Publication, SourceFile, User, UserSession
from app.services.pdf_file_access import resolve_managed_pdf_path


async def main():
    manifest_path = Path(sys.argv[1] if len(sys.argv) > 1 else '/transfer/manifest.json')
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    expected = manifest['database_counts']
    async with async_session_maker() as db:
        await db.execute(text('SET TRANSACTION READ ONLY'))
        observed = {model.__tablename__: await db.scalar(select(func.count()).select_from(model))
                    for model in (Author, DocumentChunk, Publication, SourceFile, User, UserSession)}
        expected_tables = dict(expected)
        expected_tables['user_sessions'] = expected_tables.pop('sessions')
        if any(observed[key] != expected_tables[key] for key in observed):
            raise SystemExit('Restored database counts do not match backup manifest.')
        revision = await db.scalar(text('SELECT version_num FROM alembic_version'))
        if revision != manifest['database_revision']:
            raise SystemExit('Restored database revision does not match backup manifest.')
        missing, changed = [], []
        for source in (await db.scalars(select(SourceFile))).all():
            try:
                path = resolve_managed_pdf_path(Path(source.file_path))
                digest = hashlib.sha256(path.read_bytes()).hexdigest()
            except Exception:
                missing.append(source.id)
                continue
            if source.file_hash and digest != source.file_hash:
                changed.append(source.id)
        result = {'counts': observed, 'revision': revision,
                  'missing_pdf_ids': missing, 'changed_pdf_ids': changed}
        print(json.dumps(result), flush=True)
        if missing or changed:
            raise SystemExit('PDF verification failed; see IDs above.')


asyncio.run(main())
