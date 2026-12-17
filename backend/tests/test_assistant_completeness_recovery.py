"""Severely partial answers get one repair without losing verified evidence."""
import json

import pytest

from app.services.assistant_generation_service import AssistantGenerationService
from app.services.llm.base import LLMGenerationError, LLMRateLimitError
from app.services.scientific_claims import RemoteClaimVerifier


@pytest.fixture(autouse=True)
async def prepare_test_database():
    yield


CHUNKS = [{"chunk_id": 1, "chunk_index": 0, "publication_id": 17,
           "publication_title": "Mineral composition", "similarity": .9,
           "text": "The rocks contain quartz. The rocks contain feldspar. The rocks contain mica."}]
QUARTZ = "The rocks contain quartz."
FELDSPAR = "The rocks contain feldspar."
MICA = "The rocks contain mica."
BAD = ["The rocks contain diamonds.", "The rocks contain gold."]


def block(text):
    return {"kind": "answer", "text": text, "source_ids": ["chunk-1"]}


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
        data = json.loads(prompt)
        return json.dumps({"verdicts": [
            {"claim_id": c["claim_id"], "verdict": "neutral" if c["text"] in BAD else "entailment",
             "evidence_ids": [] if c["text"] in BAD else [
                 e["evidence_id"] for sid in c["source_ids"] for e in data["sources"][sid]["evidence"]]}
            for c in data["claims"]]})


async def answer(model, judge=None):
    return await AssistantGenerationService(model, claim_verifier=RemoteClaimVerifier(judge or EvidenceJudge())).generate(
        question="What minerals occur in the rocks?", expected_language="en", chunks=CHUNKS,
        conversation=None, detail_percent=100)


async def test_majority_rejection_repairs_answer_with_all_checks_intact():
    model = Generator([block(QUARTZ), *map(block, BAD)], list(map(block, [QUARTZ, FELDSPAR, MICA])))
    result = await answer(model)
    assert all(text in result["answer"] for text in [QUARTZ, FELDSPAR, MICA])
    assert all(text not in result["answer"] for text in BAD)
    assert len(model.prompts) == 2
    assert CHUNKS[0]["text"] in model.prompts[1]


@pytest.mark.parametrize("repair", [list(map(block, BAD)), [{"kind": "answer", "text": "Malformed"}],
                                    [block("Породы содержат кварц.")],
                                    [{"kind": "insufficient", "text": "Insufficient evidence.", "source_ids": []}]])
async def test_unsuccessful_repair_retains_first_verified_claim(repair):
    model = Generator([block(QUARTZ), *map(block, BAD)], repair)
    result = await answer(model)
    assert QUARTZ in result["answer"]
    assert all(text not in result["answer"] for text in BAD)
    assert [s["source_id"] for s in result["sources"]] == ["chunk-1"]
    assert len(model.prompts) == 2


async def test_equal_supported_and_rejected_claims_do_not_add_latency():
    model = Generator([block(QUARTZ), block(BAD[0])])
    result = await answer(model)
    assert QUARTZ in result["answer"] and BAD[0] not in result["answer"]
    assert len(model.prompts) == 1


async def test_repair_still_partial_is_bounded_to_two_generations():
    model = Generator([block(QUARTZ), *map(block, BAD)])
    result = await answer(model)
    assert QUARTZ in result["answer"]
    assert len(model.prompts) == 2


@pytest.mark.parametrize("error", [LLMGenerationError("HTTP 400"), LLMRateLimitError("quota exhausted")])
async def test_partial_repair_provider_failures_are_not_swallowed(error):
    model = Generator([block(QUARTZ), *map(block, BAD)], error)
    with pytest.raises(type(error), match=str(error)):
        await answer(model)
    assert len(model.prompts) == 2


async def test_less_complete_repair_keeps_more_verified_first_answer():
    model = Generator([block(QUARTZ), block(FELDSPAR), *map(block, BAD), block(BAD[0])], [block(MICA)])
    result = await answer(model)
    assert QUARTZ in result["answer"] and FELDSPAR in result["answer"]
    assert MICA in result["answer"]
    assert len(model.prompts) == 2


async def test_numerical_hallucination_in_repair_still_fails_deterministic_check():
    bad_date = "The rocks formed 9999 Ma ago."
    model = Generator([block(QUARTZ), *map(block, BAD)], [block(bad_date)])
    result = await answer(model)
    assert QUARTZ in result["answer"] and "9999" not in result["answer"]
    assert len(model.prompts) == 2


async def test_malformed_verifier_response_on_repair_is_not_hidden():
    class BrokenRepairJudge(EvidenceJudge):
        calls = 0

        async def generate(self, prompt, **kwargs):
            self.calls += 1
            if self.calls == 2:
                return '{"verdicts": []}'
            return await super().generate(prompt, **kwargs)

    model = Generator([block(QUARTZ), *map(block, BAD)], [block(FELDSPAR)])
    with pytest.raises(LLMGenerationError):
        await answer(model, BrokenRepairJudge())
    assert len(model.prompts) == 2


async def test_repair_exceeding_atomic_claim_budget_retains_verified_first_answer():
    # One syntactically valid block can exceed the atomic claim limit.
    model = Generator([block(QUARTZ), *map(block, BAD)], [block(" ".join([FELDSPAR] * 31))])
    result = await answer(model)
    assert QUARTZ in result["answer"]
    assert FELDSPAR not in result["answer"]
    assert [s["source_id"] for s in result["sources"]] == ["chunk-1"]
    assert len(model.prompts) == 2
