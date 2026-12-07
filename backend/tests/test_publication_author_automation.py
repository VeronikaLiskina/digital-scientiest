import pytest
import fitz


def valid_pdf():
    document = fitz.open()
    document.new_page()
    content = document.tobytes()
    document.close()
    return content


async def test_publication_preserves_only_selected_authors(client):
    created = await client.post("/api/publications", json={"title": "Scientific paper", "author_names": ["John Smith"]})
    assert created.status_code == 201
    assert [a["full_name"] for a in created.json()["authors"]] == ["John Smith"]
    updated = await client.patch(f'/api/publications/{created.json()["id"]}', json={"author_ids": []})
    assert updated.status_code == 200
    assert updated.json()["authors"] == []


async def test_english_author_reuses_russian_record_and_creates_new_foreign_author(client):
    existing = await client.post("/api/authors", json={"full_name": "Веселовский Р.В."})
    assert existing.status_code == 201
    response = await client.post("/api/publications", json={
        "title": "English paper", "author_names": ["R. V. Veselovsky", "John Smith"],
    })
    assert response.status_code == 201
    authors = response.json()["authors"]
    assert any(a["id"] == existing.json()["id"] for a in authors)
    assert any(a["full_name"] == "John Smith" for a in authors)
    assert not any("Veselovsky" in a["full_name"] for a in (await client.get("/api/authors")).json())


async def test_same_surname_with_conflicting_initials_is_not_linked(client):
    first = await client.post("/api/authors", json={"full_name": "Веселовский Р.В."})
    second = await client.post("/api/authors", json={"full_name": "P. A. Veselovsky"})
    assert second.status_code == 201
    assert first.json()["id"] != second.json()["id"]


async def test_import_uses_catalogue_names_and_saved_publication_authors(client, monkeypatch, tmp_path):
    from app.api import publication_imports
    from app.core.config import settings
    from app.services.publication_metadata_models import ExtractedPublicationMetadata
    from app.services import pdf_processing_queue

    monkeypatch.setattr(settings, "upload_dir", str(tmp_path))
    ivanov = (await client.post("/api/authors", json={"full_name": "Иванов А.В."})).json()
    monkeypatch.setattr(publication_imports, "extract_publication_metadata_from_pdf", lambda *_args, **_kwargs:
        ExtractedPublicationMetadata("Reliable article title", 2024, "en", "article", None,
                                     ["Alexei V. Ivanov", "John Smith"], [], [], title_source="pdf"))
    monkeypatch.setattr(pdf_processing_queue.process_pdf_task, "delay", lambda _: type("Task", (), {"id": "test"})())
    batch = await client.post("/api/publication-imports", files={"files": ("paper.pdf", valid_pdf(), "application/pdf")})
    assert batch.status_code == 201
    item = batch.json()["items"][0]
    assert item["extracted_metadata"] is not None, repr(item)
    assert item["verified_authors"] == ["Иванов А.В."]
    assert item["extracted_metadata"]["new_authors"] == ["John Smith"]
    saved = await client.post("/api/publications", json={
        "title": "Reviewed title", "import_item_id": item["id"],
        "author_ids": [ivanov["id"]], "author_names": ["John Smith"],
    })
    assert saved.status_code == 201
    refreshed = await client.get(f'/api/publication-imports/{batch.json()["id"]}')
    result = refreshed.json()["items"][0]
    assert set(result["verified_authors"]) == {"Иванов А.В.", "John Smith"}
    assert result["title"] == "Reviewed title"


async def test_author_can_be_renamed_and_deleted(client):
    author = (await client.post("/api/authors", json={"full_name": "Иванов А.В."})).json()
    assert author["is_required"] is False
    assert (await client.patch(f'/api/authors/{author["id"]}', json={"full_name": "Петров П.П."})).status_code == 200
    assert (await client.delete(f'/api/authors/{author["id"]}')).status_code == 204


async def test_publication_without_selected_authors_stays_empty(client):
    response = await client.post("/api/publications", json={"title": "A paper"})
    assert response.status_code == 201
    assert response.json()["authors"] == []


async def test_unknown_ocr_author_stays_in_review_instead_of_auto_creation(client, monkeypatch, tmp_path):
    from app.api import publication_imports
    from app.core.config import settings
    from app.services.publication_metadata_models import ExtractedPublicationMetadata
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path))
    await client.post("/api/authors", json={"full_name": "Иванов А.В."})
    monkeypatch.setattr(publication_imports, "extract_publication_metadata_from_pdf", lambda *_args, **_kwargs:
        ExtractedPublicationMetadata("Scanned publication", 2024, "en", "article", None,
                                     ["A. V. Ivanov", "Masloyskaya M.N."], [], [], title_source="ocr"))
    batch = await client.post("/api/publication-imports", files={"files": ("scan.pdf", valid_pdf(), "application/pdf")})
    assert batch.status_code == 201
    metadata = batch.json()["items"][0]["extracted_metadata"]
    assert metadata is not None, batch.json()["items"][0]
    assert metadata["new_authors"] == []
    assert metadata["unverified_authors"] == ["Masloyskaya M.N."]
