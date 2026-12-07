from pathlib import Path
from uuid import uuid4

import pymupdf
from fastapi import HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.source_file import SourceFile
from app.utils.file_hash import calculate_file_hash


class PdfStorageService:
    """Validate, deduplicate and persist uploaded PDF files."""

    def __init__(self, upload_dir: str | Path, *, max_upload_bytes: int | None = None) -> None:
        self.upload_dir = Path(upload_dir)
        self.max_upload_bytes = max_upload_bytes if max_upload_bytes is not None else getattr(settings, "max_upload_bytes", 50 * 1024 * 1024)

    @staticmethod
    def validate_upload(file: UploadFile) -> str:
        original_name = file.filename or "publication.pdf"
        if Path(original_name).suffix.lower() != ".pdf":
            raise HTTPException(status_code=400, detail="Only PDF files are allowed")
        return original_name.replace("\\", "/").rsplit("/", 1)[-1]

    def validate_content(self, content: bytes) -> None:
        if len(content) > self.max_upload_bytes:
            raise HTTPException(status_code=413, detail="PDF exceeds maximum upload size")
        if not content:
            raise HTTPException(status_code=400, detail="Empty PDF file")
        try:
            with pymupdf.open(stream=content, filetype="pdf") as document:
                if not document.is_pdf or document.is_encrypted or document.needs_pass:
                    raise ValueError("Encrypted or unsupported PDF")
                if document.is_repaired or document.page_count < 1:
                    raise ValueError("Corrupt or empty PDF")
                # Check that every page is readable, without OCR or rendering.
                for page in document:
                    page.get_text()
        except Exception as exc:
            raise HTTPException(status_code=400, detail="Invalid, encrypted or unreadable PDF") from exc

    def save_content(self, content: bytes) -> Path:
        self.validate_content(content)

        self.upload_dir.mkdir(parents=True, exist_ok=True)
        saved_path = self.upload_dir / f"{uuid4()}.pdf"
        with saved_path.open("xb") as output:
            output.write(content)
        return saved_path

    @staticmethod
    async def find_by_hash(
        db: AsyncSession,
        file_hash: str,
    ) -> SourceFile | None:
        result = await db.execute(
            select(SourceFile).where(SourceFile.file_hash == file_hash)
        )
        return result.scalar_one_or_none()

    async def save_upload(
        self,
        db: AsyncSession,
        file: UploadFile,
        *,
        comment: str | None = None,
        fail_on_duplicate: bool = True,
    ) -> tuple[SourceFile, bool]:
        original_name = self.validate_upload(file)
        content = await read_pdf_upload(file, max_upload_bytes=self.max_upload_bytes)

        file_hash = calculate_file_hash(content)
        existing_file = await self.find_by_hash(db, file_hash)
        if existing_file is not None:
            if fail_on_duplicate:
                raise HTTPException(status_code=409, detail="Такой PDF уже загружался")
            return existing_file, True

        saved_path = self.save_content(content)
        source_file = SourceFile(
            file_name=original_name,
            file_path=str(saved_path),
            file_type="application/pdf",
            file_hash=file_hash,
            pdf_quality="text_pdf",
            has_figures=False,
            has_tables=False,
            processing_status="new",
            comment=comment,
        )
        db.add(source_file)
        await db.flush()
        return source_file, False


def _default_storage() -> PdfStorageService:
    return PdfStorageService(settings.upload_dir)


def validate_pdf_upload(file: UploadFile) -> str:
    return PdfStorageService.validate_upload(file)


async def read_pdf_upload(file: UploadFile, *, max_upload_bytes: int | None = None) -> bytes:
    """Read at most the configured limit plus one byte, then verify the PDF."""
    configured_limit = getattr(settings, "max_upload_bytes", 50 * 1024 * 1024)
    limit = min(configured_limit, max_upload_bytes) if max_upload_bytes is not None else configured_limit
    storage = PdfStorageService(settings.upload_dir, max_upload_bytes=limit)
    storage.validate_upload(file)
    content = bytearray()
    while True:
        try:
            chunk = await file.read(min(64 * 1024, storage.max_upload_bytes + 1 - len(content)))
        except (OSError, ValueError) as exc:
            raise HTTPException(status_code=400, detail="Unable to read uploaded PDF") from exc
        if not chunk:
            break
        content.extend(chunk)
        if len(content) > storage.max_upload_bytes:
            raise HTTPException(status_code=413, detail="PDF exceeds maximum upload size")
    result = bytes(content)
    storage.validate_content(result)
    return result


def save_pdf_content(original_name: str, content: bytes) -> Path:
    # Keep the original public signature for existing API callers.
    del original_name
    return _default_storage().save_content(content)


async def find_source_file_by_hash(
    db: AsyncSession,
    file_hash: str,
) -> SourceFile | None:
    return await PdfStorageService.find_by_hash(db, file_hash)


async def save_uploaded_pdf_as_source_file(
    db: AsyncSession,
    file: UploadFile,
    *,
    comment: str | None = None,
    fail_on_duplicate: bool = True,
) -> tuple[SourceFile, bool]:
    return await _default_storage().save_upload(
        db,
        file,
        comment=comment,
        fail_on_duplicate=fail_on_duplicate,
    )
