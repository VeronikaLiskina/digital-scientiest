"""Select available managed PDFs, independently of legacy consent and metadata review."""

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.publication import Publication
from app.models.source_file import SourceFile
from app.services.pdf_file_access import resolve_managed_pdf_path
from app.services.assistant_diagnostics import record_stage


async def eligible_publication_ids(db: AsyncSession, *, external: bool = True) -> list[int]:
    statement = (
        select(Publication.id, SourceFile.file_path)
        .outerjoin(SourceFile, SourceFile.id == Publication.source_file_id)
    )
    eligible = []
    excluded = []
    for publication_id, file_path in (await db.execute(statement)).all():
        if not file_path:
            excluded.append({"publication_id": publication_id, "reason": "pdf_not_attached"})
            continue
        try:
            resolve_managed_pdf_path(file_path)
        except HTTPException:
            excluded.append({"publication_id": publication_id, "reason": "pdf_unavailable"})
            continue
        eligible.append(publication_id)
    record_stage("publication_eligibility", eligible_ids=eligible, excluded=excluded)
    return eligible


async def unavailable_document_answer(db: AsyncSession, publication_ids: tuple[int, ...], *, language: str) -> str:
    """Explain catalog presence separately from file availability."""
    rows = (await db.execute(select(SourceFile.file_path).select_from(Publication)
        .outerjoin(SourceFile, SourceFile.id == Publication.source_file_id)
        .where(Publication.id.in_(publication_ids)))).all()
    reasons = set()
    for (file_path,) in rows:
        if not file_path:
            reasons.add("pdf")
        else:
            try:
                resolve_managed_pdf_path(file_path)
            except HTTPException:
                reasons.add("pdf")
    if language == "ru":
        details = []
        if "pdf" in reasons:
            details.append("связанный PDF не прикреплён или недоступен системе")
        return "Публикация найдена в базе, но " + "; ".join(details or ["её материалы сейчас недоступны для ответа"]) + ". Проверьте карточку публикации."
    details = []
    if "pdf" in reasons:
        details.append("the linked PDF is missing or unavailable")
    return "The publication was found in the database, but " + "; ".join(details or ["its materials are unavailable"]) + ". Check its publication record."
