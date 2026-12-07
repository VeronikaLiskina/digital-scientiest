import pytest

from app.core.config import settings
from app.models.source_file import SourceFile
from conftest import TestingSessionLocal
from pdf_fixtures import make_pdf


@pytest.mark.asyncio
async def test_upload_pdf_success(client, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path))
    content = make_pdf()
    response = await client.post("/api/source-files/upload", files={
        "file": ("test_article.pdf", content, "application/pdf"),
    })
    assert response.status_code == 201
    data = response.json()
    assert data["file_name"] == "test_article.pdf"
    assert data["file_type"] == "application/pdf"
    assert data["processing_status"] == "new"
    assert data["has_figures"] is False
    assert data["has_tables"] is False
    assert "file_path" not in data
    assert [path.read_bytes() for path in tmp_path.glob("*.pdf")] == [content]


@pytest.mark.asyncio
async def test_upload_non_pdf_returns_400(client):
    response = await client.post("/api/source-files/upload", files={
        "file": ("notes.txt", b"not a pdf", "text/plain"),
    })
    assert response.status_code == 400
    assert response.json()["detail"] == "Only PDF files are allowed"


@pytest.mark.asyncio
async def test_download_source_file_success(client, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path))
    content = make_pdf()
    uploaded = await client.post("/api/source-files/upload", files={
        "file": ("download_test.pdf", content, "application/pdf"),
    })
    assert uploaded.status_code == 201
    response = await client.get(f"/api/source-files/{uploaded.json()['id']}/download")
    assert response.status_code == 200
    assert response.content == content
    assert "application/pdf" in response.headers["content-type"]
    assert response.headers["content-disposition"].startswith("inline;")
    assert uploaded.json()["pdf_available"] is True


@pytest.mark.asyncio
async def test_download_missing_file_returns_404(client, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path))
    async with TestingSessionLocal() as db:
        source = SourceFile(file_name="missing.pdf", file_path=str(tmp_path / "missing.pdf"),
                            file_type="application/pdf")
        db.add(source)
        await db.commit()
        source_id = source.id
    response = await client.get(f"/api/source-files/{source_id}/download")
    assert response.status_code == 404
    assert response.json()["detail"] == "File not found on server"


@pytest.mark.parametrize("route", ["upload", "extract-metadata"])
@pytest.mark.asyncio
async def test_pdf_routes_reject_corrupt_pdf(client, tmp_path, monkeypatch, route):
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path))
    response = await client.post(f"/api/source-files/{route}", files={
        "file": ("corrupt.pdf", b"%PDF-1.4 corrupt", "application/pdf"),
    })
    assert response.status_code == 400
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("route", ["upload", "extract-metadata"])
@pytest.mark.asyncio
async def test_pdf_routes_enforce_configured_size(client, tmp_path, monkeypatch, route):
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path))
    monkeypatch.setattr(settings, "max_upload_bytes", 100)
    response = await client.post(f"/api/source-files/{route}", files={
        "file": ("oversized.pdf", make_pdf(), "application/pdf"),
    })
    assert response.status_code == 413
    assert list(tmp_path.iterdir()) == []


@pytest.mark.asyncio
async def test_download_and_extraction_reject_outside_path(client, tmp_path, monkeypatch):
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir()
    monkeypatch.setattr(settings, "upload_dir", str(upload_dir))
    secret = tmp_path / "private.pdf"
    secret.write_bytes(make_pdf())
    async with TestingSessionLocal() as db:
        source = SourceFile(file_name="private.pdf", file_path=str(secret), file_type="application/pdf")
        db.add(source)
        await db.commit()
        source_id = source.id
    for method, route in [("get", "download"), ("post", "extract-metadata")]:
        response = await getattr(client, method)(f"/api/source-files/{source_id}/{route}")
        assert response.status_code == 404
        assert str(secret) not in response.text


@pytest.mark.parametrize("route", ["preview", "stored", "batch"])
@pytest.mark.parametrize("allow", [False, True])
@pytest.mark.asyncio
async def test_metadata_transfer_requires_explicit_request_consent(client, tmp_path, monkeypatch, route, allow):
    from app.api import source_files, publication_imports
    from app.services import ai_configuration
    from app.services.ai_configuration import AIConfiguration, ExternalTransferDenied, require_external_transfer
    from app.services.pdf_import import ExtractedPublicationMetadata

    monkeypatch.setattr(settings, "upload_dir", str(tmp_path))
    monkeypatch.setattr(settings, "external_ai_allowed", True)
    monkeypatch.setattr(ai_configuration, "get_ai_configuration", lambda: AIConfiguration(
        enabled=True, external_transmission_enabled=True, metadata_ai_enabled=True,
    ))
    outcomes = []

    def extraction_with_transfer_gate(*args, **kwargs):
        try:
            require_external_transfer(metadata=True)
            outcomes.append(True)
        except ExternalTransferDenied:
            outcomes.append(False)
        return ExtractedPublicationMetadata(title="Temporary metadata test", year=None,
            language="en", publication_type="article", doi=None, authors=[], keywords=[], topics=[])

    monkeypatch.setattr(source_files, "extract_publication_metadata_from_bytes", extraction_with_transfer_gate)
    monkeypatch.setattr(source_files, "extract_publication_metadata_from_pdf", extraction_with_transfer_gate)
    monkeypatch.setattr(publication_imports, "extract_publication_metadata_from_pdf", extraction_with_transfer_gate)
    files = {"file": ("paper.pdf", make_pdf(), "application/pdf")}
    consent = {"allow_external_metadata": "true"} if allow else {}
    if route == "preview":
        response = await client.post("/api/source-files/extract-metadata", files=files, data=consent)
    elif route == "stored":
        uploaded = await client.post("/api/source-files/upload", files=files)
        response = await client.post(f"/api/source-files/{uploaded.json()['id']}/extract-metadata", data=consent)
    else:
        response = await client.post("/api/publication-imports", files={"files": files["file"]}, data=consent)
    assert response.status_code in {200, 201}
    assert outcomes == [allow]
    with pytest.raises(ExternalTransferDenied):
        require_external_transfer(metadata=True)
