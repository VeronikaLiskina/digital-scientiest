import pytest
from sqlalchemy import delete

from app.api import assistant
from app.models.document_chunk import DocumentChunk
from app.models.publication import Publication
from app.models.source_file import SourceFile
from app.repositories.semantic_search_repository import SemanticSearchRepository
from app.schemas.assistant import AssistantSource
from app.services.assistant_generation_service import build_answer_sources
from conftest import TestingSessionLocal


@pytest.mark.parametrize("allowed", [True, False])
async def test_publication_allowlist_filters_both_retrievers_and_preserves_citations(allowed):
    async with TestingSessionLocal() as db:
        file = SourceFile(file_name="sample.pdf", file_path="uploads/sample.pdf", file_type="pdf", file_hash="a" * 64)
        db.add(file)
        await db.flush()
        selected = Publication(title="Selected geology", status="processed", source_file_id=file.id)
        other = Publication(title="Excluded geology", status="processed")
        db.add_all([selected, other])
        await db.flush()
        for publication in [selected, other]:
            db.add(DocumentChunk(publication_id=publication.id, chunk_index=0,
                                 chunk_text="Geology sample contains quartz crystals.", page_number=7,
                                 embedding=[0.1] * 768, embedding_model="citation-test"))
        await db.commit()
        repository = SemanticSearchRepository(db, allowed_publication_ids=[selected.id] if allowed else [])
        for results in [
            await repository.search_vector_chunks([0.1] * 768, "citation-test"),
            await repository.search_full_text_chunks("quartz crystals"),
            await repository.search_chunks([0.1] * 768, "citation-test", query_text="quartz crystals"),
        ]:
            if not allowed:
                assert results == []
                continue
            assert [row["publication_id"] for row in results] == [selected.id]
            source = AssistantSource(**build_answer_sources(results)[0])
            assert source.page_number == 7
            assert source.source_file_id == file.id
            assert source.source_file_hash == "a" * 64
            assert source.quote == "Geology sample contains quartz crystals."

        scoped = SemanticSearchRepository(db, publication_ids=(other.id,), allowed_publication_ids=[selected.id])
        assert await scoped.search_chunks([0.1] * 768, "citation-test", query_text="quartz crystals") == []
        unrestricted = SemanticSearchRepository(db)
        assert len(await unrestricted.search_vector_chunks([0.1] * 768, "citation-test")) == 2


@pytest.mark.parametrize("page", [None, 0, -1])
def test_unknown_or_invalid_page_is_not_fabricated_in_saved_sources(page):
    source = build_answer_sources([{
        "chunk_id": 9, "chunk_index": 0, "publication_id": 2,
        "publication_title": "Old record", "similarity": 0.8,
        "page_number": page, "text": "Exact original text.",
    }])[0]
    assert source["page_number"] is None
    assert source["quote"] == "Exact original text."
    assert AssistantSource(**source).source_file_id is None


async def test_saved_chat_citation_keeps_quote_and_document_version_after_reindex(client, monkeypatch):
    async with TestingSessionLocal() as db:
        publication = Publication(title="Original publication", status="processed")
        db.add(publication)
        await db.flush()
        chunk = DocumentChunk(publication_id=publication.id, chunk_index=0, chunk_text="Original measured fact.", page_number=3)
        db.add(chunk)
        await db.commit()
        chunk_id, publication_id = chunk.id, publication.id
    sources = build_answer_sources([{
        "chunk_id": chunk_id, "chunk_index": 0, "publication_id": publication_id,
        "publication_title": "Original publication", "similarity": 0.9,
        "page_number": 3, "text": "Original measured fact.",
        "source_file_id": 23, "source_file_hash": "b" * 64,
    }])

    async def fixed_answer(**kwargs):
        return {"question": kwargs["question"], "answer": "Measured fact.", "sources": sources,
                "answer_blocks": [{"text": "Measured fact.", "source_ids": [f"chunk-{chunk_id}"]}],
                "answer_origin": "internal", "catalog": None}

    monkeypatch.setattr(assistant, "_answer_question", fixed_answer)
    chat_id = (await client.post("/assistant/chats", json={})).json()["id"]
    sent = await client.post(f"/assistant/chats/{chat_id}/messages", json={"content": "What was measured?"})
    assert sent.status_code == 200, sent.text
    async with TestingSessionLocal() as db:
        await db.execute(delete(DocumentChunk).where(DocumentChunk.id == chunk_id))
        db.add(DocumentChunk(publication_id=publication_id, chunk_index=0, chunk_text="Changed indexed text."))
        await db.commit()
    reopened = await client.get(f"/assistant/chats/{chat_id}")
    source = reopened.json()["messages"][-1]["sources"][0]
    assert source["chunk_id"] == chunk_id
    assert source["quote"] == "Original measured fact."
    assert source["source_file_hash"] == "b" * 64
    assert source["page_number"] == 3
