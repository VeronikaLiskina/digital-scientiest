"""A premature model abstention gets one evidence-grounded second look."""

import json

import pytest

from app.services.assistant_generation_service import AssistantGenerationService
from app.services.llm.base import LLMGenerationError
from app.services.scientific_claims import RemoteClaimVerifier


@pytest.fixture(autouse=True)
async def prepare_test_database():
    # These are pure unit tests; do not reset the shared integration database.
    yield


CHUNKS = [{"chunk_id": 1, "chunk_index": 0, "publication_id": 17,
           "publication_title": "Mineral composition", "similarity": .9,
           "text": "The rocks contain quartz and feldspar."}]
INSUFFICIENT = {"kind": "insufficient", "text": "Недостаточно данных.", "source_ids": []}
SUPPORTED = {"kind": "answer", "text": "Породы содержат кварц и полевой шпат.", "source_ids": ["chunk-1"]}


class Generator:
    def __init__(self, *responses):
        self.responses = responses
        self.prompts = []

    async def generate_answer(self, prompt, **kwargs):
        self.prompts.append(prompt)
        response = self.responses[min(len(self.prompts) - 1, len(self.responses) - 1)]
        if isinstance(response, Exception):
            raise response
        return json.dumps({"blocks": response})


class EvidenceJudge:
    async def generate(self, prompt, **kwargs):
        request = json.loads(prompt)
        return json.dumps({"verdicts": [
            {"claim_id": c["claim_id"], "verdict": "entailment", "evidence_ids": [
                e["evidence_id"] for sid in c["source_ids"]
                for e in request["sources"][sid]["evidence"]]}
            for c in request["claims"]]})


async def answer(model, judge=None):
    return await AssistantGenerationService(model, claim_verifier=RemoteClaimVerifier(judge or EvidenceJudge())).generate(
        question="Каков минеральный состав пород?", expected_language="ru", chunks=CHUNKS,
        conversation=None, detail_percent=100)


async def test_premature_abstention_retries_and_returns_verified_answer():
    model = Generator([INSUFFICIENT], [SUPPORTED])
    result = await answer(model)
    assert result["answer"] == SUPPORTED["text"]
    assert result["sources"][0]["source_id"] == "chunk-1"
    assert len(model.prompts) == 2
    assert CHUNKS[0]["text"] in model.prompts[1]


async def test_genuine_insufficiency_remains_uncited_after_one_second_look():
    model = Generator([INSUFFICIENT])
    result = await answer(model)
    assert result["sources"] == []
    assert result["answer_blocks"][0]["source_ids"] == []
    assert len(model.prompts) == 2


async def test_second_look_does_not_publish_unsupported_claim():
    class RejectingJudge:
        async def generate(self, prompt, **kwargs):
            request = json.loads(prompt)
            return json.dumps({"verdicts": [
                {"claim_id": c["claim_id"], "verdict": "neutral", "evidence_ids": []}
                for c in request["claims"]]})

    unsupported = {**SUPPORTED, "text": "Породы содержат алмазы."}
    model = Generator([INSUFFICIENT], [unsupported])
    result = await answer(model, RejectingJudge())
    assert result["sources"] == []
    assert unsupported["text"] not in result["answer"]
    assert len(model.prompts) == 2


async def test_malformed_second_look_returns_uncited_technical_error():
    model = Generator([INSUFFICIENT], [{"kind": "answer", "text": "Malformed response"}])
    result = await answer(model)
    assert result["sources"] == []
    assert "Malformed response" not in result["answer"]
    assert "техническ" in result["answer"]
    assert len(model.prompts) == 2


async def test_second_look_provider_generation_failure_is_not_insufficient_evidence():
    model = Generator([INSUFFICIENT], LLMGenerationError("Provider rejected request: HTTP 400"))
    with pytest.raises(LLMGenerationError, match="HTTP 400"):
        await answer(model)
    assert len(model.prompts) == 2


async def test_second_look_verifier_format_failure_is_not_insufficient_evidence():
    class MalformedJudge:
        async def generate(self, prompt, **kwargs):
            return '{"verdicts": []}'

    model = Generator([INSUFFICIENT], [SUPPORTED])
    with pytest.raises(LLMGenerationError):
        await answer(model, MalformedJudge())
    assert len(model.prompts) == 2
