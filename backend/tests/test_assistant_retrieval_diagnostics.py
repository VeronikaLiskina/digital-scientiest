import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.api import assistant
from app.services import ai_configuration
from app.services.llm.base import LLMUnavailableError
from app.services.reranker_service import RerankerService
from app.services.publication_search_service import content_search_question


@pytest.fixture(autouse=True)
async def prepare_test_database():
    yield


@pytest.mark.parametrize("publication_id", [11, 13])
@pytest.mark.parametrize("model_answer", ["supported", "insufficient"])
@pytest.mark.parametrize("search_error", [False, True])
async def test_selected_document_survives_empty_relevance_gate(monkeypatch, caplog, publication_id, model_answer, search_error):
    """Removing scoped evidence recovery must lose the answer and its citation."""
    cases = json.loads((Path(__file__).parents[1] / "evaluation/retrieval_presence_regressions.json").read_text(encoding="utf-8"))
    case = next(c for c in cases if c["publication_id"] == publication_id)
    chunk = case["chunk"]
    supported = {
        11: "Песчаники иликтинской свиты относятся к полимиктовым и граувакковым.",
        13: "Между глубиной формирования магм и величиной растяжения коры существует обратная корреляция.",
    }[publication_id]

    async def no_catalog(**kwargs):
        return None

    async def find_article(*args):
        return 1, [SimpleNamespace(id=publication_id)]

    async def allowed(*args, **kwargs):
        return [publication_id]

    class Repository:
        def __init__(self, *args, **kwargs):
            self.publication_ids = kwargs["publication_ids"]
            self.allowed_publication_ids = kwargs["allowed_publication_ids"]

        async def search_chunks(self, **kwargs):
            return [chunk]

        async def document_chunks(self, *, limit):
            return [chunk]

        async def neighboring_chunks(self, *args, **kwargs):
            return [{**chunk, "chunk_id": chunk["chunk_id"] + 1, "text": "BIBLIOGRAPHIC_TAIL_ONLY"}]

    class Model:
        async def rewrite_followup_query(self, question, context):
            if search_error:
                raise LLMUnavailableError("secret-provider-body")
            return content_search_question(question)

        async def translate_search_query(self, *args, **kwargs):
            return ""

        async def generate_answer(self, prompt, **kwargs):
            assert chunk["text"][:100] in prompt
            assert "BIBLIOGRAPHIC_TAIL_ONLY" not in prompt
            if model_answer == "insufficient":
                return json.dumps({"blocks": [{"kind": "insufficient",
                    "text": "Информации недостаточно, загрузите дополнительные публикации.", "source_ids": []}]})
            return json.dumps({"blocks": [{"kind": "answer",
                "text": supported,
                "source_ids": [f'chunk-{chunk["chunk_id"]}']}]})

    monkeypatch.setattr(assistant, "_answer_database_question", no_catalog)
    monkeypatch.setattr(assistant, "search_publications", find_article)
    monkeypatch.setattr(assistant, "eligible_publication_ids", allowed)
    monkeypatch.setattr(assistant, "SemanticSearchRepository", Repository)
    monkeypatch.setattr(assistant, "LocalLLMService", Model)
    monkeypatch.setattr(ai_configuration, "external_transfer_allowed", lambda: True)
    reranker = RerankerService.__new__(RerankerService)
    reranker.min_score, reranker.top_k = .5, 5
    reranker._score_pairs = lambda pairs: [.01] * len(pairs)
    with caplog.at_level("INFO"):
        request = assistant._answer_question(
            question=case["question"],
            db=object(), limit=5, min_similarity=.55, mode="publications",
            embedding_service=SimpleNamespace(model_name="test", embed_query=lambda _: [.1]),
            reranker_service=reranker,
        )
        if search_error and model_answer == "insufficient":
            with pytest.raises(LLMUnavailableError):
                await request
            assert "secret-provider-body" not in caplog.text
            return
        result = await request
    if model_answer == "supported":
        assert [s["publication_id"] for s in result["sources"]] == [publication_id]
        assert result["answer"] == supported
    else:
        assert result["sources"] == []
        assert "найден" in result["answer"].casefold()
        assert "загрузите дополнительные" not in result["answer"].casefold()
    events = [r.assistant_trace for r in caplog.records if hasattr(r, "assistant_trace")]
    assert any(e["stage"] == "relevance_gate" and e["input_count"] == 1 and e["output_count"] == 0 for e in events)
    assert any(e["stage"] == "document_recovery" and e["output_count"] == 1 for e in events)
    assert len({e["trace_id"] for e in events}) == 1
    # Traces contain stage metadata, not article text, prompts or raw answers.
    assert supported not in " ".join(r.message for r in caplog.records)


async def test_reranker_trace_keeps_rejected_scores(monkeypatch, caplog):
    from app.services.assistant_retrieval_service import AssistantRetrievalService
    from app.services.assistant_diagnostics import trace_assistant_request

    chunks = [dict(chunk_id=1, publication_id=11, publication_title="Basalts",
                   text="Basalt magmas", similarity=.95)]

    class Repository:
        async def search_chunks(self, **kwargs):
            return chunks

    async def translate(*args, **kwargs):
        return ""

    reranker = RerankerService.__new__(RerankerService)
    reranker.min_score, reranker.top_k = .5, 5
    reranker._score_pairs = lambda pairs: [.01] * len(pairs)
    service = AssistantRetrievalService(repository=Repository(),
        embedding_service=SimpleNamespace(model_name="test", embed_query=lambda _: [.1]),
        reranker_factory=lambda: reranker, query_translator=translate, reranker_service=reranker)

    @trace_assistant_request
    async def run(**kwargs):
        await service.retrieve(question="Basalt magmas", source_language="en", limit=5, min_similarity=.55)
        return {"sources": []}

    with caplog.at_level("INFO"):
        await run(question="private question")
    events = [r.assistant_trace for r in caplog.records if hasattr(r, "assistant_trace")]
    rejected = next(e for e in events if e["stage"] == "reranker")
    assert rejected["input_count"] == 1 and rejected["output_count"] == 0
    assert rejected["scores"] == [{"chunk_id": 1, "score": .01, "accepted": False}]
    assert "private question" not in caplog.text


async def test_trace_is_closed_on_provider_error_and_does_not_log_provider_message(caplog):
    from app.services.assistant_diagnostics import trace_assistant_request

    @trace_assistant_request
    async def run(**kwargs):
        raise LLMUnavailableError("secret-provider-body")

    with caplog.at_level("INFO"), pytest.raises(LLMUnavailableError):
        await run(question="private question")
    events = [r.assistant_trace for r in caplog.records if hasattr(r, "assistant_trace")]
    assert events[-1]["stage"] == "request_failed"
    assert events[-1]["error"] == "LLMUnavailableError"
    assert "secret-provider-body" not in caplog.text
