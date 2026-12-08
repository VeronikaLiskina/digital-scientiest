import pytest
from pypdf import PdfWriter

from app.api import assistant
from app.core.config import settings
from app.models.publication import Publication
from app.models.source_file import SourceFile
from app.models.document_chunk import DocumentChunk
from app.services import assistant_conversation_service
from app.services.publication_eligibility import eligible_publication_ids
from conftest import TestingSessionLocal


@pytest.mark.parametrize("mode", ["publications", "auto"])
async def test_empty_approved_archive_refuses_scientific_answer_before_any_model(client, monkeypatch, mode):
    def no_models(*args, **kwargs):
        pytest.fail("No embedding, rewrite, translation or answer model may receive an unapproved archive")

    # The transfer policy is isolated from corpus admission; no provider runs.
    monkeypatch.setattr(assistant, "get_embedding_service", no_models)
    monkeypatch.setattr(assistant, "LocalLLMService", no_models)
    monkeypatch.setattr(assistant_conversation_service, "LocalLLMService", no_models)
    response = await client.post("/assistant/ask", json={"question": "What mechanisms explain isotope fractionation?", "mode": mode})
    assert response.status_code == 200, response.text
    assert response.json()["answer_origin"] == "internal"
    assert response.json()["sources"] == []


async def test_old_assistant_quotes_are_omitted_from_general_prompt(client, monkeypatch):
    prompts = []

    class GeneralModel:
        async def generate_general_knowledge_answer(self, prompt, **kwargs):
            prompts.append(prompt)
            return "Let's discuss cats."

    monkeypatch.setattr(assistant_conversation_service, "LocalLLMService", GeneralModel)
    async with TestingSessionLocal() as db:
        result = await assistant._answer_question(
            question="Tell me more", mode="general", limit=5, min_similarity=.55, db=db,
            conversation="Пользователь: I like cats.\nАссистент: UNAPPROVED_ARCHIVE_QUOTE\nMORE_PRIVATE_QUOTE",
        )
    assert result["answer_origin"] == "external"
    assert "I like cats" in prompts[0]
    assert "UNAPPROVED_ARCHIVE_QUOTE" not in prompts[0]
    assert "MORE_PRIVATE_QUOTE" not in prompts[0]


@pytest.mark.parametrize("reason", ["missing", "outside", "detached"])
async def test_unapproved_or_unavailable_publications_never_reach_a_model(client, monkeypatch, tmp_path, reason):
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path))
    path = tmp_path / "evidence.pdf"
    if reason == "outside":
        path = tmp_path.parent / f"outside-{tmp_path.name}.pdf"
    if reason != "missing":
        writer = PdfWriter()
        writer.add_blank_page(width=200, height=200)
        writer.write(path)
    async with TestingSessionLocal() as db:
        source = SourceFile(file_name="evidence.pdf", file_path=str(path), file_type="application/pdf")
        db.add(source)
        await db.flush()
        publication = Publication(
            title="Isotope evidence", source_file_id=source.id if reason != "detached" else None,
            review_status="verified",
            external_sharing_allowed=reason != "not_shared",
        )
        db.add(publication)
        await db.commit()
        assert await eligible_publication_ids(db) == []

    def forbidden(*args, **kwargs):
        pytest.fail("Rejected publication reached a model")

    monkeypatch.setattr(assistant, "get_embedding_service", forbidden)
    monkeypatch.setattr(assistant, "LocalLLMService", forbidden)
    response = await client.post("/assistant/ask", json={"question": "Explain isotope fractionation", "mode": "publications"})
    assert response.status_code == 200, response.text
    assert response.json()["answer_origin"] == "internal"
    assert response.json()["sources"] == []


async def test_verified_managed_publication_requires_global_external_permission_before_models(client, monkeypatch, tmp_path):
    from app.services import ai_configuration

    monkeypatch.setattr(settings, "upload_dir", str(tmp_path))
    path = tmp_path / "approved.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.write(path)
    async with TestingSessionLocal() as db:
        source = SourceFile(file_name=path.name, file_path=str(path), file_type="application/pdf")
        db.add(source)
        await db.flush()
        publication = Publication(title="Reviewed isotope evidence", source_file_id=source.id,
                                  review_status="verified", external_sharing_allowed=True)
        db.add(publication)
        await db.commit()
        assert await eligible_publication_ids(db) == [publication.id]

    monkeypatch.setattr(ai_configuration, "external_transfer_allowed", lambda: False)

    def forbidden(*args, **kwargs):
        pytest.fail("Global default-deny must run before any scientific model")

    monkeypatch.setattr(assistant, "get_embedding_service", forbidden)
    monkeypatch.setattr(assistant, "LocalLLMService", forbidden)
    response = await client.post("/assistant/ask", json={"question": "Explain isotope fractionation", "mode": "publications"})
    assert response.status_code == 403, response.text
    assert response.json()["detail"]["code"] == "external_transmission_disabled"


