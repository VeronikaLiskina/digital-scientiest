"""File boundaries use generated PDFs and temporary files only."""

from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.schemas.source_file import SourceFileCreate, SourceFileRead, SourceFileUpdate
from app.services.pdf_storage_service import PdfStorageService
from pdf_fixtures import make_pdf as pdf_bytes


@pytest.fixture(autouse=True)
def prepare_test_database():
    # These are service/route boundary tests; never touch a real archive database.
    yield


@pytest.mark.parametrize("schema", [SourceFileCreate, SourceFileUpdate])
@pytest.mark.parametrize("field,value", [
    ("file_path", "../private.txt"), ("file_hash", "forged"),
    ("processing_status", "processed"), ("processing_task_id", "fake"),
    ("status", "processed"), ("task_id", "fake"),
    ("file_type", "text/plain"), ("pdf_quality", "text_pdf"),
    ("has_figures", True), ("has_tables", True), ("file_name", "private.txt"),
])
def test_human_input_rejects_service_fields(schema, field, value):
    with pytest.raises(ValidationError):
        schema.model_validate({"comment": "Human note", field: value})


def test_human_comment_remains_editable():
    assert SourceFileUpdate(comment="Reviewed").model_dump(exclude_unset=True) == {"comment": "Reviewed"}
    assert SourceFileCreate(comment="Reviewed").model_dump() == {"comment": "Reviewed"}


def test_read_schema_never_exposes_server_path():
    source = SimpleNamespace(id=1, file_name="paper.pdf", file_path="C:/private/archive/paper.pdf",
                             file_type="application/pdf", processing_status="new", has_figures=False,
                             has_tables=False)
    assert "file_path" not in SourceFileRead.model_validate(source).model_dump()


def test_read_schema_reports_pdf_availability_without_disclosing_path(tmp_path, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "upload_dir", str(tmp_path))
    path = tmp_path / "paper.pdf"
    path.write_bytes(pdf_bytes())
    source = SimpleNamespace(id=1, file_name="paper.pdf", file_path=str(path), file_type="application/pdf")
    assert SourceFileRead.model_validate(source).pdf_available is True
    path.unlink()
    assert SourceFileRead.model_validate(source).pdf_available is False


@pytest.mark.parametrize("content", [b"", b"%PDF-1.4\ncorrupt", b"This is not a PDF"])
def test_storage_rejects_empty_or_corrupt_pdf_without_writing(tmp_path, content):
    with pytest.raises(HTTPException) as error:
        PdfStorageService(tmp_path).save_content(content)
    assert error.value.status_code == 400
    assert list(tmp_path.iterdir()) == []


def test_storage_rejects_encrypted_pdf(tmp_path):
    with pytest.raises(HTTPException) as error:
        PdfStorageService(tmp_path).save_content(pdf_bytes(encrypted=True))
    assert error.value.status_code == 400
    assert list(tmp_path.iterdir()) == []


def test_storage_persists_readable_pdf(tmp_path):
    content = pdf_bytes()
    path = PdfStorageService(tmp_path).save_content(content)
    assert path.parent == tmp_path
    assert path.read_bytes() == content


def test_storage_rejects_oversized_pdf_before_writing(tmp_path):
    with pytest.raises(HTTPException) as error:
        PdfStorageService(tmp_path, max_upload_bytes=100).save_content(pdf_bytes())
    assert error.value.status_code == 413
    assert list(tmp_path.iterdir()) == []


@pytest.mark.asyncio
async def test_upload_reader_is_bounded_and_stops_at_limit(tmp_path):
    from app.services.pdf_storage_service import read_pdf_upload

    class BoundedUpload:
        filename = "oversized.pdf"

        def __init__(self):
            self.consumed = 0

        async def read(self, size=-1):
            assert 0 < size <= 64 * 1024
            self.consumed += size
            return b"x" * size

    upload = BoundedUpload()
    with pytest.raises(HTTPException) as error:
        await read_pdf_upload(upload, max_upload_bytes=100)
    assert error.value.status_code == 413
    assert upload.consumed == 101


