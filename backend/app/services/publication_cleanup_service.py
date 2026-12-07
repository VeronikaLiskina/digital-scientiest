"""Publication removal preserves archive originals and reusable catalogue entries."""

from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.publication import Publication
from app.models.source_file import SourceFile


@dataclass(frozen=True, slots=True)
class PublicationCleanupResult:
    source_file_id: int | None
    source_file_path: str | None


async def delete_publication_with_resources(
    db: AsyncSession,
    publication: Publication,
) -> PublicationCleanupResult:
    """Remove publication metadata and its derived chunks only.

    Original PDF bytes, the SourceFile record, processing history and catalogue
    entries remain available for review and reuse. Physical archive removal is
    an explicit maintenance operation, never a side effect of this endpoint.
    """
    source_file_id = publication.source_file_id
    source_file = await db.get(SourceFile, source_file_id) if source_file_id is not None else None
    source_file_path = source_file.file_path if source_file is not None else None
    await db.delete(publication)
    await db.commit()
    return PublicationCleanupResult(source_file_id=source_file_id, source_file_path=source_file_path)