@pytest.mark.parametrize("review_status", ["unreviewed", "needs_review", "verified"])
async def test_scientific_generation_uses_permitted_pdf_without_metadata_approval(client, monkeypatch, tmp_path, review_status):
    import json
    from tests.pilot_archive_fixtures import approve_synthetic_publications

    async with TestingSessionLocal() as db:
        approved = Publication(title="Reviewed mineral evidence")
        excluded = Publication(title="Unapproved mineral evidence")
        db.add_all([approved, excluded])
        await db.commit()
        await approve_synthetic_publications(db, [approved.id], tmp_path, monkeypatch)
        approved.review_status = review_status
        chunk = DocumentChunk(publication_id=approved.id, chunk_index=0,
                              chunk_text="Quartz crystals grow in magma through cooling and crystallization.",
                              embedding=[0.1] * 768, embedding_model="safe-policy", page_number=1)
        db.add(chunk)
        db.add(DocumentChunk(publication_id=excluded.id, chunk_index=0,
                             chunk_text="Quartz crystals UNAPPROVED_DOCUMENT_SECRET.",
                             embedding=[0.1] * 768, embedding_model="safe-policy"))
        await db.commit()
        chunk_id = chunk.id

    prompts = []

    class Embedding:
        model_name = "safe-policy"

        def embed_query(self, text):
            return [0.1] * 768

    class Reranker:
        def rerank(self, question, chunks, *, limit):
            return [{**chunk, "reranker_score": .99} for chunk in chunks[:limit]]

    class Model:
        async def translate_search_query(self, *args, **kwargs):
            return ""

        async def generate_answer(self, prompt, **kwargs):
            prompts.append(prompt)
            return json.dumps({"blocks": [{"kind": "answer", "text": "Quartz crystals grow as magma cools.",
                                            "source_ids": [f"chunk-{chunk_id}"]}]})

    monkeypatch.setattr(assistant, "get_embedding_service", lambda: Embedding())
    monkeypatch.setattr(assistant, "get_reranker_service", lambda: Reranker())
    monkeypatch.setattr(assistant, "LocalLLMService", Model)
    async with TestingSessionLocal() as db:
        result = await assistant._answer_question(
            question="Explain quartz crystals", mode="publications", db=db, limit=5, min_similarity=.55,
            conversation="Пользователь: I study minerals.\nАссистент: STALE_PRIVATE_ARCHIVE_QUOTE\nMORE_PRIVATE_TEXT",
        )
        assert (await db.get(Publication, approved.id)).review_status == review_status
    assert [source["publication_id"] for source in result["sources"]] == [approved.id]
    assert result["sources"][0]["page_number"] == 1
    assert "Quartz crystals grow in magma" in prompts[0]
    assert "UNAPPROVED_DOCUMENT_SECRET" not in prompts[0]
    assert "STALE_PRIVATE_ARCHIVE_QUOTE" not in prompts[0]
    assert "MORE_PRIVATE_TEXT" not in prompts[0]
    assert "I study minerals" in prompts[0]


async def test_replacing_pdf_via_api_clears_approval_even_with_same_patch_reapproval(client, monkeypatch, tmp_path):
    from io import BytesIO

    monkeypatch.setattr(settings, "upload_dir", str(tmp_path))
    source_ids = []
    for width in [200, 201]:
        writer = PdfWriter()
        writer.add_blank_page(width=width, height=200)
        content = BytesIO()
        writer.write(content)
        response = await client.post("/api/source-files/upload", files={"file": (f"synthetic-{width}.pdf", content.getvalue(), "application/pdf")})
        assert response.status_code == 201, response.text
        assert response.json()["pdf_available"] is True
        source_ids.append(response.json()["id"])

    created = await client.post("/api/publications", json={
        "title": "Reviewed original", "source_file_id": source_ids[0],
        "review_status": "verified", "external_sharing_allowed": True,
    })
    assert created.status_code == 201, created.text
    publication_id = created.json()["id"]
    async with TestingSessionLocal() as db:
        assert await eligible_publication_ids(db) == [publication_id]

    changed = await client.patch(f"/api/publications/{publication_id}", json={
        "source_file_id": source_ids[1], "review_status": "verified", "external_sharing_allowed": True,
    })
    assert changed.status_code == 200, changed.text
    assert changed.json()["review_status"] == "needs_review"
    assert changed.json()["external_sharing_allowed"] is False
    async with TestingSessionLocal() as db:
        assert await eligible_publication_ids(db) == [publication_id]
        assert await eligible_publication_ids(db, external=False) == [publication_id]


async def test_legacy_publication_sharing_flag_does_not_exclude_available_pdf(client, monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path))
    path = tmp_path / "legacy.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.write(path)
    async with TestingSessionLocal() as db:
        source = SourceFile(file_name=path.name, file_path=str(path), file_type="application/pdf")
        db.add(source)
        await db.flush()
        publication = Publication(title="Legacy article", source_file_id=source.id, external_sharing_allowed=False)
        db.add(publication)
        await db.commit()
        assert await eligible_publication_ids(db) == [publication.id]


@pytest.mark.parametrize('route', ['with-file', 'existing-upload'])
async def test_new_uploaded_article_is_available_without_manual_metadata_approval(client, monkeypatch, tmp_path, route):
    from io import BytesIO

    monkeypatch.setattr(settings, "upload_dir", str(tmp_path))
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    content = BytesIO()
    writer.write(content)
    if route == 'with-file':
        created = await client.post('/api/publications/with-file',
                                    data={'title': 'New uploaded research article'},
                                    files={'file': ('new-article.pdf', content.getvalue(), 'application/pdf')})
    else:
        upload = await client.post('/api/source-files/upload', files={'file': ('new-article.pdf', content.getvalue(), 'application/pdf')})
        assert upload.status_code == 201
        created = await client.post('/api/publications', json={
            'title': 'New uploaded research article', 'source_file_id': upload.json()['id'],
        })
    assert created.status_code == 201
    assert created.json()['review_status'] == 'unreviewed'
    assert created.json()['external_sharing_allowed'] is True
    async with TestingSessionLocal() as db:
        assert await eligible_publication_ids(db) == [created.json()['id']]
