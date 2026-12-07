"""Select available PDFs with external consent, independently of metadata review."""

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.publication import Publication
from app.models.source_file import SourceFile
from app.services.pdf_file_access import resolve_managed_pdf_path


async def eligible_publication_ids(db: AsyncSession, *, external: bool = True) -> list[int]:
    statement = (
        select(Publication.id, SourceFile.file_path)
        .join(SourceFile, SourceFile.id == Publication.source_file_id)
    )
    if external:
        statement = statement.where(Publication.external_sharing_allowed.is_(True))
    eligible = []
    for publication_id, file_path in (await db.execute(statement)).all():
        try:
            resolve_managed_pdf_path(file_path)
        except HTTPException:
            continue
        eligible.append(publication_id)
    return eligible
