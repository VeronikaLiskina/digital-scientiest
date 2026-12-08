import pytest

from app.api import assistant
from app.models.document_chunk import DocumentChunk
from app.models.publication import Publication
from app.repositories.semantic_search_repository import SemanticSearchRepository
from conftest import TestingSessionLocal
from tests.pilot_archive_fixtures import approve_synthetic_publications


@pytest.mark.parametrize("reason", ["detached", "missing", "not_shared"])
async def test_known_unavailable_document_explains_reason_without_models(client, monkeypatch, tmp_path, reason):
    async with TestingSessionLocal() as db:
        pub = Publication(title="История рифта")
        db.add(pub)
        await db.commit()
        if reason != "detached":
            await approve_synthetic_publications(db, [pub.id], tmp_path, monkeypatch)
            if reason == "not_shared":
                pub.external_sharing_allowed = False
                await db.commit()
            else:
                (tmp_path / f"synthetic-{pub.id}.pdf").unlink()

    def no_models(*args, **kwargs):
        pytest.fail("Unavailable document must not invoke a model")
    monkeypatch.setattr(assistant, "get_embedding_service", no_models)
    monkeypatch.setattr(assistant, "LocalLLMService", no_models)
    response = await client.post("/assistant/ask", json={
        "question": 'Какие результаты приведены в статье «История рифта»?', "mode": "publications"})
    assert response.status_code == 200, response.text
    answer = response.json()["answer"].casefold()
    assert "найден" in answer
    assert "недостаточно информации" not in answer
    assert "загрузите дополнительные" not in answer
    assert ("передач" in answer) if reason == "not_shared" else ("pdf" in answer)


async def test_document_recovery_requires_both_scopes_and_retains_real_citations(client):
    async with TestingSessionLocal() as db:
        db.add_all([Publication(id=11, title="Selected"), Publication(id=13, title="Other")])
        await db.flush()
        db.add_all([DocumentChunk(publication_id=11, chunk_index=0, chunk_text="Selected evidence", page_number=2),
                    DocumentChunk(publication_id=13, chunk_index=0, chunk_text="Other private evidence", page_number=3)])
        await db.commit()
        rows = await SemanticSearchRepository(db, publication_ids=(11, 13), allowed_publication_ids=[11]).document_chunks(limit=5)
        assert [r["publication_id"] for r in rows] == [11]
        assert rows[0]["page_number"] == 2
        assert rows[0]["similarity"] == 0.0
        assert rows[0]["chunk_id"] > 0
        assert await SemanticSearchRepository(db, allowed_publication_ids=[11]).document_chunks(limit=5) == []
        assert await SemanticSearchRepository(db, publication_ids=(11,)).document_chunks(limit=5) == []


@pytest.mark.parametrize("preserve_bibliography", [False, True])
async def test_document_recovery_honors_bibliography_mode(client, preserve_bibliography):
    async with TestingSessionLocal() as db:
        db.add(Publication(id=11, title="Selected"))
        await db.flush()
        db.add_all([
            DocumentChunk(publication_id=11, chunk_index=0,
                chunk_text="[section: Abstract]\nОбзор литературы позволяет сравнить методы исследования."),
            DocumentChunk(publication_id=11, chunk_index=10,
                chunk_text="[section: Заключение]\nУстановлена обратная корреляция. ЛИТЕР АТУР А Иванов И.И. Другие работы."),
            DocumentChunk(publication_id=11, chunk_index=11,
                chunk_text="[section: Заключение]\nПетров П.П. Название другой публикации. 2001."),
        ])
        await db.commit()
        rows = await SemanticSearchRepository(db, publication_ids=(11,), allowed_publication_ids=[11]).document_chunks(
            limit=5, preserve_bibliography=preserve_bibliography)
    assert {r["chunk_index"] for r in rows} == ({0, 10, 11} if preserve_bibliography else {0, 10})
    assert "Установлена обратная корреляция." in rows[0]["text"]
    if not preserve_bibliography:
        assert all("Иванов" not in r["text"] and "Петров" not in r["text"] for r in rows)
