from types import SimpleNamespace

import pytest

from app.services.assistant_retrieval_service import AssistantRetrievalService
from app.services.publication_search_service import extract_document_reference
from app.services.reranker_service import RerankerService


@pytest.fixture(autouse=True)
async def prepare_test_database():
    yield


@pytest.mark.parametrize("question", [
    'Что говорится о глубине в статье «Basalt Rift Evolution»?',
    'Какой возраст указан в статье Basalt Rift Evolution? Укажите погрешность.',
])
def test_content_question_resolves_article_in_prepositional_case(question):
    reference = extract_document_reference(question)
    assert reference is not None
    assert reference.title == "basalt rift evolution"
    assert reference.catalog_request is False


@pytest.mark.parametrize("question", [
    "According to the article what is the zircon age?",
    "What do the papers say about basalt age?",
])
def test_ordinary_english_question_is_not_a_fabricated_document_title(question):
    assert extract_document_reference(question) is None


async def test_cross_encoder_can_accept_original_semantic_candidate_without_translation():
    candidates = [
        {"chunk_id": 1, "publication_id": 4, "publication_title": "A coal basin", "text": "The obtained U-Pb date is 187.44 +0.45 -1.60 Ma.", "similarity": 0.81},
        {"chunk_id": 2, "publication_id": 5, "publication_title": "Other study", "text": "A different basin contains volcanic rocks.", "similarity": 0.82},
    ]

    class Repository:
        async def search_chunks(self, **kwargs):
            return candidates

    async def no_external_translation(*args, **kwargs):
        return ""

    # Substitute only the expensive model's scores; the real thresholding and
    # full retrieval orchestration must preserve the useful, reject the other.
    reranker = RerankerService.__new__(RerankerService)
    reranker.min_score = 0.5
    reranker.top_k = 6
    reranker._score_pairs = lambda pairs: [0.92 if "187.44" in p else 0.1 for _, p in pairs]
    service = AssistantRetrievalService(
        repository=Repository(),
        embedding_service=SimpleNamespace(model_name="test", embed_query=lambda _: [0.1]),
        reranker_factory=lambda: reranker,
        query_translator=no_external_translation,
    )
    result = await service.retrieve(question="Каков возраст тонштейна?", source_language="ru", limit=5, min_similarity=0.55)
    assert [r["chunk_id"] for r in result] == [1]