@pytest.mark.asyncio
async def test_upload_read_error_is_controlled():
    from app.services.pdf_storage_service import read_pdf_upload

    class BrokenUpload:
        filename = "paper.pdf"

        async def read(self, size):
            raise OSError("temporary disk read failure")

    with pytest.raises(HTTPException) as error:
        await read_pdf_upload(BrokenUpload())
    assert error.value.status_code == 400
    assert "disk" not in str(error.value.detail)


@pytest.mark.parametrize("path_kind", ["absolute", "traversal", "windows_traversal"])
def test_resolver_rejects_paths_outside_uploads(tmp_path, path_kind):
    from app.services.pdf_file_access import resolve_managed_pdf_path

    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir()
    outside = tmp_path / "private.pdf"
    outside.write_bytes(b"private")
    path = {"absolute": str(outside), "traversal": "../private.pdf", "windows_traversal": "..\\private.pdf"}[path_kind]
    with pytest.raises(HTTPException) as error:
        resolve_managed_pdf_path(path, upload_dir=upload_dir)
    assert error.value.status_code == 404


def test_resolver_rejects_symlink_escape(tmp_path):
    from app.services.pdf_file_access import resolve_managed_pdf_path

    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir()
    outside = tmp_path / "private.pdf"
    outside.write_bytes(b"private")
    link = upload_dir / "link.pdf"
    try:
        link.symlink_to(outside)
    except OSError:
        pytest.skip("This Windows account cannot create symlinks")
    with pytest.raises(HTTPException) as error:
        resolve_managed_pdf_path(link, upload_dir=upload_dir)
    assert error.value.status_code == 404


def test_resolver_accepts_existing_managed_pdf(tmp_path):
    from app.services.pdf_file_access import resolve_managed_pdf_path

    path = tmp_path / "paper.pdf"
    path.write_bytes(pdf_bytes())
    assert resolve_managed_pdf_path(path, upload_dir=tmp_path) == path.resolve()


@pytest.mark.asyncio
async def test_metadata_only_creation_is_disabled():
    from app.api.source_files import create_source_file

    with pytest.raises(HTTPException) as error:
        await create_source_file(SourceFileCreate(comment="No upload"), db=None)
    assert error.value.status_code == 405


@pytest.mark.asyncio
async def test_source_file_deletion_preserves_original_bytes(tmp_path):
    from app.api.source_files import delete_source_file

    path = tmp_path / "paper.pdf"
    path.write_bytes(pdf_bytes())
    source = SimpleNamespace(file_path=str(path))

    class MetadataSession:
        async def get(self, model, item_id):
            return source

        async def delete(self, value):
            pass

        async def commit(self):
            pass

    await delete_source_file(1, db=MetadataSession())
    assert path.exists()


@pytest.mark.asyncio
async def test_processing_rejects_legacy_outside_path_before_text_extraction(tmp_path, monkeypatch):
    from app.core.config import settings
    from app.services import pdf_processing

    root = tmp_path / "uploads"
    root.mkdir()
    monkeypatch.setattr(settings, "upload_dir", str(root))
    outside = tmp_path / "private.pdf"
    outside.write_bytes(pdf_bytes())
    source = SimpleNamespace(id=1, file_path=str(outside), processing_status="new")
    publication = SimpleNamespace(id=2, status="draft")

    class MetadataSession:
        async def get(self, model, item_id):
            return source if model.__name__ == "SourceFile" else publication

        async def execute(self, query):
            return SimpleNamespace(scalar_one_or_none=lambda: publication)

        async def commit(self):
            pass

        async def rollback(self):
            pass

    async def skip_database_log(**kwargs):
        pass

    def forbidden_extraction(path):
        pytest.fail("A legacy path outside uploads must never be extracted")

    monkeypatch.setattr(pdf_processing, "add_processing_log", skip_database_log)
    monkeypatch.setattr(pdf_processing, "extract_text_blocks", forbidden_extraction)
    with pytest.raises(HTTPException) as error:
        await pdf_processing.process_pdf_file(MetadataSession(), 1, object())
    assert error.value.status_code == 404
    assert source.processing_status == "failed"
