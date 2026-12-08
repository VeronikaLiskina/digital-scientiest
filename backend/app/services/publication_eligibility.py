"""Select available PDFs with external consent, independently of metadata review."""

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.publication import Publication
from app.models.source_file import SourceFile
from app.services.pdf_file_access import resolve_managed_pdf_path
from app.services.assistant_diagnostics import record_stage


async def eligible_publication_ids(db: AsyncSession, *, external: bool = True) -> list[int]:
    statement = (
        select(Publication.id, SourceFile.file_path, Publication.external_sharing_allowed)
        .outerjoin(SourceFile, SourceFile.id == Publication.source_file_id)
    )
    eligible = []
    excluded = []
    for publication_id, file_path, sharing_allowed in (await db.execute(statement)).all():
        if external and not sharing_allowed:
            excluded.append({"publication_id": publication_id, "reason": "external_sharing_disabled"})
            continue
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
    """Explain catalog presence separately from permission/file availability."""
    rows = (await db.execute(select(Publication.external_sharing_allowed, SourceFile.file_path)
        .outerjoin(SourceFile, SourceFile.id == Publication.source_file_id)
        .where(Publication.id.in_(publication_ids)))).all()
    reasons = set()
    for sharing, file_path in rows:
        if not sharing:
            reasons.add("sharing")
        if not file_path:
            reasons.add("pdf")
        else:
            try:
                resolve_managed_pdf_path(file_path)
            except HTTPException:
                reasons.add("pdf")
    if language == "ru":
        details = []
        if "sharing" in reasons:
            details.append("для неё не разрешена передача материалов во внешний ИИ")
        if "pdf" in reasons:
            details.append("связанный PDF не прикреплён или недоступен системе")
        return "Публикация найдена в базе, но " + "; ".join(details or ["её материалы сейчас недоступны для ответа"]) + ". Проверьте карточку публикации."
    details = []
    if "sharing" in reasons:
        details.append("external AI sharing is not enabled")
    if "pdf" in reasons:
        details.append("the linked PDF is missing or unavailable")
    return "The publication was found in the database, but " + "; ".join(details or ["its materials are unavailable"]) + ". Check its publication record."
