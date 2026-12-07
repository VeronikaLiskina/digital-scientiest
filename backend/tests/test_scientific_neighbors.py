from app.models.publication import Publication
from app.models.document_chunk import DocumentChunk
from app.repositories.semantic_search_repository import SemanticSearchRepository
from tests.conftest import TestingSessionLocal


async def test_neighbor_context_stays_inside_allowed_publication_and_keeps_real_ids():
    async with TestingSessionLocal() as db:
        allowed = Publication(title="Allowed study")
        denied = Publication(title="Unapproved study")
        db.add_all([allowed, denied])
        await db.flush()
        first = DocumentChunk(publication_id=allowed.id, chunk_index=0, chunk_text="The earlier qualification.", page_number=1)
        seed = DocumentChunk(publication_id=allowed.id, chunk_index=1, chunk_text="The selected result.", page_number=2)
        other = DocumentChunk(publication_id=denied.id, chunk_index=0, chunk_text="Private content.", page_number=1)
        db.add_all([first, seed, other])
        await db.commit()
        repo = SemanticSearchRepository(db, allowed_publication_ids=[allowed.id])
        rows = await repo.neighboring_chunks([{"publication_id": allowed.id, "chunk_id": seed.id, "chunk_index": 1}], limit=2)
        assert [r["chunk_id"] for r in rows] == [first.id]
        assert rows[0]["text"] == "The earlier qualification."
        assert rows[0]["page_number"] == 1
        assert rows[0]["similarity"] == 0.0
        denied_repo = SemanticSearchRepository(db, allowed_publication_ids=[])
        assert await denied_repo.neighboring_chunks([{"publication_id": allowed.id, "chunk_id": seed.id, "chunk_index": 1}], limit=2) == []
